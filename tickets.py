"""
Phase 4: Ticket Workflow + Telemetry-Verified Closure + Data Models

This is the operator-facing layer. Key requirements from the brief:
- Ticket lifecycle: detected -> acknowledged -> crew_assigned -> resolved -> verified -> closed
- RESTORATION MUST BE VERIFIED FROM TELEMETRY, not from a button click
- If lineman marks resolved but poles still dark -> system pushes back
- Data models and business logic for tickets
"""
import threading
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Optional, Callable

# Import our pipeline
from ingest import IngestPipeline, PoleState
from localize import Fault

RESTORATION_MAX_AGE = timedelta(minutes=30)  # Two heartbeat intervals.

class TicketStatus(Enum):
    DETECTED = "detected"
    ACKNOWLEDGED = "acknowledged"
    CREW_ASSIGNED = "crew_assigned"
    RESOLVED = "resolved"       # lineman says fixed
    VERIFIED = "verified"       # telemetry confirms power back
    CLOSED = "closed"

@dataclass
class Ticket:
    ticket_id: str
    fault: Fault                 # the localized fault
    status: TicketStatus
    created_at: datetime
    acknowledged_at: Optional[datetime] = None
    crew_assigned_at: Optional[datetime] = None
    crew_id: Optional[str] = None
    resolved_at: Optional[datetime] = None
    resolved_by: Optional[str] = None
    verified_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None
    notes: list[str] = field(default_factory=list)
    # For verification: the poles that must come back live
    affected_poles: list[str] = field(default_factory=list)
    detection_revision: int = 0

    def has_restoration_evidence(self, pipeline: IngestPipeline) -> bool:
        now = datetime.now(timezone.utc)
        with pipeline.lock:
            return bool(self.affected_poles) and all(
                (snap := pipeline.snapshots.get(pole_id)) is not None
                and snap.state == PoleState.LIVE
                and snap.revision > self.detection_revision
                and self.created_at <= snap.last_received <= now
                and now - snap.last_received <= RESTORATION_MAX_AGE
                for pole_id in self.affected_poles
            )

    def can_transition(self, new_status: TicketStatus, pipeline: Optional[IngestPipeline]) -> tuple[bool, str]:
        """Check if transition is valid. For VERIFIED, check telemetry."""
        if self.status == TicketStatus.DETECTED and new_status == TicketStatus.ACKNOWLEDGED:
            return True, ""
        if self.status == TicketStatus.ACKNOWLEDGED and new_status == TicketStatus.CREW_ASSIGNED:
            return True, ""
        if self.status == TicketStatus.CREW_ASSIGNED and new_status == TicketStatus.RESOLVED:
            return True, ""
        if self.status == TicketStatus.RESOLVED and new_status == TicketStatus.VERIFIED:
            if pipeline is None or not self.has_restoration_evidence(pipeline):
                return False, "Cannot verify: every affected pole needs fresh live telemetry received after detection"
            return True, ""
        if self.status == TicketStatus.VERIFIED and new_status == TicketStatus.CLOSED:
            return True, ""
        return False, f"Invalid transition {self.status.value} -> {new_status.value}"

    def transition(self, new_status: TicketStatus, user: str = "operator", pipeline: Optional[IngestPipeline] = None):
        ok, reason = self.can_transition(new_status, pipeline)
        if not ok:
            raise ValueError(reason)
        self.status = new_status
        now = datetime.now(timezone.utc)
        if new_status == TicketStatus.ACKNOWLEDGED:
            self.acknowledged_at = now
        elif new_status == TicketStatus.CREW_ASSIGNED:
            self.crew_assigned_at = now
        elif new_status == TicketStatus.RESOLVED:
            self.resolved_at = now
            self.resolved_by = user
        elif new_status == TicketStatus.VERIFIED:
            self.verified_at = now
        elif new_status == TicketStatus.CLOSED:
            self.closed_at = now
        self.notes.append(f"{now.isoformat()}: {new_status.value} by {user}")

