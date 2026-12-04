"""
Telemetry Simulator — produces the EXACT noise patterns from the assignment:

1. HEARTBEAT every 15 min +/- 45 sec jitter (when energized)
2. On power LOSS: firmware >= 1.3 attempts ONE 'power_lost' from capacitor (70% success)
   firmware 1.2.x (8% of fleet) -> NO power_lost, just stops heartbeating
3. On power RETURN: 'boot' then 'power_restored' within ~20 sec
4. AT-LEAST-ONCE delivery: duplicates happen, retries up to 6 hours
5. ~4% of fleet offline at any moment (dead modem, vandalism, etc.)
6. Clock skew up to +/- 90 sec across devices
7. Messages arrive out of order (downstream can arrive before upstream)
8. Scheduled load shedding feed (with 20-40 min overrun, 10% cancelled)

The simulator is DRIVEN by a fault scenario: you tell it "break span X->Y at time T"
and it generates the message stream that would result.
"""
import random
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional
from enum import Enum

class EventType(Enum):
    HEARTBEAT = "heartbeat"
    POWER_LOST = "power_lost"
    POWER_RESTORED = "power_restored"
    BOOT = "boot"

class Firmware(Enum):
    V1_2 = "1.2.5"
    V1_3 = "1.3.2"
    V1_4 = "1.4.2"

@dataclass
class DeviceConfig:
    device_id: str
    pole_id: str
    firmware: Firmware
    battery_mv: int          # 3200-3800, below 3200 -> dying msg likely fails
    rssi: int                # -60 to -100, worse = more drops
    is_online: bool = True   # 4% offline
    clock_skew_sec: int = 0  # -90..+90

@dataclass
class TelemetryMsg:
    device_id: str
    pole_id: str
    event: str
    energized: bool
    ts: str
    seq: int
    battery_mv: int
    rssi: int
    fw: str
    # internal: true_wall_time for ordering checks
    true_wall_time: datetime

@dataclass
class FaultScenario:
    """Describes one injected fault."""
    fault_id: str
    kind: str          # 'span' | 'dt' | 'feeder'
    upstream_pole: Optional[str]
    downstream_pole: Optional[str]
    dt_id: str
    feeder_id: str
    start_time: datetime
    end_time: Optional[datetime] = None   # None = not repaired yet
    affected_poles: set = field(default_factory=set)

@dataclass
class ScheduledOutage:
    outage_id: str
    scope: str         # 'feeder' | 'dt'
    target_id: str
    start: datetime
    end: datetime
    reason: str
    cancelled: bool = False

