"""ZoneAgentStub: a minimal Zone Agent (component 05) so the simulated workers have someone to talk to.

It already implements the core of the real agent:
  * keeps a local view of its own workers from WORKER_STATUS messages (ignores stale ones)
  * scores eligible workers  S = wd*D + ww*W + wc*C + wp*P  (weights come from the config table)
  * RESERVES the winner: compare-and-set in the database, then a lease, then TASK_RESERVED
  * confirms on TASK_ACCEPTED, tracks TASK_STATUS and TASK_COMPLETED
  * reassigns when a worker goes OFFLINE or a lease expires (max 3 times, then FAILED)

Left for YOU to build (exercises): advertising to neighbour zones and bidding (07), congestion
signals (06) feeding the C term, route-aware distance (08), autonomous mode.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta

from biohive_contracts import (
    AgentState, Event, Priority, TaskState, WorkerStatus, ZoneId, topics,
)
from biohive_contracts.enums import PRIORITY_WEIGHT
from biohive_contracts.models import (
    AgentHeartbeat, TaskAccepted, TaskCompleted, TaskFailed, TaskReserved, TaskStatus,
    WorkerStatusMsg, ZoneStatus,
)

from .agent_base import BaseAgent
from .taskdb import connect, get_task, transition
from .world import World

REPORT_EVERY_S = 5.0
ASSUMED_SPEED_MPS = 1.2


class ZoneAgentStub(BaseAgent):
    def __init__(self, zone: str, db_path: str, bus, clock, world: World):
        super().__init__(f"zone-agent-{zone}", bus, clock)
        self.zone = ZoneId(zone)
        self.con = connect(db_path)
        self.world = world
        self.cfg = {r["key"]: float(r["value"]) for r in self.con.execute("SELECT key, value FROM config WHERE scope='global'")}
        self.workers: dict[str, tuple[WorkerStatusMsg, datetime]] = {}
        self.pending: list[str] = []
        self.exclude: dict[str, set[str]] = defaultdict(set)    # task -> workers that failed it
        self.busy: dict[str, str] = {}                           # worker -> task I reserved for it
        self._n = 0
        self._since_report = REPORT_EVERY_S                      # report on the first tick

        self.listen(topics.TASKS_ASSIGNMENTS)
        self.listen(topics.TASKS_COMPLETION)
        self.listen(topics.ALL_WORKER_STATUS)
        self.on(Event.TASK_CREATED, self._on_task_created)
        self.on(Event.TASK_ACCEPTED, self._on_accepted)
        self.on(Event.TASK_STATUS, self._on_status)
        self.on(Event.TASK_COMPLETED, self._on_completed)
        self.on(Event.WORKER_STATUS, self._on_worker_status)
        self.on(Event.WORKER_OFFLINE, self._on_worker_offline)

    # ------------------------------------------------------------ handlers
    def _mine(self, task_id: str):
        t = get_task(self.con, task_id)
        return t if t is not None and t["owner_zone"] == self.zone.value else None

    def _on_worker_status(self, env, p: WorkerStatusMsg) -> None:
        self.workers[p.worker_id] = (p, env.timestamp)

    def _on_task_created(self, env, p) -> None:
        if self._mine(p.task_id):
            self.pending.append(p.task_id)
            self._allocate()

    def _on_accepted(self, env, p: TaskAccepted) -> None:
        if self._mine(p.task_id) and transition(self.con, p.task_id, TaskState.ACCEPTED, self.name,
                                                self.clock.now(), expect=TaskState.RESERVED):
            self.con.execute("UPDATE task_assignments SET accepted_at=? WHERE reservation_id=?",
                             (p.accepted_at.isoformat(), p.reservation_id))
        else:
            self.stats["late_or_foreign_accept"] += 1

    def _on_status(self, env, p: TaskStatus) -> None:
        if p.state == TaskState.IN_PROGRESS and self._mine(p.task_id):
            transition(self.con, p.task_id, TaskState.IN_PROGRESS, self.name, self.clock.now(), expect=TaskState.ACCEPTED)

    def _on_completed(self, env, p: TaskCompleted) -> None:
        if self._mine(p.task_id) and transition(self.con, p.task_id, TaskState.COMPLETED, self.name,
                                                self.clock.now(), expect=TaskState.IN_PROGRESS):
            self._release(p.task_id, "COMPLETED")
            self.busy.pop(p.worker_id, None)
        else:
            self.stats["ignored_completion"] += 1

    def _on_worker_offline(self, env, p: WorkerStatusMsg) -> None:
        self.workers.pop(p.worker_id, None)
        for r in self.con.execute("SELECT task_id FROM task_assignments WHERE worker_id=? AND released_at IS NULL", (p.worker_id,)).fetchall():
            if self._mine(r["task_id"]):
                self._reassign(r["task_id"], p.worker_id, "WORKER_OFFLINE")

    # ------------------------------------------------------------ allocation
    def _eligible(self, task, task_id: str):
        now, need = self.clock.now(), set(task["required_caps"].split(","))
        stale_after = self.cfg["heartbeat_interval_s"] * self.cfg["heartbeat_missed_limit"]
        out = []
        for wid, (w, seen) in self.workers.items():
            if (now - seen).total_seconds() > stale_after:
                continue
            if w.zone != self.zone or w.status != WorkerStatus.AVAILABLE:
                continue
            if wid in self.busy or wid in self.exclude[task_id]:
                continue
            if not need <= {c.value for c in w.capabilities}:
                continue
            d = self.world.distance(w.location, task["graph_node"])
            if d != float("inf"):
                out.append((w, d))
        return out

    def _score(self, cands):
        c = self.cfg
        dmax = max(d for _, d in cands) or 1.0
        scored = []
        for w, d in cands:
            D, W, C, P = d / dmax, w.current_workload, 0.0, 0.0     # C and P are yours to build
            s = c["w_distance"] * D + c["w_workload"] * W + c["w_congestion"] * C + c["w_suitability"] * P
            scored.append((s, W, w.worker_id, w, d, (D, W, C, P)))
        return min(scored, key=lambda x: x[:3])                     # lowest score, then workload, then id

    def _allocate(self) -> None:
        rows = [get_task(self.con, tid) for tid in self.pending]
        rows = [r for r in rows if r is not None]
        self.pending = [r["task_id"] for r in rows if r["state"] == TaskState.AVAILABLE.value]
        for task in sorted((r for r in rows if r["state"] == TaskState.AVAILABLE.value),
                           key=lambda r: (-PRIORITY_WEIGHT[Priority(r["priority"])], r["task_id"])):
            cands = self._eligible(task, task["task_id"])
            if not cands:
                continue
            s, _, wid, w, dist, (D, W, C, P) = self._score(cands)
            now = self.clock.now()
            if not transition(self.con, task["task_id"], TaskState.RESERVED, self.name, now, expect=TaskState.AVAILABLE):
                continue                                            # lost the race: someone else owns it
            self._n += 1
            rsv = f"RSV-{self.zone}-{self._n:04d}"
            lease = now + timedelta(seconds=self.cfg["reservation_lease_s"])
            self.con.execute("INSERT INTO task_assignments VALUES (?,?,?,?,?,NULL,NULL,NULL)",
                             (rsv, task["task_id"], wid, self.zone.value, lease.isoformat()))
            self.con.execute("INSERT INTO task_bids VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                             (f"BID-{rsv}", task["task_id"], self.zone.value, wid, s, D, W, C, P,
                              int(dist / ASSUMED_SPEED_MPS), 1, now.isoformat()))
            self.busy[wid] = task["task_id"]
            self.pending.remove(task["task_id"])
            self.send(Event.TASK_RESERVED, TaskReserved(
                task_id=task["task_id"], reservation_id=rsv, worker_id=wid, worker_zone=w.zone,
                owner_zone=self.zone, lease_expires_at=lease), correlation_id=task["task_id"])

    # ------------------------------------------------------------ recovery
    def _release(self, task_id: str, reason: str) -> None:
        self.con.execute("UPDATE task_assignments SET released_at=?, release_reason=? WHERE task_id=? AND released_at IS NULL",
                         (self.clock.now().isoformat(), reason, task_id))

    def _reassign(self, task_id: str, worker_id: str, reason: str) -> None:
        self._release(task_id, reason)
        self.busy.pop(worker_id, None)
        t = get_task(self.con, task_id)
        if t is None or t["state"] not in ("RESERVED", "ACCEPTED", "IN_PROGRESS"):
            return
        now = self.clock.now()
        if t["reassign_count"] + 1 > int(self.cfg["max_reassignments"]):
            if transition(self.con, task_id, TaskState.FAILED, self.name, now, reason="REASSIGN_LIMIT_REACHED"):
                self.send(Event.TASK_FAILED, TaskFailed(task_id=task_id, reason="REASSIGN_LIMIT_REACHED",
                                                        worker_id=worker_id, reassign_count=t["reassign_count"]),
                          correlation_id=t["order_id"] or task_id)
            return
        if transition(self.con, task_id, TaskState.AVAILABLE, self.name, now, reason=reason):
            self.exclude[task_id].add(worker_id)
            self.pending.append(task_id)

    def _expire_leases(self) -> None:
        now = self.clock.now()
        for r in self.con.execute("SELECT task_id, worker_id, lease_expires FROM task_assignments "
                                  "WHERE released_at IS NULL AND accepted_at IS NULL AND owner_zone=?", (self.zone.value,)).fetchall():
            if datetime.fromisoformat(r["lease_expires"]) <= now:
                self._reassign(r["task_id"], r["worker_id"], "LEASE_EXPIRED")

    # ------------------------------------------------------------ time
    def tick(self, dt: float) -> None:
        self._expire_leases()
        self._allocate()
        self._since_report += dt
        if self._since_report >= REPORT_EVERY_S:
            self._since_report = 0.0
            self._report()

    def _report(self) -> None:
        local = [w for w, _ in self.workers.values() if w.zone == self.zone]
        free = sum(1 for w in local if w.status == WorkerStatus.AVAILABLE and w.worker_id not in self.busy)
        active = self.con.execute("SELECT COUNT(*) FROM tasks WHERE owner_zone=? AND state IN ('RESERVED','ACCEPTED','IN_PROGRESS')",
                                  (self.zone.value,)).fetchone()[0]
        self.send(Event.ZONE_STATUS, ZoneStatus(
            zone=self.zone, state=AgentState.ONLINE, workload=(len(local) - free) / len(local) if local else 0.0,
            pending_tasks=len(self.pending), active_tasks=active, workers_total=len(local), workers_available=free,
            last_updated=self.clock.now()))
        self.send(Event.AGENT_HEARTBEAT, AgentHeartbeat(
            agent_id=self.name, zone=self.zone, state=AgentState.ONLINE, queue_depth=len(self.pending),
            timestamp=self.clock.now()))
