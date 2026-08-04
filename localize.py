"""
SOLUTION-1 ENGINE -- the heart of the assignment.

I teach this first because EVERYTHING else (ingest, tickets, UI) just feeds
signals into this function and displays what comes out.

The physical fact that makes it work:
    A radial network is a TREE. When one span breaks, everything downstream
    goes dark. The OBSERVABLE is the boundary: last LIVE pole, first DARK pole.
    The fault is on the wire BETWEEN them.

Inputs: a set of poles (with GPS + dt_id + maybe topology) and a set of
"poles currently dark" reported by devices.

Outputs: a list of FAULTS. Each fault = one span (edge), with coords, PIN,
downstream pole count, and a CONFIDENCE plus a human-readable "why".

Design decisions (the brief says document these):
  - If topology known  -> walk the recorded tree. Confidence HIGH.
  - If topology missing -> infer the order geometrically (nearest-neighbor
    walk from the DT), run the SAME boundary logic, mark topology_source
    = "inferred" and cap confidence. Never silently pretend we knew.
  - A dark pole with LIVE children is physically impossible as a line fault
    -> that device is lying / its lamp circuit broke. NO ticket. We surface
    it as a "sensor anomaly", which is good product judgement, not noise.
  - We returned ONE fault per live/dark boundary, so one snapped wire that
    darkens 40 poles = ONE ticket, never 40.
"""
import math
from dataclasses import dataclass, field
from typing import Optional

KM_PER_DEG_LAT = 111.0


def haversine_m(a_lat, a_lon, b_lat, b_lon) -> float:
    """Distance in meters between two lat/lon points (good under a few km)."""
    mlat = math.radians((a_lat + b_lat) / 2)
    dx = (b_lon - a_lon) * 111000 * math.cos(mlat)
    dy = (b_lat - a_lat) * 111000
    return math.hypot(dx, dy)


@dataclass
class PoleRec:
    pole_id: str
    lat: float
    lon: float
    dt_id: str
    feeder_id: str
    seq_on_line: Optional[int] = None
    parent_pole_id: Optional[str] = None
    pincode: Optional[str] = None


@dataclass
class Fault:
    fault_id: str
    dt_id: str
    feeder_id: str
    kind: str                    # "span" | "dt" | "feeder" | "unknown"
    upstream_pole: Optional[str]
    downstream_pole: Optional[str]
    lat: float
    lon: float
    pincode: Optional[str]
    downstream_count: int
    confidence: float            # 0..1
    topology_source: str         # "recorded" | "inferred"
    reason: str                  # human-readable explanation for the operator
    dark_poles: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Topology inference (the 60% case) -- nearest-neighbor walk from the DT
# ---------------------------------------------------------------------------
def infer_topology(poles: list[PoleRec], dt_lat: float, dt_lon: float):
    """Return {pole_id: parent_pole_id} guessed from geography.

    Idea: power is laid along streets, so each pole's parent is probably the
    nearest pole that is CLOSER to the transformer than it is. Start at the
    pole nearest the DT, then repeatedly attach the nearest unattached pole to
    the growing connected set (this is basically Prim's spanning-tree step,
    which for a street-like layout recovers the true order most of the time).

    Honest limitation (written in DECISIONS.md): at forks and tight bends the
    nearest pole is not always the true parent, so inferred topology can be
    wrong -- which is why we CAP confidence on inferred answers.
    """
    parent: dict[str, Optional[str]] = {}
    if not poles:
        return parent
    # distance from DT for each pole
    dist_dt = {p.pole_id: haversine_m(p.lat, p.lon, dt_lat, dt_lon) for p in poles}
    # start from the closest pole to the DT
    remaining = {p.pole_id: p for p in poles}
    first = min(remaining.values(), key=lambda p: dist_dt[p.pole_id])
    parent[first.pole_id] = None
    connected = {first.pole_id: first}
    remaining.pop(first.pole_id)
    # Prim-style: attach nearest remaining pole to its nearest connected pole
    while remaining:
        best_pair, best_d = None, float("inf")
        for rid, rp in remaining.items():
            for cid, cp in connected.items():
                d = haversine_m(rp.lat, rp.lon, cp.lat, cp.lon)
                if d < best_d:
                    best_d, best_pair = d, (rid, cid)
        rid, cid = best_pair
        parent[rid] = cid
        connected[rid] = remaining.pop(rid)
    return parent


# ---------------------------------------------------------------------------
# Core boundary detection (works on recorded OR inferred topology)
# ---------------------------------------------------------------------------
def _children_map(parent: dict[str, Optional[str]]):
    kids: dict[str, list[str]] = {}
    for pid, par in parent.items():
        kids.setdefault(par, []).append(pid)
    return kids


def _downstream(start: str, kids: dict[str, list[str]]) -> list[str]:
    """All poles electrically downstream of `start`, including it."""
    out, stack = [], [start]
    while stack:
        cur = stack.pop()
        out.append(cur)
        stack.extend(kids.get(cur, []))
    return out


