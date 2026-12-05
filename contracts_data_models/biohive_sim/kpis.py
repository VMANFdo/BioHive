"""KPI computation (component 21, spec §16.5). All times in sim seconds."""
from __future__ import annotations

import statistics as st

from biohive_contracts import Event

TELEMETRY = {Event.WORKER_LOCATION, Event.MOVEMENT_INTENT, Event.DECISION_RECORD, Event.AGENT_HEARTBEAT,
             Event.RESOURCE_HEARTBEAT, Event.WORKER_STATUS, Event.ZONE_STATUS, Event.FORECAST_UPDATE}


def _pct(xs: list[float], q: float) -> float:
    if not xs:
        return float("nan")
    xs = sorted(xs)
    k = (len(xs) - 1) * q
    f, c = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[f] + (xs[c] - xs[f]) * (k - f)


def compute(sim) -> dict:
    db = sim.db
    orders = db.all("SELECT order_id, arrival_sim, due_sim, ready_sim, status FROM orders WHERE status <> 'REJECTED'")
    done = [o for o in orders if o["ready_sim"] is not None]
    times = [o["ready_sim"] - o["arrival_sim"] for o in done]
    on_time = [o for o in done if o["due_sim"] is None or o["ready_sim"] <= o["due_sim"]]

    alloc = db.all("SELECT h.task_id, MIN(CASE WHEN h.to_state = 'AVAILABLE' THEN h.sim_time END) AS a, "
                   "MIN(CASE WHEN h.to_state = 'ACCEPTED' THEN h.sim_time END) AS b FROM task_history h "
                   "JOIN tasks t ON t.task_id = h.task_id WHERE t.task_type = 'PICKING' GROUP BY h.task_id")
    alloc_lat = [r["b"] - r["a"] for r in alloc if r["a"] is not None and r["b"] is not None]

    completed = db.scalar("SELECT COUNT(*) FROM tasks WHERE state = 'COMPLETED'") or 0
    msgs = [e for e in sim.bus.log if not e.dropped and e.env.event not in TELEMETRY]

    levels = [r.level.value for r in sim.log.records]
    autonomy = sum(l in ("L0", "L1") for l in levels) / len(levels) if levels else float("nan")

    pred = db.all("SELECT payload, actual_finish_sim FROM decision_records WHERE actual_finish_sim IS NOT NULL "
                  "AND type IN ('ASSIGN','AWARD')")
    import json
    errs = []
    for r in pred:
        p = json.loads(r["payload"]).get("predicted_finish_sim")
        if p is not None:
            errs.append(abs(r["actual_finish_sim"] - p))

    horizon = max(1.0, sim.clock.now())
    util = [r.busy_s / horizon for r in sim.resources.values()]
    zone_means = [st.mean(z.load_samples) if z.load_samples else 0.0 for z in sim.zones.values()]
    cv = (st.pstdev(zone_means) / st.mean(zone_means)) if zone_means and st.mean(zone_means) > 0 else 0.0

    return {
        "orders": len(orders),
        "orders_ready": len(done),
        "order_time_mean_s": round(st.mean(times), 2) if times else float("nan"),
        "order_time_p50_s": round(_pct(times, 0.5), 2),
        "order_time_p95_s": round(_pct(times, 0.95), 2),
        "on_time_rate": round(len(on_time) / len(done), 4) if done else float("nan"),
        "allocation_latency_mean_s": round(st.mean(alloc_lat), 2) if alloc_lat else float("nan"),
        "tasks_completed": completed,
        "messages_per_task": round(len(msgs) / completed, 2) if completed else float("nan"),
        "autonomy_share": round(autonomy, 4),
        "eta_mae_s": round(st.mean(errs), 2) if errs else float("nan"),
        "utilization_mean": round(st.mean(util), 4) if util else 0.0,
        "zone_load_cv": round(cv, 4),
        "advertisements": sim.bus.count(Event.TASK_ADVERTISEMENT),
        "bids": sim.bus.count(Event.TASK_BID),
        "loans": sim.bus.count(Event.WORKER_LOANED),
        "lease_expiries": sim.bus.count(Event.LEASE_EXPIRED),
        "invariant_violations": len(sim.monitor.violations),
        "contract_errors": len(sim.bus.errors),
    }
