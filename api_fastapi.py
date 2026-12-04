"""
Phase 4/5: FastAPI-based REST API + UI
Replaces Flask with FastAPI for better async support and reliability.
"""
import asyncio
import json
import os
import sys
import uuid
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, HTTPException, Body
from fastapi.responses import HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta, timezone

# Import our existing modules
from tickets import TicketManager, TicketStatus
from ingest import IngestPipeline, PoleState
from localize import PoleRec
from generate_network import generate_network
from simulator import (
    TelemetrySimulator,
    create_span_fault, create_dt_fault, create_feeder_fault, create_scheduled_outage,
)
from ingest import ScheduledOutage as IngestOutage

# ------------------------------------------------------------
# Pydantic models for API
# ------------------------------------------------------------
class TelemetryIn(BaseModel):
    device_id: str
    pole_id: str
    seq: int
    event: str
    energized: bool
    ts: str
    battery_mv: int
    rssi: int
    fw: str

class TicketOut(BaseModel):
    ticket_id: str
    status: str
    fault: Dict[str, Any]
    created_at: str
    crew_id: Optional[str] = None
    affected_poles: List[str]

class PoleOut(BaseModel):
    pole_id: str
    lat: float
    lon: float
    state: str
    dt_id: str
    feeder_id: str
    last_event: str
    last_received: Optional[str] = None

class DTSummary(BaseModel):
    live: int
    dark: int
    unknown: int
    poles: List[str]

class AssignCrewIn(BaseModel):
    crew_id: str
    user: str = "operator"

class ResolveIn(BaseModel):
    user: str = "lineman"