class TelemetrySimulator:
    def __init__(self, poles, dts, feeders, ground_truth, seed=42):
        self.rng = random.Random(seed)
        self.poles_by_id = {p.pole_id: p for p in poles}
        self.dts_by_id = {d.dt_id: d for d in dts}
        self.ground_truth = ground_truth
        self.devices: dict[str, DeviceConfig] = {}
        self.seq_counters: dict[str, int] = {}  # per device
        self.active_faults: list[FaultScenario] = []
        self.scheduled_outages: list[ScheduledOutage] = []
        self.current_time = datetime.now(timezone.utc)
        self._init_devices()

    def _init_devices(self):
        for p in self.poles_by_id.values():
            if not p.device_id:
                continue
            fw = self.rng.choices(
                [Firmware.V1_2, Firmware.V1_3, Firmware.V1_4],
                weights=[8, 46, 46])[0]  # 8% on 1.2.x
            self.devices[p.device_id] = DeviceConfig(
                device_id=p.device_id,
                pole_id=p.pole_id,
                firmware=fw,
                battery_mv=self.rng.randint(3200, 3800),
                rssi=self.rng.randint(-100, -60),
                is_online=self.rng.random() > 0.04,
                clock_skew_sec=self.rng.randint(-90, 90)
            )
            self.seq_counters[p.device_id] = 0

    def _next_seq(self, device_id: str) -> int:
        self.seq_counters[device_id] += 1
        return self.seq_counters[device_id]

    def _device_ts(self, true_time: datetime, device: DeviceConfig) -> str:
        """Apply device clock skew and return ISO string."""
        skewed = true_time + timedelta(seconds=device.clock_skew_sec)
        return skewed.isoformat().replace('+00:00', 'Z')

    def _make_msg(self, device: DeviceConfig, event: EventType, energized: bool,
                  true_time: datetime) -> TelemetryMsg:
        return TelemetryMsg(
            device_id=device.device_id,
            pole_id=device.pole_id,
            event=event.value,
            energized=energized,
            ts=self._device_ts(true_time, device),
            seq=self._next_seq(device.device_id),
            battery_mv=device.battery_mv,
            rssi=device.rssi,
            fw=device.firmware.value,
            true_wall_time=true_time
        )

    def _should_succeed(self, device: DeviceConfig) -> bool:
        """70% base, worse if low battery or bad RSSI."""
        prob = 0.7
        if device.battery_mv < 3300:
            prob *= 0.6
        if device.rssi < -90:
            prob *= 0.7
        return self.rng.random() < prob

    # ------------------------------------------------------------
    # HEARTBEATS (steady state, when energized)
    # ------------------------------------------------------------
    def generate_heartbeats(self, duration_min: int, energized_poles: set) -> list[TelemetryMsg]:
        """Generate heartbeats for all energized poles over duration_min minutes."""
        msgs = []
        for dev in self.devices.values():
            if not dev.is_online:
                continue
            if dev.pole_id not in energized_poles:
                continue
            # heartbeats every 15 min +/- 45 sec
            t = self.current_time
            end = t + timedelta(minutes=duration_min)
            while t < end:
                jitter = self.rng.randint(-45, 45)
                hb_time = t + timedelta(seconds=jitter)
                msgs.append(self._make_msg(dev, EventType.HEARTBEAT, True, hb_time))
                t += timedelta(minutes=15)
        return msgs

    # ------------------------------------------------------------
    # FAULT INJECTION & MESSAGE GENERATION
    # ------------------------------------------------------------
    def inject_fault(self, fault: FaultScenario):
        """Add a fault scenario. The simulator will generate messages for it."""
        self.active_faults.append(fault)

    def repair_fault(self, fault_id: str, repair_time: datetime):
        """Mark a fault as repaired at repair_time."""
        for f in self.active_faults:
            if f.fault_id == fault_id:
                f.end_time = repair_time
                break

    def add_scheduled_outage(self, outage: ScheduledOutage):
        self.scheduled_outages.append(outage)

    def _is_pole_energized(self, pole_id: str, at_time: datetime) -> bool:
        """Determine if a pole is energized at a given time, considering all faults/outages."""
        # Check scheduled outages first
        for so in self.scheduled_outages:
            if so.cancelled:
                continue
            if so.scope == 'feeder' and self.poles_by_id[pole_id].feeder_id == so.target_id:
                if so.start <= at_time < so.end + timedelta(minutes=40):  # overrun
                    return False
            if so.scope == 'dt' and self.poles_by_id[pole_id].dt_id == so.target_id:
                if so.start <= at_time < so.end + timedelta(minutes=40):
                    return False
        # Check active faults
        for f in self.active_faults:
            if pole_id in f.affected_poles:
                if f.start_time <= at_time and (f.end_time is None or at_time < f.end_time):
                    return False
        return True

    def _get_downstream_poles(self, fault: FaultScenario) -> set:
        """Get all poles downstream of the fault (darkened by it)."""
        # Use ground truth topology
        affected = set()
        # For span fault: downstream of downstream_pole
        # For DT fault: all poles under that DT
        # For feeder fault: all poles under that feeder
        if fault.kind == 'span' and fault.downstream_pole:
            # walk ground truth
            affected.add(fault.downstream_pole)
            stack = [fault.downstream_pole]
            while stack:
                cur = stack.pop()
                for pid, gt in self.ground_truth.items():
                    if gt['true_parent'] == cur:
                        affected.add(pid)
                        stack.append(pid)
        elif fault.kind == 'dt':
            for pid, gt in self.ground_truth.items():
                if gt['dt_id'] == fault.dt_id:
                    affected.add(pid)
        elif fault.kind == 'feeder':
            for pid, gt in self.ground_truth.items():
                if gt['feeder_id'] == fault.feeder_id:
                    affected.add(pid)
        return affected

    def generate_fault_messages(self, fault: FaultScenario, window_min: int = 60) -> list[TelemetryMsg]:
        """Generate all messages caused by one fault in the [start, start+window] window."""
        msgs = []
        affected = self._get_downstream_poles(fault)
        fault.affected_poles = affected  # cache

        # POWER_LOST messages (at fault start)
        for pole_id in affected:
            dev = self.devices.get(self.poles_by_id[pole_id].device_id)
            if not dev or not dev.is_online:
                continue
            # Only poles that WERE energized and NOW aren't send power_lost
            # In a real system we'd track state; here we assume they were live
            if dev.firmware == Firmware.V1_2:
                # 1.2.x: NO power_lost message, just stops heartbeating
                continue
            if self._should_succeed(dev):
                # Add some spread: not all at exact same instant
                delay = self.rng.randint(0, 30)
                msg_time = fault.start_time + timedelta(seconds=delay)
                msgs.append(self._make_msg(dev, EventType.POWER_LOST, False, msg_time))

        # RESTORATION messages (if repaired)
        msgs.extend(self.generate_restoration_messages(fault))
        return msgs

    def generate_restoration_messages(self, fault: FaultScenario) -> list[TelemetryMsg]:
        if fault.end_time is None:
            return []
        msgs = []
        for pole_id in sorted(fault.affected_poles):
            dev = self.devices.get(self.poles_by_id[pole_id].device_id)
            if not dev or not dev.is_online or not self._is_pole_energized(pole_id, fault.end_time):
                continue
            boot_delay = self.rng.randint(0, 10)
            rest_delay = self.rng.randint(max(5, boot_delay + 1), 20)
            for event, delay in ((EventType.BOOT, boot_delay), (EventType.POWER_RESTORED, rest_delay)):
                event_time = fault.end_time + timedelta(seconds=delay)
                if self._is_pole_energized(pole_id, event_time):
                    msgs.append(self._make_msg(dev, event, True, event_time))
        return msgs

    # ------------------------------------------------------------
    # NOISE: DUPLICATES, REORDER, STALE RETRIES, OFFLINE DEVICES
    # ------------------------------------------------------------
    def add_noise(self, msgs: list[TelemetryMsg], duration_hours: float = 1.0) -> list[TelemetryMsg]:
        """Add duplicates, out-of-order, stale retries (up to 6 hours)."""
        noisy = list(msgs)
        for m in msgs:
            dev = self.devices.get(m.device_id)
            if not dev:
                continue
            # Duplicates: ~10% chance per message
            if self.rng.random() < 0.1:
                # duplicate arrives 1-300 seconds later
                dup_delay = self.rng.randint(1, 300)
                dup = TelemetryMsg(
                    device_id=m.device_id, pole_id=m.pole_id, event=m.event,
                    energized=m.energized, ts=m.ts, seq=m.seq,
                    battery_mv=m.battery_mv, rssi=m.rssi, fw=m.fw,
                    true_wall_time=m.true_wall_time + timedelta(seconds=dup_delay)
                )
                noisy.append(dup)
            # Stale retry: up to 6 hours later (for devices that were offline)
            if self.rng.random() < 0.02:
                stale_delay = self.rng.randint(3600, 6 * 3600)
                stale = TelemetryMsg(
                    device_id=m.device_id, pole_id=m.pole_id, event=m.event,
                    energized=m.energized, ts=m.ts, seq=m.seq,
                    battery_mv=m.battery_mv, rssi=m.rssi, fw=m.fw,
                    true_wall_time=m.true_wall_time + timedelta(seconds=stale_delay)
                )
                noisy.append(stale)
        # Shuffle to simulate out-of-order arrival
        self.rng.shuffle(noisy)
        return noisy

    # ------------------------------------------------------------
    # SCENARIO RUNNER: combine heartbeats + faults + noise over a period
    # ------------------------------------------------------------
    def run_scenario(self, scenario_start: datetime, duration_min: int,
                     faults: list[FaultScenario] = None,
                     outages: list[ScheduledOutage] = None) -> list[TelemetryMsg]:
        """Run a full scenario and return all messages in arrival order (with noise)."""
        end = scenario_start + timedelta(minutes=duration_min)
        initial_seq = self.seq_counters.copy()
        if faults:
            for f in faults:
                self.inject_fault(f)
        if outages:
            for o in outages:
                self.add_scheduled_outage(o)

        # Pre-compute affected poles for each fault
        for f in self.active_faults:
            f.affected_poles = self._get_downstream_poles(f)

        all_msgs = []

        # Check state at each actual, jittered heartbeat time, not at the device timestamp.
        self.current_time = scenario_start
        all_msgs.extend(m for m in self.generate_heartbeats(duration_min, set(self.poles_by_id))
                        if self._is_pole_energized(m.pole_id, m.true_wall_time))

        # 2. Fault messages (power_lost, boot, power_restored)
        for f in self.active_faults:
            all_msgs.extend(self.generate_fault_messages(f, window_min=duration_min))

        # Sequence numbers follow emission time before delayed copies are added.
        all_msgs = [m for m in all_msgs if scenario_start <= m.true_wall_time < end]
        all_msgs.sort(key=lambda m: m.true_wall_time)
        self.seq_counters = initial_seq
        for m in all_msgs:
            m.seq = self._next_seq(m.device_id)
        self.current_time = end

        all_msgs = self.add_noise(all_msgs, duration_hours=duration_min/60.0)
        # Retries can arrive later than the scenario's emission window.
        all_msgs.sort(key=lambda m: m.true_wall_time)
        return all_msgs


