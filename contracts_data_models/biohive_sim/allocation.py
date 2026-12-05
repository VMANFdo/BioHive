"""Allocation helpers shared by Zone Agents (07) and the central baselines (22).

eligible()     hard constraints FIRST (rule 5): availability, freshness, capability, battery, zone,
               hold. Returns candidates plus the removed ones with the constraint that removed them.
components()   raw CostComponents for one worker and one task (route-aware travel, congestion
               delay, learned handling time, load, battery penalty).
"""
from __future__ import annotations

import math
from typing import Iterable, Optional

from biohive_contracts import Config, ResourceType, WorkerStatus
from biohive_contracts.models import CostComponents, RemovedOption, WorkerStatusMsg

from .learning import EstimatorStore
from .world import World


def eligible(workers: Iterable[WorkerStatusMsg], task: dict, now: float, cfg: Config, *,
             zone: Optional[str] = None, exclude: Iterable[str] = (), stale_s: float = 15.0,
             seen: Optional[dict] = None) -> tuple[list[WorkerStatusMsg], list[RemovedOption]]:
    need = {c for c in (task["required_caps"] or "").split(",") if c}
    out, removed, ex = [], [], set(exclude)
    for w in workers:
        why = None
        if zone is not None and w.zone.value != zone:
            continue                                           # not mine: not even an option
        if w.worker_id in ex:
            why = "EXCLUDED"
        elif seen is not None and now - seen.get(w.worker_id, -math.inf) > stale_s:
            why = "STALE_STATUS"
        elif w.status != WorkerStatus.AVAILABLE or w.active_task_id:
            why = f"STATUS_{w.status.value}"
        elif not need <= {c.value for c in w.capabilities} and not (
                need == {"PICKING"} and "ROBOT_PICKING" in {c.value for c in w.capabilities}):
            why = "CAPABILITY"
        elif w.resource_type == ResourceType.AMR and (w.battery or 0) < cfg["battery_min_for_task"]:
            why = "BATTERY_INSUFFICIENT"
        if why:
            removed.append(RemovedOption(option=w.worker_id, constraint=why))
        else:
            out.append(w)
    return out, removed


def components(w: WorkerStatusMsg, task: dict, world: World, est: EstimatorStore, cfg: Config,
               congested: Iterable[str] = (), speed: Optional[float] = None) -> Optional[CostComponents]:
    sp = speed or (1.5 if w.resource_type == ResourceType.AMR else cfg["worker_speed_mps"])
    t_travel, t_cong = world.route_cost_s(w.location, task["graph_node"], sp, congested, cfg["congestion_edge_penalty"])
    if math.isinf(t_travel):
        return None
    t_handle = est.predict(f"handle:{w.worker_id}:{task['task_type']}", task["est_duration_s"])
    batt_pen = 0.0
    if w.resource_type == ResourceType.AMR and w.battery is not None:
        after = w.battery - (t_travel * sp) * cfg["battery_drain_per_m"]
        if after < cfg["battery_opportunity_charge"]:
            batt_pen = (cfg["battery_opportunity_charge"] - after) / cfg["battery_charge_per_s"]
    return CostComponents(t_travel=round(t_travel, 3), t_queue=round(w.queue_s, 3), t_cong=round(t_cong, 3),
                          t_handle=round(t_handle, 3), load=min(1.0, w.load), cap_match=1.0,
                          battery_penalty=round(batt_pen, 3))