# ------------------------------------------------------------
# Create FastAPI app
# ------------------------------------------------------------
def create_fastapi_app(
    pipeline: IngestPipeline,
    ticket_manager: TicketManager,
    simulator: TelemetrySimulator,
    ground_truth: dict,
) -> FastAPI:
    async def reconcile():
        while True:
            await asyncio.sleep(10)
            _detect_now()
            for ticket in ticket_manager.list_tickets(TicketStatus.RESOLVED):
                try:
                    ticket_manager.verify(ticket.ticket_id)
                    ticket_manager.close(ticket.ticket_id)
                except ValueError:
                    pass  # Still waiting for telemetry.

    @asynccontextmanager
    async def lifespan(app):
        task = asyncio.create_task(reconcile())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    app = FastAPI(title="KSPDB Fault Console API", version="1.0.0", lifespan=lifespan)
    _anomalies = []

    # Fault counter for generating unique IDs
    _fault_counter = [0]

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # UI HTML (embedded)
    UI_HTML = """
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>KSPDB Fault Console</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" integrity="sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=" crossorigin=""/>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #0f172a; color: #e2e8f0; height: 100vh; display: flex; flex-direction: column; }
  header { background: #1e293b; border-bottom: 1px solid #334155; padding: 12px 20px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; position: sticky; top: 0; z-index: 100; }
  h1 { font-size: 1.25rem; font-weight: 600; color: #f8fafc; }
  .header-right { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
  .status-badge { padding: 4px 10px; border-radius: 9999px; font-size: 0.75rem; font-weight: 600; }
  .status-ok { background: #064e3b; color: #6ee7b7; }
  .status-warn { background: #78350f; color: #fcd34d; }
  .status-crit { background: #7f1d1d; color: #fca5a5; }
  .btn { padding: 8px 16px; border: none; border-radius: 6px; font-size: 0.875rem; font-weight: 500; cursor: pointer; transition: background 0.15s; }
  .btn-primary { background: #2563eb; color: white; } .btn-primary:hover { background: #1d4ed8; }
  .btn-danger { background: #dc2626; color: white; } .btn-danger:hover { background: #b91c1c; }
  .btn-ghost { background: #334155; color: #e2e8f0; } .btn-ghost:hover { background: #475569; }
  .main { display: flex; flex: 1; overflow: hidden; }
  .map-pane { flex: 1; min-width: 0; position: relative; }
  #map { width: 100%; height: 100%; }
  .side-pane { width: 380px; background: #1e293b; border-left: 1px solid #334155; display: flex; flex-direction: column; overflow: hidden; }
  .pane-header { padding: 12px 16px; border-bottom: 1px solid #334155; font-weight: 600; font-size: 0.875rem; }
  .tab-bar { display: flex; border-bottom: 1px solid #334155; }
  .tab { flex: 1; padding: 10px; background: transparent; border: none; color: #94a3b8; font-size: 0.8125rem; font-weight: 500; cursor: pointer; border-bottom: 2px solid transparent; }
  .tab.active { color: #f8fafc; border-bottom-color: #2563eb; }
  .tab-content { flex: 1; overflow-y: auto; padding: 12px; }
  .tab-pane { display: none; }
  .tab-pane.active { display: block; animation: fadein 0.15s; }
  @keyframes fadein { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: translateY(0); } }
  .ticket-list { display: flex; flex-direction: column; gap: 8px; }
  .ticket-card { background: #0f172a; border: 1px solid #334155; border-radius: 8px; padding: 12px; transition: border-color 0.15s; }
  .ticket-card:hover { border-color: #475569; }
  .ticket-card.crit { border-left: 3px solid #dc2626; }
  .ticket-card.warn { border-left: 3px solid #f59e0b; }
  .ticket-header { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 8px; }
  .ticket-id { font-family: monospace; font-size: 0.75rem; color: #94a3b8; }
  .ticket-status { padding: 2px 8px; border-radius: 9999px; font-size: 0.7rem; font-weight: 600; text-transform: uppercase; }
  .status-detected { background: #2563eb; color: #bfdbfe; }
  .status-acknowledged { background: #0891b2; color: #cffafe; }
  .status-crew_assigned { background: #7c3aed; color: #e9d5ff; }
  .status-resolved { background: #65a30d; color: #d9f99d; }
  .status-verified { background: #16a34a; color: #bbf7d0; }
  .status-closed { background: #475569; color: #cbd5e1; }
  .ticket-main { font-size: 0.875rem; line-height: 1.5; }
  .ticket-span { font-weight: 600; color: #f8fafc; }
  .ticket-meta { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; font-size: 0.75rem; color: #94a3b8; }
  .meta-item { display: flex; align-items: center; gap: 4px; }
  .confidence-bar { height: 4px; background: #334155; border-radius: 2px; overflow: hidden; margin-top: 8px; }
  .confidence-fill { height: 100%; border-radius: 2px; transition: width 0.3s; }
  .confidence-high { background: #16a34a; }
  .confidence-med { background: #f59e0b; }
  .confidence-low { background: #dc2626; }
  .badge { display: inline-block; padding: 2px 6px; border-radius: 4px; font-size: 0.65rem; font-weight: 600; }
  .badge-inferred { background: #78350f; color: #fcd34d; }
  .badge-anomaly { background: #7f1d1d; color: #fca5a5; }
  .sim-section { margin-bottom: 20px; padding-bottom: 20px; border-bottom: 1px solid #334155; }
  .sim-section:last-child { border-bottom: none; margin-bottom: 0; padding-bottom: 0; }
  .sim-section h4 { font-size: 0.75rem; text-transform: uppercase; color: #94a3b8; margin-bottom: 10px; letter-spacing: 0.05em; }
  .sim-section p { color: #94a3b8; font-size: 0.75rem; line-height: 1.4; margin: -4px 0 10px; }
  .form-row { display: flex; gap: 8px; margin-bottom: 8px; }
  .form-row input, .form-row select { flex: 1; padding: 8px 10px; background: #0f172a; border: 1px solid #334155; border-radius: 6px; color: #e2e8f0; font-size: 0.8125rem; }
  .form-row label { width: 100px; display: flex; align-items: center; font-size: 0.75rem; color: #94a3b8; }
  .sim-log { max-height: 200px; overflow-y: auto; background: #0f172a; border: 1px solid #334155; border-radius: 6px; padding: 8px; font-family: monospace; font-size: 0.7rem; color: #94a3b8; }
  .log-entry { margin: 2px 0; }
  .log-ok { color: #6ee7b7; }
  .log-warn { color: #fcd34d; }
  .log-err { color: #fca5a5; }
  .fault-marker { background: #dc2626; border: 2px solid white; border-radius: 50%; width: 16px; height: 16px; box-shadow: 0 0 0 2px #dc2626; }
  .fault-marker.inferred { background: #f59e0b; box-shadow: 0 0 0 2px #f59e0b; }
  .fault-pin { width: 20px; height: 20px; border: 3px solid #fff; border-radius: 50%; background: #dc2626; box-shadow: 0 0 0 3px rgba(220,38,38,.45); }
  .fault-pin.inferred { background: #f59e0b; box-shadow: 0 0 0 3px rgba(245,158,11,.45); }
  .pole-marker { width: 8px; height: 8px; border-radius: 50%; border: 1px solid white; }
  .pole-live { background: #16a34a; }
  .pole-dark { background: #dc2626; }
  .pole-unknown { background: #64748b; }
  .leaflet-popup-content-wrapper { background: #1e293b; color: #e2e8f0; border-radius: 8px; }
  .leaflet-popup-content { margin: 8px 12px; line-height: 1.5; font-size: 0.8125rem; }
  .leaflet-popup-tip { background: #1e293b; }
  @media (max-width: 900px) {
    .side-pane { position: absolute; right: 0; top: 60px; bottom: 0; width: 100%; max-width: 100%; z-index: 50; transform: translateX(100%); transition: transform 0.3s; }
    .side-pane.open { transform: translateX(0); }
    .map-pane { flex: 1; }
  }
</style>
</head>
<body>
<header>
  <h1>KSPDB Fault Console</h1>
  <div class="header-right">
    <span id="systemStatus" class="status-badge status-ok">System Online</span>
    <span id="faultCount" class="status-badge status-ok">0 Active Faults</span>
    <button class="btn btn-ghost" id="sidebarToggle" style="display:none;">☰ Tickets</button>
    <button class="btn btn-danger" onclick="resetDemo()">Reset Demo</button>
    <button class="btn btn-primary" onclick="refreshAll()">⟳ Refresh</button>
  </div>
</header>
<div class="main">
  <div class="map-pane" id="mapPane"><div id="map"></div></div>
  <aside class="side-pane" id="sidePane">
    <div class="pane-header">Control Room</div>
    <div class="tab-bar">
      <button class="tab active" onclick="showTab('tickets')">🎫 Tickets</button>
      <button class="tab" onclick="showTab('anomalies')">⚠ Anomalies</button>
      <button class="tab" onclick="showTab('simulator')">🧪 Simulator</button>
    </div>
    <div class="tab-content">
      <div id="ticketsPane" class="tab-pane active">
        <div class="ticket-list" id="ticketList"></div>
      </div>
      <div id="anomaliesPane" class="tab-pane"><div class="ticket-list" id="anomalyList"></div></div>
      <div id="simulatorPane" class="tab-pane">
        <div class="sim-section"><h4>Inject Fault</h4>
          <p>Choose a fault type and provide the affected network identifiers.</p>
          <div class="form-row"><label>Fault type</label><select id="faultType"><option value="span">Span</option><option value="dt">Distribution transformer</option><option value="feeder">Feeder</option></select></div>
          <div class="form-row"><label>Upstream</label><input id="faultUp" placeholder="P-000005" /></div>
          <div class="form-row"><label>Downstream</label><input id="faultDown" placeholder="P-000006" /></div>
          <div class="form-row"><label>DT ID</label><input id="faultDT" placeholder="D-0001" /></div>
          <div class="form-row"><label>Feeder</label><input id="faultFeeder" placeholder="F-07-01" /></div>
          <button class="btn btn-danger" style="width:100%" onclick="injectFault()">Inject Fault</button>
        </div>
        <div class="sim-section"><h4>Repair Fault</h4>
          <div class="form-row"><label>Fault ID</label><input id="repairFaultId" placeholder="F-001" /></div>
          <button class="btn btn-primary" style="width:100%" onclick="injectRepair()">Inject Repair</button>
        </div>
        <div class="sim-section"><h4>Scheduled Outage</h4>
          <div class="form-row"><label>Scope</label><select id="outageScope"><option value="feeder">Feeder</option><option value="dt">DT</option></select></div>
          <div class="form-row"><label>Target ID</label><input id="outageTarget" placeholder="F-07-03" /></div>
          <div class="form-row"><label>Start (min from now)</label><input id="outageStart" type="number" value="5" /></div>
          <div class="form-row"><label>Duration (min)</label><input id="outageDur" type="number" value="60" /></div>
          <button class="btn btn-ghost" style="width:100%" onclick="injectOutage()">Add Outage</button>
        </div>
        <div class="sim-section"><h4>Scheduled Outages</h4><div class="ticket-list" id="outageList"></div></div>
        <div class="sim-section"><h4>Log</h4><div class="sim-log" id="simLog"></div></div>
      </div>
    </div>
  </aside>
</div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" integrity="sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=" crossorigin=""></script>
<script>
let map, faultLayer, poleLayer, dtLayer;
let tickets = [], anomalies = [], poles = [], dts = {}, outages = [];
let refreshGeneration = 0;

async function init() {
  initMap();
  // This is an intentionally stateless shared demo: opening/reloading the
  // console begins a clean run rather than displaying a previous user's data.
  await resetDemo(false);
  setInterval(refreshAll, 15000);
  document.getElementById('sidebarToggle').addEventListener('click', () => {
    document.getElementById('sidePane').classList.toggle('open');
  });
  if (window.innerWidth <= 900) {
    document.getElementById('sidebarToggle').style.display = 'block';
  }
}
window.addEventListener('load', init);

function initMap() {
  map = L.map('map', { center: [12.9716, 77.5946], zoom: 13, zoomControl: false });
  L.control.zoom({ position: 'bottomright' }).addTo(map);
  L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19, attribution: '© OpenStreetMap'
  }).addTo(map);
  faultLayer = L.layerGroup().addTo(map);
  poleLayer = L.layerGroup().addTo(map);
  dtLayer = L.layerGroup().addTo(map);
}

async function api(path, options = {}) {
  const res = await fetch(path, options);
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json();
}

async function refreshAll() {
  const generation = ++refreshGeneration;
  try {
    document.getElementById('systemStatus').textContent = 'Loading...';
    document.getElementById('systemStatus').className = 'status-badge status-warn';
    const [ticketsData, polesData, dtsData, outagesData, anomaliesData] = await Promise.all([
      api('/api/tickets'),
      api('/api/poles'),
      api('/api/dts'),
      api('/api/outages'),
      api('/api/anomalies')
    ]);
    // A polling request can finish after an action-triggered refresh. Ignore
    // stale responses so they cannot overwrite newer tickets or map bounds.
    if (generation !== refreshGeneration) return;
    tickets = ticketsData;
    poles = polesData;
    dts = dtsData;
    outages = outagesData;
    anomalies = anomaliesData;
    renderAll();
    document.getElementById('systemStatus').textContent = 'System Online';
    document.getElementById('systemStatus').className = 'status-badge status-ok';
  } catch (e) {
    console.error(e);
    document.getElementById('systemStatus').textContent = 'Error';
    document.getElementById('systemStatus').className = 'status-badge status-crit';
  }
}

async function resetDemo(confirmReset = true) {
  if (confirmReset && !confirm('Reset the shared demo? This clears all tickets, anomalies, outages, and simulator logs.')) return;
  try {
    const res = await api('/api/reset', {method: 'POST'});
    document.getElementById('simLog').innerHTML = '';
    if (confirmReset) logSim(`Demo reset: ${res.seeded_poles} poles restored to the seeded state`, 'ok');
    await refreshAll();
  } catch (e) {
    logSim('Reset failed: ' + e.message, 'err');
  }
}

function renderAll() {
  renderTickets();
  renderOutages();
  renderAnomalies();
  renderMap();
  updateFaultCount();
}

function updateFaultCount() {
  const active = tickets.filter(t => !['verified','closed'].includes(t.status)).length;
  const el = document.getElementById('faultCount');
  el.textContent = `${active} Active Fault${active!==1?'s':''}`;
  el.className = active > 0 ? 'status-badge status-crit' : 'status-badge status-ok';
}

function renderTickets() {
  const container = document.getElementById('ticketList');
  if (tickets.length === 0) {
    container.innerHTML = '<div style="padding:20px;text-align:center;color:#64748b">No active tickets</div>';
    return;
  }
  const sorted = [...tickets].sort((a,b) => {
    const order = {detected:0, acknowledged:1, crew_assigned:2, resolved:3, verified:4, closed:5};
    return (order[a.status] ?? 99) - (order[b.status] ?? 99);
  });
  container.innerHTML = sorted.map(t => ticketCard(t)).join('');
}

function ticketCard(t) {
  const fault = t.fault;
  const conf = fault.confidence || 0;
  const confClass = conf >= 0.8 ? 'confidence-high' : conf >= 0.5 ? 'confidence-med' : 'confidence-low';
  const cardClass = t.status === 'detected' ? 'crit' : t.status === 'resolved' ? 'warn' : '';
  const inferredBadge = fault.topology_source === 'inferred' ? '<span class="badge badge-inferred">Inferred Topology</span>' : '';
  return `<div class="ticket-card ${cardClass}" onclick="selectTicket('${t.ticket_id}')">
    <div class="ticket-header">
      <span class="ticket-id">${t.ticket_id}</span>
      <span class="ticket-status status-${t.status}">${t.status.replace('_',' ')}</span>
    </div>
    <div class="ticket-main">
      <span class="ticket-span">${fault.span || `DT:${fault.dt_id}`}</span>
      ${inferredBadge}
      <div class="ticket-meta">
        <span class="meta-item">📍 ${fault.lat.toFixed(6)}, ${fault.lon.toFixed(6)}</span>
        <span class="meta-item">📮 ${fault.pincode || '—'}</span>
        <span class="meta-item">🏘️ ${fault.downstream_count} poles</span>
      </div>
      <div class="confidence-bar"><div class="confidence-fill ${confClass}" style="width:${(conf*100).toFixed(0)}%"></div></div>
      <div style="font-size:0.7rem;color:#94a3b8;margin-top:4px">${fault.reason}</div>
    </div>
  </div>`;
}

function renderOutages() {
  const container = document.getElementById('outageList');
  if (outages.length === 0) {
    container.innerHTML = '<div style="padding:20px;text-align:center;color:#64748b">No scheduled outages</div>';
    return;
  }
  const escape = value => String(value).replace(/[&<>"']/g, c => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
  container.innerHTML = outages.map(o => `
    <div class="ticket-card">
      <div class="ticket-header">
        <span class="ticket-id">${o.outage_id}</span>
        <span class="ticket-status status-${o.status === 'active' ? 'detected' : 'closed'}">${escape(o.status)}</span>
      </div>
      <div class="ticket-main">
        <span class="ticket-span">${escape(o.scope.toUpperCase())}: ${escape(o.target_id)}</span>
        <div class="ticket-meta">
          <span class="meta-item">📅 ${new Date(o.start).toLocaleString()}</span>
          <span class="meta-item">⏱️ ${new Date(o.end).toLocaleString()}</span>
        </div>
        <div style="font-size:0.7rem;color:#94a3b8;margin-top:4px">${escape(o.reason)}</div>
        ${['scheduled', 'active', 'buffered'].includes(o.status) ? `<button class="btn btn-ghost" data-cancel-outage="${escape(o.outage_id)}">Cancel outage</button>` : ''}
      </div>
    </div>`).join('');
  container.querySelectorAll('[data-cancel-outage]').forEach(button => {
    button.addEventListener('click', async () => {
      button.disabled = true;
      const id = button.dataset.cancelOutage;
      try {
        await api(`/api/outages/${encodeURIComponent(id)}/cancel`, {method:'POST'});
        logSim(`Cancelled outage ${id}`, 'ok');
        await refreshAll();
      } catch (e) { logSim('Cancellation failed: ' + e.message, 'err'); }
      finally { button.disabled = false; }
    });
  });
}

function renderAnomalies() {
  const container = document.getElementById('anomalyList');
  if (anomalies.length === 0) {
    container.innerHTML = '<div style="padding:20px;text-align:center;color:#64748b">No sensor anomalies</div>';
    return;
  }
  container.innerHTML = anomalies.map(a => `
    <div class="ticket-card" style="border-left-color:#f59e0b">
      <div class="ticket-header">
        <span class="badge badge-anomaly">Sensor Anomaly</span>
        <span class="ticket-id">${a.pole_id}</span>
      </div>
      <div class="ticket-main">${a.reason || 'Uncorroborated pole state — held for review, not ticketed.'}</div>
    </div>`).join('');
}

function renderMap() {
  faultLayer.clearLayers();
  poleLayer.clearLayers();
  dtLayer.clearLayers();

  poles.forEach(p => {
    const color = p.state === 'live' ? '#16a34a' : p.state === 'dark' ? '#dc2626' : '#64748b';
    L.circleMarker([p.lat, p.lon], { radius: 4, fillColor: color, color: '#fff', weight: 1, opacity: 1, fillOpacity: 0.8 })
      .addTo(poleLayer)
      .bindPopup(`<b>${p.pole_id}</b><br>DT: ${p.dt_id}<br>State: ${p.state}<br>Last: ${p.last_event}`);
  });

  tickets.filter(t => !['verified','closed'].includes(t.status)).forEach(t => {
    const f = t.fault;
    const isInferred = f.topology_source === 'inferred';
    const icon = L.divIcon({
      className: '',
      html: `<div class="fault-pin${isInferred ? ' inferred' : ''}"></div>`,
      iconSize: [20, 20],
      iconAnchor: [10, 10],
    });
    L.marker([f.lat, f.lon], { icon })
      .addTo(faultLayer)
      .bindPopup(`<b>${t.ticket_id}</b><br>${f.span || `DT:${f.dt_id}`}<br>${isInferred ? '<span style="color:#f59e0b">⚠ Inferred topology</span><br>' : ''}Confidence: ${(f.confidence*100).toFixed(0)}%<br>${f.downstream_count} poles downstream<br>PIN: ${f.pincode || '—'}<br>Status: <span class="ticket-status status-${t.status}">${t.status}</span>`);
  });

  Object.entries(dts).forEach(([dtId, d]) => {
    if (d.poles.length === 0) return;
    const firstPole = poles.find(p => p.pole_id === d.poles[0]);
    if (!firstPole) return;
    L.circleMarker([firstPole.lat, firstPole.lon], { radius: 8, fillColor: '#2563eb', color: '#fff', weight: 2, opacity: 1, fillOpacity: 0.3 })
      .addTo(dtLayer)
      .bindPopup(`<b>${dtId}</b><br>Live: ${d.live}  Dark: ${d.dark}  Unknown: ${d.unknown}`);
  });

  const activeFaults = tickets.filter(t => !['verified','closed'].includes(t.status));
  if (activeFaults.length > 0) {
    const group = L.featureGroup(activeFaults.map(t => L.marker([t.fault.lat, t.fault.lon])));
    map.fitBounds(group.getBounds().pad(0.2));
  } else if (poles.length > 0) {
    const group = L.featureGroup(poles.slice(0,100).map(p => L.marker([p.lat, p.lon])));
    map.fitBounds(group.getBounds().pad(0.1));
  }
}

function showTab(name) {
  document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
  document.querySelectorAll('.tab-pane').forEach(p => p.classList.remove('active'));
  document.querySelector(`.tab[onclick*="${name}"]`).classList.add('active');
  document.getElementById(name + 'Pane').classList.add('active');
}

function logSim(msg, type='') {
  const log = document.getElementById('simLog');
  const div = document.createElement('div');
  div.className = 'log-entry log-' + type;
  div.textContent = new Date().toLocaleTimeString() + ' ' + msg;
  log.insertBefore(div, log.firstChild);
}

async function injectFault() {
  const type = document.getElementById('faultType').value;
  const up = document.getElementById('faultUp').value;
  const down = document.getElementById('faultDown').value;
  const dt = document.getElementById('faultDT').value;
  const feeder = document.getElementById('faultFeeder').value;
  if (!dt || !feeder) { logSim('DT and Feeder required', 'err'); return; }
  try {
    let url, body;
    if (type === 'span') {
      if (!up || !down) { logSim('Span needs upstream & downstream', 'err'); return; }
      url = '/api/sim/fault/span';
      body = {upstream_pole: up, downstream_pole: down, dt_id: dt, feeder_id: feeder};
    } else if (type === 'dt') {
      url = '/api/sim/fault/dt';
      body = {dt_id: dt, feeder_id: feeder};
    } else {
      url = '/api/sim/fault/feeder';
      body = {feeder_id: feeder};
    }
    const res = await fetch(url, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();
    const detected = data.detected_faults || 0;
    document.getElementById('repairFaultId').value = data.fault_id;
    logSim(`Injected ${type} fault ${data.fault_id}. ${detected} fault(s) detected.`, detected ? 'ok' : 'warn');
    await refreshAll();
  } catch (e) { logSim('Error: ' + e.message, 'err'); }
}

async function injectRepair() {
  const fid = document.getElementById('repairFaultId').value;
  if (!fid) { logSim('Fault ID required', 'err'); return; }
  try {
    const res = await fetch('/api/sim/repair', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({fault_id: fid})});
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();
    logSim(data.message, data.closed_tickets.length ? 'ok' : 'warn');
    await refreshAll();
  } catch (e) { logSim('Error: ' + e.message, 'err'); }
}

async function injectOutage() {
  const scope = document.getElementById('outageScope').value;
  const target = document.getElementById('outageTarget').value;
  const startMin = document.getElementById('outageStart').valueAsNumber;
  const durMin = document.getElementById('outageDur').valueAsNumber;
  if (!target) { logSim('Target ID required', 'err'); return; }
  if (!Number.isFinite(startMin) || startMin < 0 || !Number.isFinite(durMin) || durMin <= 0) {
    logSim('Enter a nonnegative start delay and a positive duration.', 'err'); return;
  }
  try {
    const start = new Date(Date.now() + startMin * 60000).toISOString();
    const end = new Date(Date.now() + (startMin + durMin) * 60000).toISOString();
    const res = await fetch('/api/sim/outage', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({scope, target_id: target, start, end, reason:'Simulated outage'})});
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();
    logSim(`Added ${scope} outage for ${target}`, 'ok');
    await refreshAll();
  } catch (e) { logSim('Error: ' + e.message, 'err'); }
}
</script>
</body>
</html>
"""

    @app.get("/", response_class=HTMLResponse)
    async def index():
        return UI_HTML

    @app.get("/health")
    async def health():
        return {"status": "ok", "time": datetime.now(timezone.utc).isoformat()}

    @app.get("/api/tickets", response_model=List[TicketOut])
    async def list_tickets(status: Optional[str] = None):
        st = TicketStatus(status) if status else None
        tickets = ticket_manager.list_tickets(st)
        return [{
            "ticket_id": t.ticket_id,
            "status": t.status.value,
            "fault": {
                "span": f"{t.fault.upstream_pole}->{t.fault.downstream_pole}" if t.fault.upstream_pole else f"DT:{t.fault.dt_id}",
                "lat": t.fault.lat,
                "lon": t.fault.lon,
                "pincode": t.fault.pincode,
                "downstream_count": t.fault.downstream_count,
                "confidence": t.fault.confidence,
                "topology_source": t.fault.topology_source,
                "reason": t.fault.reason
            },
            "created_at": t.created_at.isoformat(),
            "crew_id": t.crew_id,
            "affected_poles": t.affected_poles
        } for t in tickets]

    @app.get("/api/tickets/{ticket_id}", response_model=TicketOut)
    async def get_ticket(ticket_id: str):
        t = ticket_manager.get_ticket(ticket_id)
        if not t:
            raise HTTPException(status_code=404, detail="not found")
        return {
            "ticket_id": t.ticket_id,
            "status": t.status.value,
            "fault": {
                "span": f"{t.fault.upstream_pole}->{t.fault.downstream_pole}" if t.fault.upstream_pole else f"DT:{t.fault.dt_id}",
                "lat": t.fault.lat,
                "lon": t.fault.lon,
                "pincode": t.fault.pincode,
                "downstream_count": t.fault.downstream_count,
                "confidence": t.fault.confidence,
                "topology_source": t.fault.topology_source,
                "reason": t.fault.reason
            },
            "created_at": t.created_at.isoformat(),
            "crew_id": t.crew_id,
            "affected_poles": t.affected_poles
        }

    @app.post("/api/tickets/{ticket_id}/acknowledge")
    async def acknowledge_ticket(ticket_id: str, user: str = "operator"):
        try:
            t = ticket_manager.acknowledge(ticket_id, user)
            return {"ok": True, "ticket_id": t.ticket_id, "status": t.status.value}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/tickets/{ticket_id}/assign")
    async def assign_crew(ticket_id: str, data: AssignCrewIn):
        try:
            t = ticket_manager.assign_crew(ticket_id, data.crew_id, data.user)
            return {"ok": True, "ticket_id": t.ticket_id, "status": t.status.value}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/tickets/{ticket_id}/resolve")
    async def resolve_ticket(ticket_id: str, data: ResolveIn):
        try:
            t = ticket_manager.resolve(ticket_id, data.user)
            return {"ok": True, "ticket_id": t.ticket_id, "status": t.status.value, "note": "Marked resolved. Awaiting telemetry verification."}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/tickets/{ticket_id}/verify")
    async def verify_ticket(ticket_id: str):
        try:
            t = ticket_manager.verify(ticket_id)
            ticket_manager.close(t.ticket_id)
            return {"ok": True, "ticket_id": t.ticket_id, "status": t.status.value}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except KeyError:
            raise HTTPException(status_code=404, detail="not found")

    @app.get("/api/poles", response_model=List[PoleOut])
    async def list_poles():
        with pipeline.lock:
            poles_out = []
            epoch = datetime(1, 1, 1, tzinfo=timezone.utc)
            for pid, snap in pipeline.snapshots.items():
                lr = snap.last_received
                last_rec = lr.isoformat() if lr > epoch else None
                poles_out.append({
                    "pole_id": pid,
                    "lat": snap.lat,
                    "lon": snap.lon,
                    "state": snap.state.value,
                    "dt_id": snap.dt_id,
                    "feeder_id": snap.feeder_id,
                    "last_event": snap.last_event,
                    "last_received": last_rec
                })
        return poles_out

    @app.get("/api/dts", response_model=Dict[str, DTSummary])
    async def list_dts():
        with pipeline.lock:
            dts = {}
            for pid, snap in pipeline.snapshots.items():
                d = dts.setdefault(snap.dt_id, {"live": 0, "dark": 0, "unknown": 0, "poles": []})
                d["poles"].append(pid)
                if snap.state == PoleState.LIVE:
                    d["live"] += 1
                elif snap.state == PoleState.DARK:
                    d["dark"] += 1
                else:
                    d["unknown"] += 1
        return dts

    @app.get("/api/outages")
    async def list_outages():
        now = datetime.now(timezone.utc)
        with pipeline.lock:
            return [
                {
                    "outage_id": o.outage_id,
                    "scope": o.scope,
                    "target_id": o.target_id,
                    "start": o.start.isoformat(),
                    "end": o.end.isoformat(),
                    "reason": o.reason,
                    "cancelled": o.cancelled,
                    "status": o.status_at(now),
                }
                for o in pipeline.scheduled_outages
            ]

    @app.get("/api/anomalies")
    async def list_anomalies():
        return list(_anomalies)

    @app.post("/api/reset")
    async def reset_demo():
        """Restore the shared in-memory demo to its seeded, no-fault state."""
        epoch = datetime.min.replace(tzinfo=timezone.utc)
        with pipeline.lock:
            pipeline.seq_seen.clear()
            pipeline.scheduled_outages.clear()
            for snapshot in pipeline.snapshots.values():
                snapshot.device_id = None
                snapshot.state = PoleState.UNKNOWN
                snapshot.last_seq = -1
                snapshot.last_event = "none"
                snapshot.last_ts = epoch
                snapshot.last_received = epoch
                snapshot.firmware = "unknown"
                snapshot.battery_mv = 0
                snapshot.rssi = 0

            simulator.active_faults.clear()
            simulator.scheduled_outages.clear()
            for device_id in simulator.seq_counters:
                simulator.seq_counters[device_id] = 0
            simulator.current_time = datetime.now(timezone.utc)

            seed_messages = simulator.generate_heartbeats(
                duration_min=15,
                energized_poles=set(simulator.poles_by_id),
            )
            seeded = _ingest_messages(seed_messages)

        with ticket_manager.lock:
            ticket_manager.tickets.clear()
        _anomalies.clear()
        _fault_counter[0] = 0
        return {"ok": True, "seeded_poles": seeded}

    @app.post("/api/telemetry")
    async def ingest_telemetry(msg: TelemetryIn):
        accepted = pipeline.ingest(msg.model_dump())
        return {"accepted": accepted}

    # ----------------------------------------------------------------
    # Simulator endpoints — wired to the REAL TelemetrySimulator
    # ----------------------------------------------------------------
    def _ingest_messages(msgs, accepted_poles=None):
        """Feed a list of TelemetryMsg objects into the pipeline."""
        accepted = 0
        for m in msgs:
            ok = pipeline.ingest({
                "device_id": m.device_id,
                "pole_id": m.pole_id,
                "seq": m.seq,
                "event": m.event,
                "energized": m.energized,
                "ts": m.ts,
                "battery_mv": m.battery_mv,
                "rssi": m.rssi,
                "fw": m.fw,
            })
            if ok:
                accepted += 1
                if accepted_poles is not None:
                    accepted_poles.add(m.pole_id)
        return accepted

    def _detect_now():
        """Create tickets immediately after a simulator action.

        The background detector remains as a safety net for normal telemetry,
        but simulator controls should update the map and ticket list together.
        """
        faults, anomalies = pipeline.run_detection()
        for fault in faults:
            ticket_manager.create_from_fault(fault)
        _anomalies[:] = [
            {"pole_id": pole_id, "reason": "Uncorroborated or inconsistent pole state; held for review."}
            for pole_id in sorted(anomalies)
        ]
        return len(faults)

    @app.post("/api/sim/fault/span")
    async def sim_span_fault(data: dict = Body(...)):
        upstream = data.get("upstream_pole", "")
        downstream = data.get("downstream_pole", "")
        dt_id = data.get("dt_id", "")
        feeder_id = data.get("feeder_id", "")
        if not upstream or not downstream or not dt_id or not feeder_id:
            raise HTTPException(status_code=400, detail="upstream_pole, downstream_pole, dt_id, feeder_id required")
        _fault_counter[0] += 1
        fault_id = f"F-{_fault_counter[0]:03d}"
        now = datetime.now(timezone.utc)
        fault = create_span_fault(fault_id, upstream, downstream, dt_id, feeder_id, now)
        simulator.inject_fault(fault)
        affected = simulator._get_downstream_poles(fault)
        fault.affected_poles = affected
        msgs = simulator.generate_fault_messages(fault)
        msgs = simulator.add_noise(msgs)
        accepted = _ingest_messages(msgs)
        detected_faults = _detect_now()
        return {
            "ok": True,
            "fault_id": fault_id,
            "affected_poles": len(affected),
            "messages_generated": len(msgs),
            "messages_accepted": accepted,
            "detected_faults": detected_faults,
            "message": f"Span fault {fault_id} injected: {upstream}->{downstream}, {len(affected)} poles affected",
        }

    @app.post("/api/sim/fault/dt")
    async def sim_dt_fault(data: dict = Body(...)):
        dt_id = data.get("dt_id", "")
        feeder_id = data.get("feeder_id", "")
        if not dt_id or not feeder_id:
            raise HTTPException(status_code=400, detail="dt_id, feeder_id required")
        _fault_counter[0] += 1
        fault_id = f"F-{_fault_counter[0]:03d}"
        now = datetime.now(timezone.utc)
        fault = create_dt_fault(fault_id, dt_id, feeder_id, now)
        simulator.inject_fault(fault)
        affected = simulator._get_downstream_poles(fault)
        fault.affected_poles = affected
        msgs = simulator.generate_fault_messages(fault)
        msgs = simulator.add_noise(msgs)
        accepted = _ingest_messages(msgs)
        detected_faults = _detect_now()
        return {
            "ok": True,
            "fault_id": fault_id,
            "affected_poles": len(affected),
            "messages_generated": len(msgs),
            "messages_accepted": accepted,
            "detected_faults": detected_faults,
            "message": f"DT fault {fault_id} injected on {dt_id}, {len(affected)} poles affected",
        }

    @app.post("/api/sim/fault/feeder")
    async def sim_feeder_fault(data: dict = Body(...)):
        feeder_id = data.get("feeder_id", "")
        if not feeder_id:
            raise HTTPException(status_code=400, detail="feeder_id required")
        _fault_counter[0] += 1
        fault_id = f"F-{_fault_counter[0]:03d}"
        now = datetime.now(timezone.utc)
        fault = create_feeder_fault(fault_id, feeder_id, now)
        simulator.inject_fault(fault)
        affected = simulator._get_downstream_poles(fault)
        fault.affected_poles = affected
        msgs = simulator.generate_fault_messages(fault)
        msgs = simulator.add_noise(msgs)
        accepted = _ingest_messages(msgs)
        detected_faults = _detect_now()
        return {
            "ok": True,
            "fault_id": fault_id,
            "affected_poles": len(affected),
            "messages_generated": len(msgs),
            "messages_accepted": accepted,
            "detected_faults": detected_faults,
            "message": f"Feeder fault {fault_id} injected on {feeder_id}, {len(affected)} poles affected",
        }

    @app.post("/api/sim/repair")
    async def sim_repair(data: dict = Body(...)):
        fault_id = data.get("fault_id", "")
        if not fault_id:
            raise HTTPException(status_code=400, detail="fault_id required")
        now = datetime.now(timezone.utc)
        # Find the active fault in the simulator
        target_fault = None
        for f in simulator.active_faults:
            if f.fault_id == fault_id and f.end_time is None:
                target_fault = f
                break
        if not target_fault:
            raise HTTPException(status_code=404, detail=f"No active fault with id '{fault_id}'")
        # Repair it: set end_time and generate restoration messages
        simulator.repair_fault(fault_id, now)
        restore_msgs = simulator.generate_restoration_messages(target_fault)
        restored_poles = set()
        accepted = _ingest_messages(restore_msgs, restored_poles)
        closed_tickets = ticket_manager.close_restored_tickets(restored_poles)
        _detect_now()
        return {
            "ok": True,
            "fault_id": fault_id,
            "messages_generated": len(restore_msgs),
            "messages_accepted": accepted,
            "closed_tickets": closed_tickets,
            "message": f"Repair injected for {fault_id}, {accepted} restoration messages ingested; {len(closed_tickets)} ticket(s) closed",
        }

    @app.post("/api/sim/outage")
    async def sim_outage(data: dict = Body(...)):
        scope = data.get("scope", "feeder")
        target_id = data.get("target_id", "")
        reason = data.get("reason", "Scheduled outage")
        if (scope not in ('feeder', 'dt') or not isinstance(target_id, str)
                or not any(target_id == (p.feeder_id if scope == 'feeder' else p.dt_id)
                           for p in pipeline.poles_by_id.values())):
            raise HTTPException(status_code=400, detail="scope and target_id must identify a known feeder or DT")
        if not isinstance(reason, str):
            raise HTTPException(status_code=400, detail="reason must be text")
        try:
            start = datetime.fromisoformat(data["start"].replace("Z", "+00:00"))
            end = datetime.fromisoformat(data["end"].replace("Z", "+00:00"))
        except (AttributeError, KeyError, ValueError):
            raise HTTPException(status_code=400, detail="start and end ISO timestamps required")
        if start.utcoffset() is None or end.utcoffset() is None or end <= start:
            raise HTTPException(status_code=400, detail="start and end require timezones and end must follow start")
        outage_id = f"OUT-{uuid.uuid4().hex[:12]}"
        # Register in simulator
        sim_outage_obj = create_scheduled_outage(outage_id, scope, target_id, start, end, reason)
        simulator.add_scheduled_outage(sim_outage_obj)
        # Register in pipeline (for noise firewall suppression)
        pipeline.add_scheduled_outage(IngestOutage(
            outage_id=outage_id, scope=scope, target_id=target_id,
            start=start, end=end, reason=reason,
        ))
        _detect_now()
        return {
            "ok": True,
            "outage_id": outage_id,
            "message": f"{scope} outage for {target_id}: {start.isoformat()} to {end.isoformat()}",
        }

    @app.post("/api/outages/{outage_id}/cancel")
    async def cancel_outage(outage_id: str):
        with pipeline.lock:
            outage = next((o for o in pipeline.scheduled_outages if o.outage_id == outage_id), None)
            if outage is None:
                raise HTTPException(status_code=404, detail="outage not found")
            if outage.status_at(datetime.now(timezone.utc)) == 'expired':
                raise HTTPException(status_code=409, detail="outage already expired")
            outage.cancelled = True
            for simulated in simulator.scheduled_outages:
                if simulated.outage_id == outage_id:
                    simulated.cancelled = True
                    break
        _detect_now()
        return {"outage_id": outage_id, "status": "cancelled"}

    return app


