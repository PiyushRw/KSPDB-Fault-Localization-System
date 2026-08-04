"""
Synthet network generator for the KSPDB fault-localization assignment.

We generate a realistic SHAPE, not full 38,400-pole scale (the brief allows a
few thousand poles as long as proportions hold).

Key realism properties (from the assignment docs):
- Radial tree: DT -> poles in order, with occasional branches.
- ~60% of DTs have MISSING topology (seq_on_line / parent_pole_id = "").
- ~9% of poles have no device.
- ~3% of poles missing pincode.
- Line length up to ~1.4 km from the DT, 1-5 branches.
- 9..240 poles per DT (median ~70).

Design choices (explained in the PDF lesson):
- We place a DT at a random point in the city box (Bangalore-ish coords).
- Each DT "grows" its pole line as a random walk so the geometry looks like a
  street, not a star burst. Branches fork off random mid poles.
- We RECORD ground truth topology in memory regardless; we simply WITHHOLD it
  from the CSV for 60% of DTs to simulate the real world.
"""
import csv
import math
import random
from dataclasses import dataclass, field

# Bangalore-ish bounding box (degrees). ~0.009 deg ~= 1 km.
CITY_CENTER = (12.9716, 77.5946)  # (lat, lon)
KM_PER_DEG_LAT = 111.0
KM_PER_DEG_LON = 111.0 * math.cos(math.radians(CITY_CENTER[0]))


@dataclass
class Pole:
    pole_id: str
    lat: float
    lon: float
    feeder_id: str
    dt_id: str
    seq_on_line: int | None      # None if topology withheld
    parent_pole_id: str | None   # None if topology withheld
    pole_type: str
    ward: str
    pincode: str | None          # None for ~3%
    device_id: str | None        # None for ~9%
    # ground truth (never written to the "registry" we give the algorithm)
    true_parent: str
    true_seq: int


@dataclass
class DT:
    dt_id: str
    feeder_id: str
    lat: float
    lon: float
    poles: list[Pole] = field(default_factory=list)
    topology_known: bool = True  # False for ~60%


def _m_to_deg_lat(m: float) -> float:
    return m / (KM_PER_DEG_LAT * 1000.0)


def _m_to_deg_lon(m: float) -> float:
    return m / (KM_PER_DEG_LON * 1000.0)


def _random_point(center, spread_m, rng):
    dlat = _m_to_deg_lat(rng.uniform(-spread_m, spread_m))
    dlon = _m_to_deg_lon(rng.uniform(-spread_m, spread_m))
    return (center[0] + dlat, center[1] + dlon)


def grow_dt(dt: DT, n_poles: int, rng: random.Random, pole_counter: list[int],
            ward: str, pincode: str) -> None:
    """Grow a DT's pole set as a random-walk line with optional branches."""
    # main run: a random walk away from the DT, steps ~25-45 m like real spans
    main_len = max(5, int(n_poles * 0.6))
    lat, lon = dt.lat, dt.lon
    heading = rng.uniform(0, 2 * math.pi)
    main_poles: list[Pole] = []
    # poles per DT: 9..240 median ~70
    for i in range(main_len):
        step_m = rng.uniform(25, 45)
        heading += rng.uniform(-0.35, 0.35)  # gentle meander like a road
        lat += _m_to_deg_lat(step_m * math.cos(heading))
        lon += _m_to_deg_lon(step_m * math.sin(heading))
        pole_counter[0] += 1
        p = Pole(
            pole_id=f"P-{pole_counter[0]:06d}",
            lat=round(lat, 6), lon=round(lon, 6),
            feeder_id=dt.feeder_id, dt_id=dt.dt_id,
            seq_on_line=None, parent_pole_id=None,
            pole_type=rng.choice(["LT-9m-PCC", "LT-8m-Steel"]),
            ward=ward,
            pincode=pincode if rng.random() > 0.03 else None,
            device_id=None,
            true_parent=(main_poles[-1].pole_id if main_poles else ""),
            true_seq=i + 1,
        )
        main_poles.append(p)
    dt.poles.extend(main_poles)

    # branches: fork off some mid poles
    remaining = n_poles - main_len
    n_branches = rng.randint(1, 4) if remaining > 0 else 0
    for _ in range(n_branches):
        if remaining <= 0 or len(main_poles) < 6:
            break
        start = rng.choice(main_poles[3:-2])
        b_len = min(remaining, rng.randint(3, max(3, int(n_poles * 0.2))))
        lat, lon = start.lat, start.lon
        heading = rng.uniform(0, 2 * math.pi)
        prev = start
        for _ in range(b_len):
            step_m = rng.uniform(25, 45)
            heading += rng.uniform(-0.3, 0.3)
            lat += _m_to_deg_lat(step_m * math.cos(heading))
            lon += _m_to_deg_lon(step_m * math.sin(heading))
            pole_counter[0] += 1
            p = Pole(
                pole_id=f"P-{pole_counter[0]:06d}",
                lat=round(lat, 6), lon=round(lon, 6),
                feeder_id=dt.feeder_id, dt_id=dt.dt_id,
                seq_on_line=None, parent_pole_id=None,
                pole_type=rng.choice(["LT-9m-PCC", "LT-8m-Steel"]),
                ward=ward,
                pincode=pincode if rng.random() > 0.03 else None,
                device_id=None,
                true_parent=prev.pole_id,
                true_seq=prev.true_seq + 1,  # rough; branch depth
            )
            dt.poles.append(p)
            prev = p
            remaining -= 1