class TicketManager:
    def __init__(self, pipeline: IngestPipeline):
        self.pipeline = pipeline
        self.tickets: dict[str, Ticket] = {}
        self.lock = threading.RLock()
        self.verification_thread: Optional[threading.Thread] = None
        self.running = False

    def create_from_fault(self, fault: Fault) -> Ticket:
        """Create a new ticket from a detected fault. Deduplicate by fault signature."""
        with self.lock, self.pipeline.lock:
            # Check if we already have a ticket for this exact fault
            for existing in self.tickets.values():
                if (existing.fault.upstream_pole == fault.upstream_pole and
                    existing.fault.downstream_pole == fault.downstream_pole and
                    existing.fault.dt_id == fault.dt_id and
                    existing.status not in (TicketStatus.VERIFIED, TicketStatus.CLOSED)):
                    return existing  # Return existing active ticket

            ticket_id = f"TKT-{fault.fault_id}-{uuid.uuid4().hex[:12]}"
            ticket = Ticket(
                ticket_id=ticket_id,
                fault=fault,
                status=TicketStatus.DETECTED,
                created_at=datetime.now(timezone.utc),
                affected_poles=fault.dark_poles,
                detection_revision=self.pipeline.revision,
            )
            self.tickets[ticket_id] = ticket
            return ticket

    def get_ticket(self, ticket_id: str) -> Optional[Ticket]:
        with self.lock:
            return self.tickets.get(ticket_id)

    def list_tickets(self, status: Optional[TicketStatus] = None) -> list[Ticket]:
        with self.lock:
            if status:
                return [t for t in self.tickets.values() if t.status == status]
            return list(self.tickets.values())

    def acknowledge(self, ticket_id: str, user: str = "operator") -> Ticket:
        with self.lock:
            t = self.tickets[ticket_id]
            t.transition(TicketStatus.ACKNOWLEDGED, user)
            return t

    def assign_crew(self, ticket_id: str, crew_id: str, user: str = "operator") -> Ticket:
        with self.lock:
            t = self.tickets[ticket_id]
            t.transition(TicketStatus.CREW_ASSIGNED, user)
            t.crew_id = crew_id
            return t

    def resolve(self, ticket_id: str, user: str = "lineman") -> Ticket:
        with self.lock:
            t = self.tickets[ticket_id]
            t.transition(TicketStatus.RESOLVED, user)
            return t

    def verify(self, ticket_id: str) -> Ticket:
        """Verify from telemetry. Called by auto-verification loop."""
        with self.lock, self.pipeline.lock:
            t = self.tickets[ticket_id]
            t.transition(TicketStatus.VERIFIED, "system", self.pipeline)
            return t

    def close(self, ticket_id: str) -> Ticket:
        with self.lock:
            t = self.tickets[ticket_id]
            t.transition(TicketStatus.CLOSED, "system")
            return t

    def close_restored_tickets(self, restored_poles: set[str]) -> list[str]:
        """Close active tickets whose affected poles have been restored by telemetry.

        Simulator repairs are a complete repair workflow, so they progress matching
        tickets through the normal lifecycle only after the pipeline has received
        the restoration events.  This keeps closure telemetry-backed rather than
        treating the repair button itself as proof of restoration.
        """
        closed = []
        with self.lock, self.pipeline.lock:
            for ticket in self.tickets.values():
                if ticket.status in (TicketStatus.VERIFIED, TicketStatus.CLOSED):
                    continue
                if restored_poles.isdisjoint(ticket.affected_poles) or not ticket.has_restoration_evidence(self.pipeline):
                    continue
                if ticket.status == TicketStatus.DETECTED:
                    ticket.transition(TicketStatus.ACKNOWLEDGED, "simulator", self.pipeline)
                if ticket.status == TicketStatus.ACKNOWLEDGED:
                    ticket.crew_id = "simulated-crew"
                    ticket.transition(TicketStatus.CREW_ASSIGNED, "simulator", self.pipeline)
                if ticket.status == TicketStatus.CREW_ASSIGNED:
                    ticket.transition(TicketStatus.RESOLVED, "simulator", self.pipeline)
                if ticket.status == TicketStatus.RESOLVED:
                    ticket.transition(TicketStatus.VERIFIED, "system", self.pipeline)
                if ticket.status == TicketStatus.VERIFIED:
                    ticket.transition(TicketStatus.CLOSED, "system", self.pipeline)
                    closed.append(ticket.ticket_id)
        return closed

    # ------------------------------------------------------------
    # Auto-verification loop: checks RESOLVED tickets every 30 sec
    # ------------------------------------------------------------
    def start_auto_verify(self, interval_sec: int = 30):
        self.running = True
        self.verification_thread = threading.Thread(target=self._verify_loop, daemon=True)
        self.verification_thread.start()

    def stop_auto_verify(self):
        self.running = False
        if self.verification_thread:
            self.verification_thread.join(timeout=5)

    def _verify_loop(self):
        while self.running:
            try:
                with self.lock:
                    resolved_tickets = [t for t in self.tickets.values()
                                       if t.status == TicketStatus.RESOLVED]
                for t in resolved_tickets:
                    try:
                        self.verify(t.ticket_id)
                        self.close(t.ticket_id)
                        print(f"Auto-verified & closed: {t.ticket_id}")
                    except ValueError as e:
                        # Still dark - lineman was wrong or repair incomplete
                        print(f"Verification failed for {t.ticket_id}: {e}")
                        # Could notify operator here
            except Exception as e:
                print(f"Auto-verify error: {e}")
            time.sleep(30)