# ------------------------------------------------------------
# Module-level initialization: runs when uvicorn imports this module
# This is what makes `uvicorn api_fastapi:app` work.
# ------------------------------------------------------------

# CLI: python api_fastapi.py ./data  (sets DATA_DIR before module init)
if __name__ == "__main__" and len(sys.argv) > 1:
    os.environ["DATA_DIR"] = sys.argv[1]

# Determine data directory
_data_dir = os.environ.get("DATA_DIR", "./data")

# Generate (or load) ground truth
_gt_path = os.path.join(_data_dir, "ground_truth.json")
if os.path.exists(_gt_path):
    with open(_gt_path) as _f:
        _ground_truth = json.load(_f)
else:
    # Fallback: generate fresh and build ground truth dict in memory
    _ground_truth = {}

# Generate the synthetic network (deterministic seed=42)
_n_dts = int(os.environ.get("KSPDB_N_DTS", "20"))
_n_feeders = int(os.environ.get("KSPDB_N_FEEDERS", "4"))
_poles, _dts, _feeders = generate_network(n_dts=_n_dts, n_feeders=_n_feeders, seed=42)
_dt_positions = {d.dt_id: (d.lat, d.lon) for d in _dts}

# Build ground truth from generated network if file was missing
if not _ground_truth:
    _ground_truth = {
        p.pole_id: {
            "true_parent": p.true_parent,
            "true_seq": p.true_seq,
            "dt_id": p.dt_id,
            "feeder_id": p.feeder_id,
            "lat": p.lat,
            "lon": p.lon,
        }
        for p in _poles
    }

