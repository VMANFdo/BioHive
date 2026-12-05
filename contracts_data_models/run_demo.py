"""Run a scenario and print a readable timeline of every message that matters.

    python run_demo.py                          # happy path: ORD-1024 through three zones
    python run_demo.py --scenario worker-failure
    python run_demo.py --scenario lease-expiry
    python run_demo.py --scenario stock-conflict
    python run_demo.py --verbose                # also show telemetry (location, status, heartbeats)
"""
import argparse
import os
import tempfile
from collections import Counter

import seed
from biohive_contracts import Event, Priority
from toy_simulator import Simulation

QUIET = {Event.WORKER_LOCATION, Event.WORKER_STATUS, Event.ZONE_STATUS, Event.AGENT_HEARTBEAT}
SHOW = ("order_id", "task_id", "worker_id", "state", "sku", "quantity", "bidder_zone", "reservation_id", "reason", "aisle")
ORD = [("SKU-101", 2), ("SKU-205", 1), ("SKU-310", 3)]


def summary(env) -> str:
    p = env.payload
    return " ".join(f"{k}={p[k]}" for k in SHOW if k in p and p[k] not in (None, ""))


def timeline(sim: Simulation, verbose: bool) -> None:
    print(f"{'sim time':>8}  {'event':<20} {'sender':<14} details")
    for e in sim.bus.log:
        if verbose or e.env.event not in QUIET:
            print(f"{e.t:7.1f}s  {e.env.event.value:<20} {e.env.sender:<14} {summary(e.env)}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", default="happy", choices=["happy", "worker-failure", "lease-expiry", "stock-conflict"])
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    path = os.path.join(tempfile.mkdtemp(), "demo.db")
    seed.build(path)
    deaf = ("R1",) if args.scenario == "lease-expiry" else ()
    sim = Simulation(path, deaf_workers=deaf)

    if args.scenario == "stock-conflict":
        print("Stock for SKU-101 is 45 available. Two orders ask for 40 each.")
        sim.backend.submit_order("ORD-2001", [("SKU-101", 40)], Priority.NORMAL)
        sim.backend.submit_order("ORD-2002", [("SKU-101", 40)], Priority.NORMAL)
        sim.run(40)
    else:
        sim.backend.submit_order("ORD-1024", ORD, Priority.HIGH)
        if args.scenario == "worker-failure":
            sim.run_until(lambda: sim.holder_of("TASK-501") is not None and sim.clock.elapsed() >= 4)
            victim = sim.holder_of("TASK-501")
            print(f"--- t={sim.clock.elapsed():.0f}s: killing {victim} while it holds TASK-501")
            sim.command("MAKE_UNAVAILABLE", worker_id=victim)
        sim.run_until(lambda: sim.order_status("ORD-1024") == "READY_FOR_DISPATCH", timeout=300)

    timeline(sim, args.verbose)
    print("\nMessages by event:")
    for ev, n in sorted(Counter(e.env.event.value for e in sim.bus.log).items()):
        print(f"  {ev:<22}{n}")
    print("\nTasks:", sim.task_states())
    print("Contract errors on the bus:", sim.bus.errors or "none")


if __name__ == "__main__":
    main()
