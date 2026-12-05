"""Centralized baseline controllers (component 22).

B1_GREEDY     one central controller assigns each waiting task to the NEAREST available eligible
              worker, in priority order.
B2_OPTIMIZER  every tick, one central controller solves the assignment of all waiting tasks to all
              available workers with the SAME cost function as BIO-HIVE (Hungarian method).
B3_NO_COOP    not here: it is BIO-HIVE zone agents with cooperation=False.

Fairness (spec §16.2): the baselines read the SAME telemetry stream (WORKER_STATUS on the bus,
same delay) and use the same routing, ledger and resource agents. Zone agents run execution-only
(allocate=False): they still accept CONFIRMs and complete tasks, because the owner writes.
"""
from __future__ import annotations

import math

import numpy as np
from scipy.optimize import linear_sum_assignment

from biohive_contracts import (
    AutonomyLevel, Config, Controller, DecisionType, Event, PRIORITY_WEIGHT, Priority, ZoneId, cost_seconds, topics,
)
from biohive_contracts.models import Award, OptionScore, WorkerStatusMsg
from biohive_core.ledger import Conflict, Ledger, Rejected

from .allocation import components, eligible
from .learning import EstimatorStore
from .runtime import Agent
from .services import task_created_from_row
from .world import World


class CentralController(Agent):
    def __init__(self, kind: Controller, ledger: Ledger, bus, clock, cfg: Config, world: World, est: EstimatorStore,
                 decision_sink=None):
        super().__init__("central-controller", bus, clock, cfg, decision_sink)
        self.kind, self.ledger, self.world, self.est = kind, ledger, world, est
        self.workers: dict[str, WorkerStatusMsg] = {}
        self.seen: dict[str, float] = {}
        self.awarded: dict[str, float] = {}
        self.listen(topics.ALL_RESOURCE_STATUS)
        self.on(Event.WORKER_STATUS, self._on_worker)
        self.on(Event.WORKER_OFFLINE, self._on_worker)

    def _on_worker(self, env, p: WorkerStatusMsg) -> None:
        self.workers[p.worker_id] = p
        self.seen[p.worker_id] = self.clock.now()
        if p.active_task_id or p.status.value != "AVAILABLE":
            self.awarded.pop(p.worker_id, None)

    def step(self, dt: float) -> None:
        if not self.ledger.available:
            return
        now = self.clock.now()
        self.awarded = {w: t for w, t in self.awarded.items() if now - t <= self.cfg["lease_reserved_s"] + 2}
        waiting = [t for t in self.ledger.open_tasks() if t["state"] == "AVAILABLE"]
        waiting.sort(key=lambda t: (-PRIORITY_WEIGHT[Priority(t["priority"])], t["deadline_sim"] or math.inf, t["task_id"]))
        if not waiting:
            return
        if self.kind == Controller.B1_GREEDY:
            self._greedy(waiting)
        else:
            self._optimal(waiting)

    def _cands(self, t: dict):
        return eligible(self.workers.values(), t, self.clock.now(), self.cfg, exclude=set(self.awarded), seen=self.seen,
                        stale_s=self.cfg["heartbeat_s"] * self.cfg["offline_after_missed"])[0]

    def _greedy(self, waiting: list[dict]) -> None:
        for t in waiting:
            cands = [(self.world.distance(w.location, t["graph_node"]), w.worker_id, w) for w in self._cands(t)]
            cands = [c for c in cands if not math.isinf(c[0])]
            for dist, wid, w in sorted(cands):
                if self._reserve(t, w, [OptionScore(option=c[1], cost_s=c[0] / 1.2) for c in sorted(cands)[:5]],
                                 "nearest available worker"):
                    break

    def _optimal(self, waiting: list[dict]) -> None:
        now = self.clock.now()
        workers = {w.worker_id: w for t in waiting for w in self._cands(t)}
        if not workers:
            return
        wl = sorted(workers)
        big = 1e9
        m = np.full((len(waiting), len(wl)), big)
        for i, t in enumerate(waiting):
            ok = {w.worker_id for w in self._cands(t)}
            for j, wid in enumerate(wl):
                if wid not in ok:
                    continue
                c = components(workers[wid], t, self.world, self.est, self.cfg)
                if c is not None:
                    m[i, j] = cost_seconds(c, self.cfg, now, t["deadline_sim"])[0] - 1000 * PRIORITY_WEIGHT[Priority(t["priority"])]
        rows, cols = linear_sum_assignment(m)
        for i, j in zip(rows, cols):
            if m[i, j] >= big / 2:
                continue
            self._reserve(waiting[i], workers[wl[j]], [OptionScore(option=wl[j], cost_s=float(m[i, j]))],
                          "global assignment (Hungarian) with the shared cost function")

    def _reserve(self, t: dict, w: WorkerStatusMsg, options, reason: str) -> bool:
        now = self.clock.now()
        try:
            fresh = self.ledger.task(t["task_id"])
            rsv = self.ledger.reserve_task(t["task_id"], w.worker_id, None, fresh["version"], now, actor=self.name)
        except (Rejected, Conflict):
            return False
        self.awarded[w.worker_id] = now
        fresh = self.ledger.task(t["task_id"])
        self.send(Event.AWARD, Award(task_id=t["task_id"], reservation_id=rsv, worker_id=w.worker_id,
                                     owner_zone=ZoneId(t["owner_zone"]), worker_zone=w.zone, lease_expires_sim=fresh["lease_expires_sim"],
                                     task=task_created_from_row(fresh)), correlation_id=t["order_id"] or t["task_id"])
        self.decision(DecisionType.ASSIGN, t["task_id"], w.worker_id, reason, options, level=AutonomyLevel.L3)
        return True
