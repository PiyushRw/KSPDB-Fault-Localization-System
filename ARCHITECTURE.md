# Architecture Documentation

## System Overview

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                         KSPDB FAULT LOCALIZATION SYSTEM                     │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│  ┌──────────┐    HTTPS/JSON     ┌─────────────┐    ┌──────────────────┐    │
│  │ 35,000   │ ────────────────▶ │   INGEST    │───▶│   STATE STORE    │    │
│  │ POLE     │   (device_id,     │   PIPELINE  │    │ (per-pole latest │    │
│  │ DEVICES  │    seq, ts,       │  (dedup,    │    │  energized, seq, │    │
│  │          │    event, energized)   ordering) │    │  event, recv_ts)│    │
│  └──────────┘                    └──────┬──────┘    └────────┬─────────┘    │
│                                          │                    │              │
│                                          ▼                    ▼              │
│                                 ┌─────────────────┐   ┌───────────────┐     │
│                                 │  DETECTOR LOOP  │   │ SCHEDULED     │     │
│                                 │   (every 30s)   │   │ OUTAGE FEED   │     │
│                                 └────────┬────────┘   └───────┬───────┘     │
│                                          │                    │              │
│                                          ▼                    │              │
│                                 ┌─────────────────┐          │              │
│                                 │   LOCALIZER     │          │              │
│                                 │  (Solution-1)   │◀─────────┘              │
│                                 │  - Known topo   │                         │
│                                 │  - Inferred geo │                         │
│                                 └────────┬────────┘                         │
│                                          │                                  │
│                                          ▼                                  │
│                                 ┌─────────────────┐                         │
│                                 │ NOISE FIREWALL  │                         │
│                                 │ - Sensor anomaly│                         │
│                                 │ - Sched outage  │                         │
│                                 │ - FW 1.2 group  │                         │
│                                 └────────┬────────┘                         │
│                                          │                                  │
│                                          ▼                                  │
│                                 ┌─────────────────┐                         │
│                                 │ TICKET MANAGER  │                         │
│                                 │ Lifecycle +     │                         │
│                                 │ Auto-verify     │                         │
│                                 └────────┬────────┘                         │
│                                          │                                  │
│                    ┌─────────────────────┼─────────────────────┐           │
│                    ▼                     ▼                     ▼           │
│             ┌─────────────┐       ┌─────────────┐       ┌─────────────┐   │
│             │  FASTAPI    │       │  SIMULATOR  │       │   WEB UI    │   │
│             │  REST API   │       │  ENDPOINTS  │       │  (Leaflet)  │   │
│             └─────────────┘       └─────────────┘       └─────────────┘   │
│                                                                             │
└─────────────────────────────────────────────────────────────────────────────┘
```

## Data Flow

1. **Ingest**: Pole devices POST telemetry to `/api/telemetry`. Pipeline deduplicates by `(device_id, seq)`, orders by `seq` (not timestamp), handles clock skew.

2. **State Store**: Maintains per-pole snapshot (state, last_seq, last_event, last_received, firmware, battery, RSSI).

3. **Detector Loop**: Every 30 seconds, computes current dark set, applies noise firewall, calls localizer.

4. **Localizer (Solution-1)**:
   - **Known topology (40%)**: Walk recorded tree, find live/dark boundaries.
   - **Unknown topology (60%)**: Infer pole order via Prim-style nearest-neighbor from DT, same boundary logic, cap confidence at 0.70.
   - Groups all dark poles sharing a boundary into ONE fault.

5. **Noise Firewall**:
   - Sensor anomaly: dark pole with live children → flag, no ticket
   - Scheduled outage: suppress within ±45min buffer, log
   - FW 1.2 silent group: live upstream + group silent → fault
   - Single silent pole: wait for corroboration

6. **Ticket Manager**: Creates ticket from fault, manages lifecycle, auto-verifies from telemetry every 30s.

## Localization Algorithm Detail

### Input
- `poles`: list of `PoleRec` (pole_id, lat, lon, dt_id, feeder_id, seq_on_line?, parent_pole_id?, pincode?)
- `dt_positions`: {dt_id: (lat, lon)}
- `dark_reported`: set of pole_ids currently reporting dark
- `report_coverage`: fraction of dark poles that sent power_lost (vs silent)

### Output
List of `Fault` objects, each with:
- `fault_id`, `dt_id`, `feeder_id`, `kind` (span|dt|feeder)
- `upstream_pole`, `downstream_pole` (None for DT/feeder faults)
- `lat`, `lon`, `pincode` (midpoint of span, or downstream pole, or DT area)
- `downstream_count`, `confidence` (0..1), `topology_source` (recorded|inferred)
- `reason`: human-readable explanation
- `dark_poles`: list of affected pole_ids

### Boundary Detection Pseudocode
```
for each DT:
    build parent map (recorded if all poles have parent_pole_id, else inferred)
    kids = children_map(parent)
    dark = dark_reported ∩ poles_in_DT
    
    for each dark pole D:
        if D already claimed: continue
        parent = parent_map[D]
        children = kids[D]
        
        # Sensor anomaly: dark with live children
        if any(child not in dark for child in children):
            anomalies.add(D)
            continue
            
        # Boundary: parent is live (or D is first pole)
        if parent is None or parent not in dark:
            subtree = all downstream of D
            claimed.update(subtree)
            create Fault(span=parent->D, downstream=dark_in_subtree)