def localize_dt_faults(dt_id: str, feeder_id: str,
                       poles: list[PoleRec],
                       dark: set[str],
                       live: set[str],
                       parent: dict[str, Optional[str]],
                       topology_source: str) -> tuple[list[Fault], list[str]]:
    """Find faults on ONE transformer given current dark set.

    Returns (faults, sensor_anomalies). A sensor anomaly is a pole reported
    dark whose children are still live -- physically impossible as a wire
    fault, so we flag it instead of alarming.
    """
    kids = _children_map(parent)
    faults: list[Fault] = []
    anomalies: list[str] = []

    # A fault boundary = a DARK pole whose parent is LIVE (or has no parent).
    # Only dark poles matter; a live pole is never a boundary.
    dark_in_dt = dark & set(parent.keys())
    claimed: set[str] = set()

    for pid in sorted(dark_in_dt):
        if pid in claimed:
            continue
        par = parent.get(pid)
        parent_dark = par in dark_in_dt if par else False
        # children status: are all children dark too? If a child is LIVE and
        # this pole is dark -> impossible -> sensor anomaly. UNKNOWN children
        # are inconclusive and must not count as live.
        children = [c for c in kids.get(pid, [])]
        # Only explicitly LIVE children disprove a wire fault. UNKNOWN (silent /
        # undelivered telemetry) is inconclusive — must not count as live.
        child_live = any(c in live for c in children)

        if child_live:
            anomalies.append(pid)
            continue

        # Boundary = first dark pole whose parent is explicitly LIVE (or DT root).
        # UNKNOWN parent is not evidence the span is intact — partial delivery
        # must not fragment one dark subtree into multiple tickets.
        parent_live = par is None or par in live
        if not parent_dark and parent_live:
            subtree = _downstream(pid, kids)
            # how many of this subtree are actually dark (sanity)
            dark_sub = [x for x in subtree if x in dark_in_dt]
            claimed.update(subtree)
            up = par  # last live pole (None if DT itself is first)
            down = pid  # first dark pole
            kind = "dt" if up is None else "span"
            faults.append(Fault(
                fault_id=f"{dt_id}:{down}",
                dt_id=dt_id, feeder_id=feeder_id, kind=kind,
                upstream_pole=up, downstream_pole=down,
                lat=0.0, lon=0.0, pincode=None,
                downstream_count=len(dark_sub),
                confidence=0.0, topology_source=topology_source,
                reason="", dark_poles=dark_sub,
            ))
    return faults, anomalies


# ---------------------------------------------------------------------------
# Confidence + human-readable reason
# ---------------------------------------------------------------------------
def score_fault(f: Fault, pole_by_id: dict[str, PoleRec],
                report_coverage: float) -> None:
    """Fill in coords, pincode, confidence, reason. Mutates f."""
    up = pole_by_id.get(f.upstream_pole) if f.upstream_pole else None
    dn = pole_by_id.get(f.downstream_pole) if f.downstream_pole else None
    # location: midpoint of span if known, else the downstream pole, else DT area
    if up and dn:
        f.lat = (up.lat + dn.lat) / 2
        f.lon = (up.lon + dn.lon) / 2
        f.pincode = dn.pincode or up.pincode
    elif dn:
        f.lat, f.lon, f.pincode = dn.lat, dn.lon, dn.pincode

    # confidence components
    conf = 1.0
    if f.topology_source == "inferred":
        conf *= 0.7          # we guessed the wiring; honest discount
    conf *= (0.5 + 0.5 * report_coverage)  # few reporting poles -> less sure
    if f.kind == "dt":
        conf *= 0.85         # whole-DT dark is clear but span is unknown
    f.confidence = round(min(conf, 0.98), 2)

    topo = "recorded wiring" if f.topology_source == "recorded" else "inferred wiring (60% case)"
    name = (f"{f.upstream_pole} -> {f.downstream_pole}" if f.upstream_pole
            else f"transformer {f.dt_id} HT fuse / DT fault (all poles dark)")
    f.reason = (f"{f.kind.upper()} fault on {name}. "
                f"{f.downstream_count} pole(s) dark downstream. "
                f"Located from {topo}.")


def localize(poles: list[PoleRec], dt_positions: dict[str, tuple[float, float]],
             dark_reported: set[str], live_reported: set[str],
             report_coverage: float = 1.0):
    """Top-level: group dark poles by DT and localize each group.

    Returns (faults, anomalies). Multiple simultaneous faults are handled
    naturally: each live/dark boundary becomes its own Fault, and two separate
    boundaries are never merged.
    """
    pole_by_id = {p.pole_id: p for p in poles}
    by_dt: dict[str, list[PoleRec]] = {}
    for p in poles:
        by_dt.setdefault(p.dt_id, []).append(p)

    all_faults: list[Fault] = []
    all_anoms: list[str] = []
    for dt_id, dt_poles in by_dt.items():
        # choose topology: recorded if present on all poles, else infer
        if all(p.parent_pole_id is not None or p.seq_on_line == 1 for p in dt_poles):
            parent = {p.pole_id: p.parent_pole_id for p in dt_poles}
            src = "recorded"
        else:
            dt_lat, dt_lon = dt_positions[dt_id]
            parent = infer_topology(dt_poles, dt_lat, dt_lon)
            src = "inferred"
        faults, anoms = localize_dt_faults(dt_id, dt_poles[0].feeder_id,
                                           dt_poles, dark_reported, live_reported,
                                           parent, src)
        for f in faults:
            score_fault(f, pole_by_id, report_coverage)
        all_faults.extend(faults)
        all_anoms.extend(anoms)
    return all_faults, all_anoms
