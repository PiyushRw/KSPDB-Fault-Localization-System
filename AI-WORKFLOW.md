# AI-WORKFLOW.md — Development Process & Design Rationale

## 1. System Architecture Overview

The KSPDB Fault Localization System uses a modular, layered architecture where each
layer has a single responsibility and a clean interface:

```
 Telemetry Devices  ──►  Ingest Pipeline  ──►  Fault Localizer  ──►  Ticket Manager  ──►  REST API + UI
   (simulator.py)         (ingest.py)         (localize.py)        (tickets.py)        (api_fastapi.py)
```

### Layer responsibilities

| Layer | File | Responsibility |
|-------|------|---------------|
| **Network Generator** | `generate_network.py` | Produces a synthetic but realistic pole/DT/feeder network with configurable topology coverage (~60% missing), device coverage (~91%), and geographic realism. |
| **Simulator** | `simulator.py` | Generates the telemetry stream a real KSPDB deployment would produce: heartbeats, power_lost/restored events, firmware-dependent behavior, duplicates, clock skew, stale retries, and out-of-order arrival. |
| **Ingest Pipeline** | `ingest.py` | Accepts raw telemetry, deduplicates by (device_id, seq), tracks per-pole state, applies the **Noise Firewall** (sensor anomaly filter, scheduled outage suppression, single-silent-pole filtering), and runs periodic fault detection. |
| **Fault Localizer** | `localize.py` | The core algorithm. Groups dark poles by DT, uses recorded topology where available or infers it geometrically (Prim's MST from DT), finds live/dark boundaries in the tree, and emits one `Fault` per boundary with coordinates, confidence, and a human-readable explanation. |
| **Ticket Manager** | `tickets.py` | Manages the ticket lifecycle (detected → acknowledged → crew_assigned → resolved → verified → closed) with telemetry-verified closure — a lineman saying "fixed" is not enough; the system must see poles come back live. |
| **API + UI** | `api_fastapi.py` | FastAPI REST API serving all data endpoints plus an embedded single-page UI with a Leaflet map, ticket list, and simulator controls. |

## 2. Key Design Decisions

### 2.1. One Fault Per Live/Dark Boundary

**Decision:** A single wire break that darkens 40 poles produces exactly ONE ticket, not 40.

**Rationale:** The physical fact that a radial network is a tree means a wire break
at one point darkens everything downstream. The boundary between the last live pole
and the first dark pole *is* the fault location. Alarming on every dark pole would
flood the operator with noise.

### 2.2. Topology Inference via Nearest-Neighbor (Prim's MST)

**Decision:** For the ~60% of DTs with missing topology, we infer parent-child
relationships by building a minimum spanning tree from the DT outward using
geographic distance.

**Rationale:** Power lines follow streets, so each pole's physical parent is
usually its nearest neighbor that is closer to the transformer. This heuristic
recovers the correct order in most cases. We honestly cap confidence at 0.7× for
inferred topology and label it `topology_source: "inferred"` so operators know
the wiring was guessed.

**Limitation:** At forks and tight bends, the nearest pole may not be the true
parent. This is documented and the confidence penalty reflects it.

### 2.3. Sensor Anomaly Detection (Don't Cry Wolf)

**Decision:** A dark pole whose children are still live is physically impossible
as a wire fault — the device is malfunctioning, not the power line. We suppress
the alarm and surface it as a "sensor anomaly."

**Rationale:** Without this filter, a single bad modem could generate a false
fault ticket. The Noise Firewall in `ingest.py` implements this check before
the localizer even runs.

### 2.4. Telemetry-Verified Closure

**Decision:** Tickets cannot transition from RESOLVED to VERIFIED unless the
pipeline's live state confirms all affected poles are back to LIVE.

**Rationale:** The brief explicitly requires this: "restoration must be verified
from telemetry, not from a button click." If a lineman marks a ticket resolved
but poles are still dark, the system pushes back with a specific error listing
which poles remain dark.

### 2.5. Module-Level App for Docker/Uvicorn

**Decision:** The FastAPI `app` object is created at module level, not inside
`if __name__ == "__main__"`.

**Rationale:** Uvicorn imports the module and looks for the `app` attribute.
`if __name__ == "__main__"` only runs when the file is executed directly with
`python api_fastapi.py`, which bypasses uvicorn's import mechanism. Module-level
initialization ensures `docker compose up` works correctly.

### 2.6. Startup Heartbeat Seeding

**Decision:** On startup, we generate and ingest 15 minutes of heartbeats for
all poles so they start as LIVE instead of UNKNOWN.

**Rationale:** Without this, every pole would show as grey/unknown on the map
until a message arrives. Since the simulator is synthetic, there's no "real"
device sending data — we need to bootstrap the initial state.

## 3. Walk-Through: `localize_dt_faults()` Function

**Location:** `localize.py`, lines 135-186.

This function finds faults on ONE transformer given the current set of dark poles.
Here's how it works step by step:

### Input
- `dt_id`, `feeder_id`: which transformer we're analyzing
- `poles`: list of `PoleRec` objects under this DT
- `dark`: set of pole IDs currently dark (from the Noise Firewall)
- `parent`: dict mapping `pole_id → parent_pole_id` (recorded or inferred)
- `topology_source`: `"recorded"` or `"inferred"`

### Algorithm

1. **Build children map:** From the `parent` dict, build a reverse map so we can
   walk downstream from any pole.

2. **Filter dark poles to this DT:** Intersect the global dark set with poles
   belonging to this DT.

3. **For each dark pole (sorted for determinism):**
   - Skip if already claimed by a previously found fault's subtree.
   - Check if parent is dark → if so, this pole is *downstream* of an already-found
     boundary, not a new one.
   - Check if any child is live → if so, this is **physically impossible** as a wire
     fault (sensor anomaly). Skip and record as anomaly.
   - If parent is live (or absent) → **this is a fault boundary!** The wire between
     the parent and this pole is broken.

4. **For each boundary found:**
   - Walk downstream to find all poles in the affected subtree.
   - Create a `Fault` object with the span (upstream→downstream), kind, and dark pole
     list.
   - Mark the entire subtree as "claimed" so we don't double-count.

### Output
- `faults`: list of `Fault` objects (one per boundary)
- `anomalies`: list of pole IDs that are dark-with-live-children (sensor issues)

### Why This Works
The key insight is that in a tree (radial network), a single break creates exactly
one boundary. By walking the tree and finding where LIVE transitions to DARK, we
pinpoint the broken span without needing to know the exact failure mechanism.

## 4. Development Process

The system was built in phases, each adding a layer:

1. **Phase 1 — Localizer (`localize.py`):** Pure algorithm, no I/O. Takes poles + dark
   set, returns faults. Tested with hand-crafted scenarios.

2. **Phase 2 — Simulator (`simulator.py`):** Generates realistic telemetry streams
   matching all noise patterns from the assignment brief (duplicates, clock skew,
   firmware-dependent behavior, stale retries).

3. **Phase 3 — Ingest Pipeline (`ingest.py`):** Connects simulator output to the
   localizer. Adds deduplication, state tracking, and the Noise Firewall.

4. **Phase 4 — Tickets (`tickets.py`):** Ticket lifecycle with telemetry-verified
   closure.

5. **Phase 5 — API + UI (`api_fastapi.py`):** FastAPI REST API with embedded
   Leaflet-based dashboard. Simulator controls wired to real `TelemetrySimulator`.

Each phase was validated independently before integration. The `if __name__ == "__main__"`
blocks in each file serve as standalone smoke tests.

## 5. Testing Strategy

- **Unit-level smoke tests:** Each module's `__main__` block runs a self-contained
  scenario (generate network → simulate fault → ingest → detect → create ticket).
- **Integration via `demo.sh`:** Builds Docker, starts services, and walks through
  the inject-fault → see-ticket → repair → auto-verify flow.
- **Manual UI testing:** The embedded dashboard provides visual verification of pole
  states, fault markers, and ticket lifecycle.