# ------------------------------------------------------------
# CONVENIENCE: build a scenario from a simple description
# ------------------------------------------------------------
def create_span_fault(fault_id, upstream, downstream, dt_id, feeder_id, start_time):
    return FaultScenario(
        fault_id=fault_id, kind='span',
        upstream_pole=upstream, downstream_pole=downstream,
        dt_id=dt_id, feeder_id=feeder_id, start_time=start_time
    )

def create_dt_fault(fault_id, dt_id, feeder_id, start_time):
    return FaultScenario(
        fault_id=fault_id, kind='dt',
        upstream_pole=None, downstream_pole=None,
        dt_id=dt_id, feeder_id=feeder_id, start_time=start_time
    )

def create_feeder_fault(fault_id, feeder_id, start_time):
    return FaultScenario(
        fault_id=fault_id, kind='feeder',
        upstream_pole=None, downstream_pole=None,
        dt_id='', feeder_id=feeder_id, start_time=start_time
    )

def create_scheduled_outage(outage_id, scope, target_id, start, end, reason):
    return ScheduledOutage(
        outage_id=outage_id, scope=scope, target_id=target_id,
        start=start, end=end, reason=reason,
        cancelled=False  # caller can set to True for 10% cancelled case
    )

if __name__ == "__main__":
    # Quick smoke test
    import json
    with open('./data/ground_truth.json') as f:
        gt = json.load(f)
    from generate_network import generate_network
    poles, dts, feeders = generate_network(n_dts=5, n_feeders=2, seed=42)
    sim = TelemetrySimulator(poles, dts, feeders, gt, seed=42)
    start = datetime(2026, 7, 29, 2, 14, 0, tzinfo=timezone.utc)
    fault = create_span_fault('F-001', 'P-000005', 'P-000006', 'D-0001', 'F-07-01', start)
    msgs = sim.run_scenario(start, duration_min=30, faults=[fault])
    print(f'Generated {len(msgs)} messages')
    for m in msgs[:10]:
        print(f'  {m.ts} {m.device_id} {m.event} seq={m.seq} energized={m.energized}')
    # Count event types
    from collections import Counter
    print('Event counts:', Counter(m.event for m in msgs))