def generate_network(n_dts: int = 20, n_feeders: int = 4, seed: int = 42):
    """Generate a synthetic subdivision. Returns (poles, dts, feeders)."""
    rng = random.Random(seed)
    pole_counter = [0]
    dts: list[DT] = []
    feeders = [f"F-07-{i:02d}" for i in range(1, n_feeders + 1)]

    for i in range(n_dts):
        dt_id = f"D-{i+1:04d}"
        feeder = feeders[i % n_feeders]
        lat, lon = _random_point(CITY_CENTER, spread_m=2500, rng=rng)
        dt = DT(dt_id=dt_id, feeder_id=feeder, lat=lat, lon=lon)
        # 60% of DTs have unknown topology
        dt.topology_known = rng.random() > 0.60
        n_poles = rng.choice([rng.randint(9, 40), rng.randint(40, 120), rng.randint(120, 240)])
        ward = f"W-{rng.randint(80, 90)}"
        pincode = str(rng.choice([560078, 560068, 560011, 560034]))
        grow_dt(dt, n_poles, rng, pole_counter, ward, pincode)
        # fill in seq/parent only for known-topology DTs
        if dt.topology_known:
            for p in dt.poles:
                p.seq_on_line = p.true_seq
                p.parent_pole_id = p.true_parent
        dts.append(dt)

    poles = [p for dt in dts for p in dt.poles]
    # ~91% of poles get devices
    for i, p in enumerate(poles):
        if rng.random() <= 0.91:
            p.device_id = f"KSPDB-SD07-{p.dt_id}-{i % 10000:04d}"
    return poles, dts, feeders


def write_csvs(poles, dts, out_dir: str):
    import os
    os.makedirs(out_dir, exist_ok=True)
    with open(f"{out_dir}/poles.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["pole_id", "lat", "lon", "feeder_id", "dt_id", "seq_on_line",
                    "parent_pole_id", "pole_type", "ward", "pincode", "device_id"])
        for p in poles:
            w.writerow([p.pole_id, p.lat, p.lon, p.feeder_id, p.dt_id,
                        p.seq_on_line if p.seq_on_line is not None else "",
                        p.parent_pole_id if p.parent_pole_id is not None else "",
                        p.pole_type, p.ward,
                        p.pincode if p.pincode else "",
                        p.device_id if p.device_id else ""])
    with open(f"{out_dir}/dts.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["dt_id", "feeder_id", "lat", "lon", "capacity_kva", "households_served"])
        for d in dts:
            w.writerow([d.dt_id, d.feeder_id, d.lat, d.lon,
                        random.choice([100, 250, 500]), len(d.poles) * 3])
    return f"{out_dir}/poles.csv", f"{out_dir}/dts.csv"


def write_ground_truth(poles, out_dir: str):
    """Write the TRUE topology the algorithm never sees. The simulator and
    the test-suite use this to cause faults and to grade the detector."""
    import json, os
    os.makedirs(out_dir, exist_ok=True)
    truth = {p.pole_id: {"true_parent": p.true_parent, "true_seq": p.true_seq,
                         "dt_id": p.dt_id, "feeder_id": p.feeder_id,
                         "lat": p.lat, "lon": p.lon} for p in poles}
    with open(f"{out_dir}/ground_truth.json", "w") as f:
        json.dump(truth, f)


if __name__ == "__main__":
    import sys
    out_dir = sys.argv[1] if len(sys.argv) > 1 else "./data"
    poles, dts, feeders = generate_network(n_dts=20, n_feeders=4, seed=42)
    print(f"Generated {len(poles)} poles across {len(dts)} DTs on {len(feeders)} feeders")
    known = sum(1 for d in dts if d.topology_known)
    print(f"Topology KNOWN for {known} DTs, UNKNOWN for {len(dts)-known} DTs (~60%)")
    with_dev = sum(1 for p in poles if p.device_id)
    print(f"Poles with devices: {with_dev} ({100*with_dev/len(poles):.0f}%)  target ~91%")
    write_csvs(poles, dts, out_dir)
    write_ground_truth(poles, out_dir)
    print(f"Wrote CSVs + ground_truth.json to {out_dir}/")