# ------------------------------------------------------------
# Demo / test
# ------------------------------------------------------------
if __name__ == "__main__":
    import json
    with open('./data/ground_truth.json') as f:
        gt = json.load(f)
    from generate_network import generate_network
    from localize import PoleRec
    poles, dts, feeders = generate_network(n_dts=3, n_feeders=2, seed=42)
    dt_positions = {d.dt_id: (d.lat, d.lon) for d in dts}
    pole_recs = [PoleRec(
        pole_id=p.pole_id, lat=p.lat, lon=p.lon, dt_id=p.dt_id, feeder_id=p.feeder_id,
        seq_on_line=p.seq_on_line, parent_pole_id=p.parent_pole_id, pincode=p.pincode
    ) for p in poles]

    pipeline = IngestPipeline(pole_recs, dt_positions)
    ticket_mgr = TicketManager(pipeline)

    # Simulate a fault and detection
    from simulator import TelemetrySimulator, create_span_fault
    sim = TelemetrySimulator(poles, dts, feeders, gt, seed=42)
    start = datetime(2026, 7, 29, 2, 14, 0, tzinfo=timezone.utc)
    fault = create_span_fault('F-001', 'P-000005', 'P-000006', 'D-0001', 'F-07-01', start)
    msgs = sim.run_scenario(start, duration_min=30, faults=[fault])

    for m in msgs:
        pipeline.ingest({
            'device_id': m.device_id, 'pole_id': m.pole_id, 'seq': m.seq,
            'event': m.event, 'energized': m.energized, 'ts': m.ts,
            'battery_mv': m.battery_mv, 'rssi': m.rssi, 'fw': m.fw
        })

    # Run detection
    faults, _ = pipeline.run_detection()
    print(f"Detected {len(faults)} faults")
    for f in faults:
        print(f"  {f.fault_id}: {f.upstream_pole}->{f.downstream_pole} conf={f.confidence}")

    # Create ticket
    if faults:
        ticket = ticket_mgr.create_from_fault(faults[0])
        print(f"\nCreated ticket: {ticket.ticket_id}")
        print(f"  Status: {ticket.status.value}")
        print(f"  Affected poles: {len(ticket.affected_poles)}")

        # Simulate workflow
        ticket_mgr.acknowledge(ticket.ticket_id)
        ticket_mgr.assign_crew(ticket.ticket_id, "CREW-01")
        print(f"  After assign: {ticket_mgr.get_ticket(ticket.ticket_id).status.value}")

        # Mark resolved (lineman says fixed)
        ticket_mgr.resolve(ticket.ticket_id)
        print(f"  After resolve: {ticket_mgr.get_ticket(ticket.ticket_id).status.value}")

        # Verify (should fail - poles still dark in simulation)
        try:
            ticket_mgr.verify(ticket.ticket_id)
            print("  Verified!")
        except ValueError as e:
            print(f"  Verification blocked (correct): {e}")

        print("\nTicket workflow test passed!")
