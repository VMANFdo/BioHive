"""Create and seed the BIO-HIVE demo database.

    python seed.py [path/to/biohive.db] [--with-sample-order]

Layout: 4 zones in a 2x2 grid, 4 aisles per zone (capacity 10), 3 racks per aisle,
one routing hub per zone, one packing station in the centre.
"""
from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from biohive_contracts.enums import ZONE_NEIGHBORS, ZoneId

HERE = Path(__file__).parent
AISLES_PER_ZONE = 4
RACKS_PER_AISLE = 3
AISLE_CAPACITY = 10

# zone -> (x, y) of its hub in metres (2x2 grid, 40 m apart)
HUB_XY = {"A": (0, 0), "B": (40, 0), "C": (0, 40), "D": (40, 40)}
PACK_XY = (20, 20)

PRODUCTS = [  # sku, name, weight, reorder_min
    ("SKU-101", "Bearing set", 2.0, 15),
    ("SKU-205", "Hydraulic valve", 3.5, 8),
    ("SKU-310", "Cable drum", 5.0, 20),
    ("SKU-120", "Fastener pack", 0.5, 30),
    ("SKU-230", "Safety gloves", 0.3, 25),
    ("SKU-340", "LED panel", 1.8, 10),
    ("SKU-450", "Control board", 0.4, 12),
    ("SKU-560", "Pallet strap", 0.2, 40),
]

# sku -> (location, physical, reserved). Matches the examples in the plan.
INVENTORY = [
    ("SKU-101", "A-01-R01", 50, 5),
    ("SKU-205", "C-02-R03", 20, 8),
    ("SKU-310", "D-01-R02", 75, 10),
    ("SKU-120", "B-02-R01", 120, 0),
    ("SKU-230", "B-03-R02", 90, 0),
    ("SKU-340", "C-04-R01", 40, 0),
    ("SKU-450", "D-03-R03", 60, 0),
    ("SKU-560", "A-04-R02", 200, 0),
]