# Convert to PoleRec for the pipeline
_pole_recs = [
    PoleRec(
        pole_id=p.pole_id, lat=p.lat, lon=p.lon,
        dt_id=p.dt_id, feeder_id=p.feeder_id,
        seq_on_line=p.seq_on_line, parent_pole_id=p.parent_pole_id,
        pincode=p.pincode,
    )
    for p in _poles
]

# Build core objects
_pipeline = IngestPipeline(_pole_recs, _dt_positions)
_ticket_mgr = TicketManager(_pipeline)
_simulator = TelemetrySimulator(_poles, _dts, _feeders, _ground_truth, seed=42)

# Seed initial state: generate heartbeats so poles start as LIVE, not UNKNOWN.
# This satisfies G3 ("usable synthetic network on first load").
print("Seeding initial heartbeats so poles start as LIVE...")
_all_pole_ids = {p.pole_id for p in _poles}
_seed_msgs = _simulator.generate_heartbeats(duration_min=15, energized_poles=_all_pole_ids)
print(f"  Generated {len(_seed_msgs)} seed heartbeat messages")
_seed_accepted = 0
for _m in _seed_msgs:
    _ok = _pipeline.ingest({
        "device_id": _m.device_id,
        "pole_id": _m.pole_id,
        "seq": _m.seq,
        "event": _m.event,
        "energized": _m.energized,
        "ts": _m.ts,
        "battery_mv": _m.battery_mv,
        "rssi": _m.rssi,
        "fw": _m.fw,
    })
    if _ok:
        _seed_accepted += 1
print(f"  Ingested {_seed_accepted} seed messages — poles are now LIVE")


# Create the module-level `app` object that uvicorn imports
app = create_fastapi_app(_pipeline, _ticket_mgr, _simulator, _ground_truth)

print(f"KSPDB Fault Console ready — {len(_poles)} poles, {len(_dts)} DTs, {len(_feeders)} feeders")

if __name__ == "__main__":
    import uvicorn
    _port = int(os.environ.get("PORT", "5000"))
    print(f"Serving on http://0.0.0.0:{_port}")
    uvicorn.run(app, host="0.0.0.0", port=_port)
else:
    print(f"Serving on http://0.0.0.0:5000")