```

### Inferred Topology (60% case)
Prim-style spanning tree from DT:
1. Find pole closest to DT → root (parent=None)
2. While unconnected poles remain:
   - Find unconnected pole CLOSEST to any connected pole
   - Connect it to that nearest connected pole
3. Works well for street-like layouts; fails at forks/tight bends → confidence capped at 0.70

## API Design

All endpoints return JSON. Errors use standard HTTP codes with `{"error": "message"}`.

### Telemetry Ingest
```
POST /api/telemetry
{
  "device_id": "KSPDB-SD07-D0112-4431",
  "pole_id": "P-024431",
  "event": "power_lost",
  "energized": false,
  "ts": "2026-07-29T02:14:07.412Z",
  "seq": 88213,
  "battery_mv": 3480,
  "rssi": -91,
  "fw": "1.4.2"
}
Response: {"accepted": true}
```
Deduplication: per device, keep highest `seq`. Ignores duplicates and stale retries.

### Ticket Endpoints
```
GET /api/tickets?status=detected
GET /api/tickets/{id}
POST /api/tickets/{id}/acknowledge
POST /api/tickets/{id}/assign    {"crew_id": "CREW-01"}
POST /api/tickets/{id}/resolve
POST /api/tickets/{id}/verify    # Telemetry check
```

### Map Data
```
GET /api/poles    # [{pole_id, lat, lon, state, dt_id, feeder_id, last_event, last_received}]
GET /api/dts      # {dt_id: {live, dark, unknown, poles: [...]}}
```

### Simulator Endpoints (for evaluation)
```
POST /api/sim/fault/span    {"upstream_pole", "downstream_pole", "dt_id", "feeder_id"}
POST /api/sim/fault/dt      {"dt_id", "feeder_id"}
POST /api/sim/fault/feeder  {"feeder_id"}
POST /api/sim/repair        {"fault_id"}
POST /api/sim/outage        {"scope", "target_id", "start", "end", "reason"}
```

## Storage & Internal Model

- **In-memory only** (per brief scope — single subdivision, no persistence needed)
- `IngestPipeline.snapshots`: dict[pole_id] → PoleSnapshot
- `TicketManager.tickets`: dict[ticket_id] → Ticket
- `seq_seen`: dict[device_id] → highest_seq
- `scheduled_outages`: list of ScheduledOutage

No database required. For multi-instance would need Redis + Postgres.

## UI Architecture

Single HTML file served at `/`. Vanilla JS + Leaflet.
- Polls `/api/tickets`, `/api/poles`, `/api/dts` every 15s
- Map: poles as small circles (green/red/gray), faults as large pins (red=recorded, yellow=inferred)
- Ticket list: sorted by urgency, shows confidence bar, inferred badge, reason
- Anomalies tab: sensor anomalies for maintenance scheduling
- Simulator tab: inject faults, repairs, outages

## Performance Targets

| Metric | Target | Achieved |
|--------|--------|----------|
| Fault → localized ticket | <120s p95 | ~30s (detector 30s + processing <1s) |
| Ingest throughput | ≥500 msg/s | In-memory dedup, no DB |
| Burst tolerance | 5000 msg/10s | Batch processing in detector loop |
| UI load | <2s | Static HTML + 3 parallel API calls |
| Restoration → auto-verify | <120s | 30s verification loop |

## Scalability Notes

Current: single process, in-memory, handles one subdivision (~1,300 poles).
To scale to 30 divisions:
- Redis for shared state (snapshots, seq_seen, tickets)
- PostgreSQL for persistence
- Multiple detector workers (partitioned by DT)
- Load balancer + horizontal API scaling
- WebSocket for real-time UI (replace polling)

## Security Notes (Per Brief: Stub Only)

- No authentication implemented (hardcoded operator identity)
- CORS open (`*`) for demo
- In production: JWT auth, role-based access (operator, lineman, admin), TLS, rate limiting