CONFIG = {
    # scoring weights S = wd*D + ww*W + wc*C + wp*P
    "w_distance": 0.35, "w_workload": 0.25, "w_congestion": 0.25, "w_suitability": 0.15,
    # route cost = alpha*L + beta*G + gamma*K
    "alpha": 1.0, "beta": 2.0, "gamma": 5.0,
    # signals
    "congestion_activate": 0.85, "congestion_recover": 0.60,
    "workload_spike": 0.80, "pending_task_spike": 10,
    # timing (seconds)
    "heartbeat_interval_s": 5, "heartbeat_missed_limit": 3,
    "reservation_lease_s": 10, "active_lease_s": 30, "bid_window_s": 2.0,
    "signal_ttl_s": 60, "max_advertised_per_cycle": 5,
    "max_reassignments": 3, "max_hops": 2,
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def build(db_path: str, with_sample_order: bool = False) -> None:
    path = Path(db_path)
    if path.exists():
        path.unlink()
    con = sqlite3.connect(path)
    con.executescript((HERE / "schema.sql").read_text())
    t = now()

    # zones
    for z in ZoneId:
        neigh = ",".join(str(n) for n in ZONE_NEIGHBORS[z])
        con.execute("INSERT INTO zones VALUES (?,?,?)", (z.value, f"Zone {z.value}", neigh))

    # locations + edges
    con.execute("INSERT INTO locations VALUES (?,?,?,?,?,?,?,?,?)",
                ("PACK-01", "B", "PACKING", None, "PACK-01", *PACK_XY, 0, 0))
    for z, (hx, hy) in HUB_XY.items():
        hub = f"{z}-HUB"
        con.execute("INSERT INTO locations VALUES (?,?,?,?,?,?,?,?,?)",
                    (hub, z, "ZONE_HUB", None, hub, hx, hy, 0, 0))
        con.execute("INSERT INTO location_edges VALUES (?,?,?,?,?)", (hub, "PACK-01", 28.0, 0, 0))
        con.execute("INSERT INTO location_edges VALUES (?,?,?,?,?)", ("PACK-01", hub, 28.0, 0, 0))
        for n in range(1, AISLES_PER_ZONE + 1):
            aisle = f"{z}-{n:02d}"
            ax, ay = hx + 6 * n, hy + (5 if z in "AB" else -5)
            con.execute("INSERT INTO locations VALUES (?,?,?,?,?,?,?,?,?)",
                        (aisle, z, "AISLE", hub, aisle, ax, ay, AISLE_CAPACITY, 0))
            dist = float(8 + 4 * n)
            con.execute("INSERT INTO location_edges VALUES (?,?,?,?,?)", (hub, aisle, dist, 0, 0))
            con.execute("INSERT INTO location_edges VALUES (?,?,?,?,?)", (aisle, hub, dist, 0, 0))
            for r in range(1, RACKS_PER_AISLE + 1):
                rack = f"{aisle}-R{r:02d}"
                con.execute("INSERT INTO locations VALUES (?,?,?,?,?,?,?,?,?)",
                            (rack, z, "RACK", aisle, aisle, ax, ay + r, 0, 0))
    # hub-to-hub links between neighbouring zones (distance 40 m)
    for z, neighbours in ZONE_NEIGHBORS.items():
        for n in neighbours:
            con.execute("INSERT OR IGNORE INTO location_edges VALUES (?,?,?,?,?)",
                        (f"{z}-HUB", f"{n}-HUB", 40.0, 0, 0))

    # products + inventory
    for sku, name, w, rmin in PRODUCTS:
        con.execute("INSERT INTO products VALUES (?,?,?,?,?)", (sku, name, w, rmin, ""))
    for sku, loc, phys, res in INVENTORY:
        con.execute("INSERT INTO inventory VALUES (?,?,?,?,?,?,?)", (sku, loc, phys, res, 0, 1, t))
        con.execute("INSERT INTO inventory_transactions VALUES (?,?,?,?,?,?,?,?,?)",
                    (f"TXN-SEED-{sku}", "RECEIVE", sku, loc, phys, None, None, "seed", t))

    # workers: 3 humans per zone + 2 robots
    wid = 0
    for z, (hx, hy) in HUB_XY.items():
        for i in range(3):
            wid += 1
            caps = "PICKING,PACKING" if i == 0 else "PICKING"
            con.execute("INSERT INTO workers VALUES (?,?,?,?,?,?,?,?)",
                        (f"W{wid}", "HUMAN", f"Worker {wid}", z, caps, "08:00", "17:00", 1.2))
            con.execute("INSERT INTO worker_status VALUES (?,?,?,?,?,?,?,?)",
                        (f"W{wid}", z, "AVAILABLE", f"{z}-HUB", 0.0, None, None, t))
    for rid, z in (("R1", "A"), ("R2", "C")):
        con.execute("INSERT INTO workers VALUES (?,?,?,?,?,?,?,?)",
                    (rid, "AMR", f"Robot {rid}", z, "ROBOT_PICKING,PICKING", "00:00", "23:59", 1.5))
        con.execute("INSERT INTO worker_status VALUES (?,?,?,?,?,?,?,?)",
                    (rid, z, "AVAILABLE", f"{z}-HUB", 0.0, None, 0.9, t))

    # config
    for k, v in CONFIG.items():
        con.execute("INSERT INTO config VALUES (?,?,?,?)", (k, "global", str(v), 1))

    # agents
    con.execute("INSERT INTO agent_status VALUES (?,?,?,?,?)", ("global-coordinator", None, "ONLINE", t, 0))
    for z in ZoneId:
        con.execute("INSERT INTO agent_status VALUES (?,?,?,?,?)", (f"zone-agent-{z.value}", z.value, "ONLINE", t, 0))

    if with_sample_order:
        add_sample_order(con, t)

    con.commit()
    con.close()


def add_sample_order(con: sqlite3.Connection, t: str) -> None:
    """ORD-1024 from the plan: three items in zones A, C, D -> three PICKING tasks."""
    con.execute("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?)", ("ORD-1024", "HIGH", "PLANNED", t, None, None, None, None))
    lines = [("SKU-101", 2, "A", "A-01-R01"), ("SKU-205", 1, "C", "C-02-R03"), ("SKU-310", 3, "D", "D-01-R02")]
    for i, (sku, qty, zone, loc) in enumerate(lines, start=1):
        con.execute("INSERT INTO order_items VALUES (?,?,?,?)", ("ORD-1024", sku, qty, 0))
        con.execute("UPDATE inventory SET reserved = reserved + ?, version = version + 1 WHERE sku=? AND location_id=?",
                    (qty, sku, loc))
        node = loc.rsplit("-R", 1)[0]
        con.execute(
            "INSERT INTO tasks (task_id, order_id, task_type, state, priority, owner_zone, location_id, graph_node,"
            " sku, quantity, required_caps, est_duration_s, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (f"TASK-{500 + i}", "ORD-1024", "PICKING", "AVAILABLE", "HIGH", zone, loc, node, sku, qty, "PICKING", 60, t, t))
        con.execute("INSERT INTO task_history VALUES (?,?,?,?,?,?)", (f"TASK-{500 + i}", None, "CREATED", "seed", None, t))
        con.execute("INSERT INTO task_history VALUES (?,?,?,?,?,?)", (f"TASK-{500 + i}", "CREATED", "AVAILABLE", "seed", None, t))


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    target = args[0] if args else "biohive.db"
    build(target, "--with-sample-order" in sys.argv)
    print(f"created {target}")
