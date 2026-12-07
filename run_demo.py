"""Run a scenario and print a readable timeline of the messages and decisions that matter.

    python run_demo.py                                   # scenario 1: ORD-1024 through zones A, C, D
    python run_demo.py --scenario workload-spike         # zone C offloads to neighbours (contract net)
    python run_demo.py --scenario workload-spike --controller B2_OPTIMIZER
    python run_demo.py --list                            # all scenarios
    python run_demo.py --decisions                       # also print every decision record
    python run_demo.py --verbose                         # include telemetry
"""
from __future__ import annotations

import argparse
from collections import Counter

from biohive_contracts import Controller, Event
from biohive_sim.scenarios import SCENARIOS

QUIET = {Event.WORKER_LOCATION, Event.WORKER_STATUS, Event.ZONE_STATUS, Event.AGENT_HEARTBEAT, Event.RESOURCE_HEARTBEAT,
         Event.FORECAST_UPDATE, Event.SYSTEM_STATUS, Event.LEASE_RENEWED, Event.DECISION_RECORD, Event.TASK_STATUS,
         Event.INVENTORY_RESERVED, Event.INVENTORY_BOUND}
SHOW = ("order_id", "task_id", "worker_id", "state", "phase", "sku", "quantity", "bidder_zone", "origin_zone", "owner_zone",
        "reservation_id", "reason", "aisle", "signal", "field", "mode", "from_zone", "to_zone", "found", "new_task_id")


def summary(env) -> str:
    p = env.payload
    parts = [f"{k}={p[k]}" for k in SHOW if k in p and p[k] not in (None, "", [])]
    if env.event == Event.TASK_BID:
        parts.append(f"cost={p['bidder_cost_s']:.1f}s")
    return " ".join(parts)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", default="happy", choices=sorted(SCENARIOS))
    ap.add_argument("--controller", default="BIOHIVE", choices=[c.value for c in Controller])
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--decisions", action="store_true")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    if a.list:
        for k, fn in SCENARIOS.items():
            print(f"{k:22s} {(fn.__doc__ or '').strip().splitlines()[0]}")
        return

    sim = SCENARIOS[a.scenario](seed=a.seed, controller=a.controller)
    print(f"{'sim t':>6}  {'event':<24} {'sender':<20} details")
    for e in sim.bus.log:
        if e.dropped or (not a.verbose and e.env.event in QUIET):
            continue
        print(f"{e.t:6.0f}  {e.env.event.value:<24} {e.env.sender:<20} {summary(e.env)}")
    if a.decisions:
        print("\nDecisions (why each choice was made):")
        for r in sim.log.records:
            opts = ", ".join(f"{o.option}:{o.cost_s:.1f}s" for o in r.options[:4])
            rem = ", ".join(f"{x.option}:{x.constraint}" for x in r.removed[:4])
            print(f"{r.sim_time:6.0f}  {r.level.value} {r.type.value:<11} {r.agent:<18} {r.subject:<10} -> {r.chosen}  "
                  f"[{opts}]{' removed ' + rem if rem else ''}  {r.reason}")
    print("\nMessages by event:")
    for ev, n in sorted(Counter(e.env.event.value for e in sim.bus.log if not e.dropped).items()):
        print(f"  {ev:<26}{n}")
    print("\nOrders:", {r["order_id"]: r["status"] for r in sim.db.all("SELECT order_id, status FROM orders ORDER BY order_id")})
    print("Tasks: ", sim.task_states())
    print("KPIs:  ", sim.kpis())
    print("Invariant violations:", sim.monitor.violations or "none")
    print("Contract errors on the bus:", sim.bus.errors or "none")


if __name__ == "__main__":
    main()
