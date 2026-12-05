"""ZoneAgentStub: a minimal Zone Agent (component 05) so the simulated workers have someone to talk to.

It already implements the core of the real agent:
  * keeps a local view of its own workers from WORKER_STATUS messages (ignores stale ones)
  * scores eligible workers  S = wd*D + ww*W + wc*C + wp*P  (weights come from the config table)
  * RESERVES the winner: compare-and-set in the database, then a lease, then TASK_RESERVED
  * confirms on TASK_ACCEPTED, tracks TASK_STATUS and TASK_COMPLETED
  * renews the lease of an accepted task from the worker's status heartbeat
  * reassigns when a worker goes OFFLINE or a lease expires (max 3 times, then FAILED)
  * records a completion only from the worker holding the live assignment, and acknowledges it
  * allocates nothing, and expires no lease, where a safety stop is in force

The database drives recovery: waiting tasks, assignments and excluded workers are read from it,
so a restarted agent carries on. Messages only make it react sooner.

Left for YOU to build (exercises): advertising to neighbour zones and bidding (07), congestion
signals (06) feeding the C term, route-aware distance (08), autonomous mode.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from biohive_contracts import (
    AgentState, Event, Priority, TaskState, WorkerStatus, ZoneId, topics,
)
from biohive_contracts.enums import PRIORITY_WEIGHT
from biohive_contracts.models import (
    AgentHeartbeat, TaskAccepted, TaskCompleted, TaskCreated, TaskFailed, TaskReserved,
    TaskStatus, WorkerStatusMsg, ZoneStatus,
)

from .agent_base import BaseAgent
from .safety import SafetyState
from .taskdb import atomic, connect, get_task, transition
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
        self.safety = SafetyState()
        self._n = max((int(r["reservation_id"].rsplit("-", 1)[1]) for r in self.con.execute(
            "SELECT reservation_id FROM task_assignments WHERE reservation_id LIKE ?", (f"RSV-{zone}-%",))), default=0)
        # Leases may have run out while this agent was down: give holders time to report again.
        self._extend_leases("owner_zone=?", (self.zone.value,))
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
        self.listen(topics.ALL_SAFETY)
        self.on(Event.SAFETY_STOP, self._on_safety)
        self.on(Event.SAFETY_CLEAR, self._on_safety)

    # ------------------------------------------------------------ handlers
    def _mine(self, task_id: str):
        t = get_task(self.con, task_id)
        return t if t is not None and t["owner_zone"] == self.zone.value else None

    def _live(self, task_id: str, worker_id: str):
        """The live assignment of this task to this worker, if the task is mine."""
        if not self._mine(task_id):
            return None
        return self.con.execute("SELECT * FROM task_assignments WHERE task_id=? AND worker_id=? AND released_at IS NULL",
                                (task_id, worker_id)).fetchone()

    def _extend_leases(self, where: str, args: tuple) -> None:
        """Push live leases matching `where` forward. Never shortens one."""
        now = self.clock.now()
        for r in self.con.execute(f"SELECT reservation_id, accepted_at, lease_expires FROM task_assignments "
                                  f"WHERE released_at IS NULL AND {where}", args).fetchall():
            key = "active_lease_s" if r["accepted_at"] else "reservation_lease_s"
            until = now + timedelta(seconds=self.cfg[key])
            if until > datetime.fromisoformat(r["lease_expires"]):
                self.con.execute("UPDATE task_assignments SET lease_expires=? WHERE reservation_id=?",
                                 (until.isoformat(), r["reservation_id"]))

    def _on_worker_status(self, env, p: WorkerStatusMsg) -> None:
        self.workers[p.worker_id] = (p, env.timestamp)
        if p.active_task_id and self._mine(p.active_task_id):
            self._heartbeat(env, p)

    def _heartbeat(self, env, p: WorkerStatusMsg) -> None:
        """A status naming a task renews its lease, and stands in for a lost accept or progress
        message. A worker naming a task it does not hold is told to drop it."""
        with atomic(self.con):
            live = self._live(p.active_task_id, p.worker_id)
            if live is not None:
                if not live["accepted_at"]:
                    self._accept(p.active_task_id, live["reservation_id"], env.timestamp)
                if p.status == WorkerStatus.IN_PROGRESS:
                    transition(self.con, p.active_task_id, TaskState.IN_PROGRESS, self.name,
                               self.clock.now(), expect=TaskState.ACCEPTED)
                self._extend_leases("reservation_id=?", (live["reservation_id"],))
        if live is None:
            self.send(Event.TASK_STATUS, TaskStatus(
                task_id=p.active_task_id, state=TaskState(get_task(self.con, p.active_task_id)["state"]),
                worker_id=p.worker_id, reason="REVOKED"), correlation_id=p.active_task_id)

    def _accept(self, task_id: str, reservation_id: str, at: datetime) -> bool:
        if not transition(self.con, task_id, TaskState.ACCEPTED, self.name, self.clock.now(),
                          expect=TaskState.RESERVED):
            return False
        self.con.execute("UPDATE task_assignments SET accepted_at=? WHERE reservation_id=?",
                         (at.isoformat(), reservation_id))
        self._extend_leases("reservation_id=?", (reservation_id,))
        return True

    def _on_task_created(self, env, p) -> None:
        if self._mine(p.task_id):
            self._allocate()

    def _on_accepted(self, env, p: TaskAccepted) -> None:
        with atomic(self.con):
            live = self._live(p.task_id, p.worker_id)
            ok = (live is not None and live["reservation_id"] == p.reservation_id
                  and self._accept(p.task_id, p.reservation_id, p.accepted_at))
        if not ok:
            self.stats["late_or_foreign_accept"] += 1

    def _on_status(self, env, p: TaskStatus) -> None:
        if p.state == TaskState.IN_PROGRESS and p.worker_id and self._live(p.task_id, p.worker_id):
            transition(self.con, p.task_id, TaskState.IN_PROGRESS, self.name, self.clock.now(), expect=TaskState.ACCEPTED)

    def _on_completed(self, env, p: TaskCompleted) -> None:
        if not self._mine(p.task_id):
            return
        with atomic(self.con):
            recorded = self._record_completion(p)
        if not recorded:
            self.stats["rejected_completion"] += 1
        # Answer the worker: it repeats TASK_COMPLETED until it hears one of these.
        self.send(Event.TASK_STATUS, TaskStatus(
            task_id=p.task_id, state=TaskState(get_task(self.con, p.task_id)["state"]), worker_id=p.worker_id,
            reason="COMPLETION_RECORDED" if recorded else "COMPLETION_REJECTED"), correlation_id=p.task_id)

    def _record_completion(self, p: TaskCompleted) -> bool:
        task = get_task(self.con, p.task_id)
        if task["state"] == TaskState.COMPLETED.value:           # a repeat from the same worker
            return self.con.execute("SELECT 1 FROM task_assignments WHERE task_id=? AND worker_id=? "
                                    "AND release_reason='COMPLETED'", (p.task_id, p.worker_id)).fetchone() is not None
        live = self._live(p.task_id, p.worker_id)
        picked = [(line.sku, line.quantity) for line in p.picked]
        if live is None or picked != ([(task["sku"], task["quantity"])] if task["sku"] else []):
            return False                                         # not the holder, or a short / wrong pick
        now = self.clock.now()
        # TASK_ACCEPTED or TASK_STATUS may have been lost: walk the remaining steps.
        steps = [TaskState.RESERVED, TaskState.ACCEPTED, TaskState.IN_PROGRESS, TaskState.COMPLETED]
        state = TaskState(task["state"])
        for nxt in steps[steps.index(state) + 1:]:
            transition(self.con, p.task_id, nxt, self.name, now)
        self._release(p.task_id, "COMPLETED")
        return True

    def _on_worker_offline(self, env, p: WorkerStatusMsg) -> None:
        self.workers.pop(p.worker_id, None)
        for r in self.con.execute("SELECT task_id FROM task_assignments WHERE worker_id=? AND released_at IS NULL", (p.worker_id,)).fetchall():
            if self._mine(r["task_id"]):
                self._reassign(r["task_id"], p.worker_id, "WORKER_OFFLINE")

    def _on_safety(self, env, p) -> None:
        self.safety.apply(env.event, p)

    # ------------------------------------------------------------ allocation
    def _eligible(self, task):
        now, need = self.clock.now(), set(task["required_caps"].split(","))
        stale_after = self.cfg["heartbeat_interval_s"] * self.cfg["heartbeat_missed_limit"]
        busy = {r[0] for r in self.con.execute("SELECT worker_id FROM task_assignments WHERE released_at IS NULL")}
        failed = {r[0] for r in self.con.execute(
            "SELECT worker_id FROM task_assignments WHERE task_id=? AND release_reason IN ('LEASE_EXPIRED','WORKER_OFFLINE')",
            (task["task_id"],))}
        capable = {wid for wid, (w, _) in self.workers.items()
                   if w.zone == self.zone and need <= {c.value for c in w.capabilities}}
        if capable <= failed:       # everyone has failed it once: retry, so the limit can be reached
            failed = set()
        out = []
        for wid, (w, seen) in self.workers.items():
            if (now - seen).total_seconds() > stale_after:
                continue
            if w.zone != self.zone or w.status != WorkerStatus.AVAILABLE:
                continue
            if wid in busy or wid in failed:
                continue
            if not need <= {c.value for c in w.capabilities}:
                continue
            if self.safety.blocks(wid, w.zone.value, w.location, task["graph_node"]):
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

    def _waiting(self) -> list:
        """My tasks waiting for a worker, read from the database, most urgent first."""
        rows = self.con.execute("SELECT * FROM tasks t WHERE owner_zone=? AND state=? AND NOT EXISTS ("
                                "SELECT 1 FROM orders o WHERE o.order_id=t.order_id AND (o.status IN ('FAILED','CANCELLED') "
                                "OR EXISTS (SELECT 1 FROM tasks s WHERE s.order_id=o.order_id AND s.state='FAILED')))",
                                (self.zone.value, TaskState.AVAILABLE.value)).fetchall()
        return sorted(rows, key=lambda r: (-PRIORITY_WEIGHT[Priority(r["priority"])], r["task_id"]))

    def _allocate(self) -> None:
        for task in self._waiting():
            with atomic(self.con):                                  # state, lease and bid together
                reserved = self._reserve(task["task_id"])
            if reserved:
                self._announce(*reserved)

    def _reserve(self, task_id: str):
        task = get_task(self.con, task_id)
        if task_id not in {r["task_id"] for r in self._waiting()}:
            return None                                             # someone else got there first
        cands = self._eligible(task)
        if not cands:
            return None
        s, _, wid, w, dist, (D, W, C, P) = self._score(cands)
        now = self.clock.now()
        if not transition(self.con, task_id, TaskState.RESERVED, self.name, now, expect=TaskState.AVAILABLE):
            return None
        self._n += 1
        rsv = f"RSV-{self.zone}-{self._n:04d}"
        lease = now + timedelta(seconds=self.cfg["reservation_lease_s"])
        self.con.execute("INSERT INTO task_assignments VALUES (?,?,?,?,?,NULL,NULL,NULL)",
                         (rsv, task_id, wid, self.zone.value, lease.isoformat()))
        self.con.execute("INSERT INTO task_bids VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                         (f"BID-{rsv}", task_id, self.zone.value, wid, s, D, W, C, P,
                          int(dist / ASSUMED_SPEED_MPS), 1, now.isoformat()))
        return task, TaskReserved(task_id=task_id, reservation_id=rsv, worker_id=wid, worker_zone=w.zone,
                                  owner_zone=self.zone, lease_expires_at=lease)

    def _announce(self, task, reserved: TaskReserved) -> None:
        # TASK_RESERVED carries no task details and the worker may have missed TASK_CREATED
        # (or the task never had one), so repeat it first.
        self.send(Event.TASK_CREATED, TaskCreated(
            task_id=task["task_id"], order_id=task["order_id"], task_type=task["task_type"],
            owner_zone=self.zone, location_id=task["location_id"], graph_node=task["graph_node"],
            sku=task["sku"], quantity=task["quantity"], priority=task["priority"],
            required_capabilities=task["required_caps"].split(","),
            estimated_duration_s=task["est_duration_s"]), correlation_id=task["order_id"] or task["task_id"])
        self.send(Event.TASK_RESERVED, reserved, correlation_id=task["task_id"])

    # ------------------------------------------------------------ recovery
    def _release(self, task_id: str, reason: str) -> None:
        self.con.execute("UPDATE task_assignments SET released_at=?, release_reason=? WHERE task_id=? AND released_at IS NULL",
                         (self.clock.now().isoformat(), reason, task_id))

    def _reassign(self, task_id: str, worker_id: str, reason: str) -> None:
        failed = None
        with atomic(self.con):
            if self._live(task_id, worker_id) is None:
                return
            self._release(task_id, reason)
            t = get_task(self.con, task_id)
            if t["state"] not in ("RESERVED", "ACCEPTED", "IN_PROGRESS"):
                return
            now = self.clock.now()
            if t["reassign_count"] + 1 > int(self.cfg["max_reassignments"]):
                if transition(self.con, task_id, TaskState.FAILED, self.name, now, reason="REASSIGN_LIMIT_REACHED"):
                    failed = t
            else:
                transition(self.con, task_id, TaskState.AVAILABLE, self.name, now, reason=reason)
        if failed is not None:
            self.send(Event.TASK_FAILED, TaskFailed(task_id=task_id, reason="REASSIGN_LIMIT_REACHED",
                                                    worker_id=worker_id, reassign_count=failed["reassign_count"]),
                      correlation_id=failed["order_id"] or task_id)

    def _hold_stopped_leases(self) -> None:
        """A worker halted by a safety stop is not late: keep its lease from running out."""
        for r in self.con.execute("SELECT a.reservation_id, a.worker_id, t.graph_node FROM task_assignments a "
                                  "JOIN tasks t USING(task_id) WHERE a.released_at IS NULL AND a.owner_zone=?",
                                  (self.zone.value,)).fetchall():
            seen = self.workers.get(r["worker_id"])
            node = seen[0].location if seen else None
            if self.safety.blocks(r["worker_id"], self.zone.value, node, r["graph_node"]):
                self._extend_leases("reservation_id=?", (r["reservation_id"],))

    def _expire_leases(self) -> None:
        now = self.clock.now()
        for r in self.con.execute("SELECT task_id, worker_id, lease_expires FROM task_assignments "
                                  "WHERE released_at IS NULL AND owner_zone=?", (self.zone.value,)).fetchall():
            if datetime.fromisoformat(r["lease_expires"]) <= now:
                self._reassign(r["task_id"], r["worker_id"], "LEASE_EXPIRED")

    # ------------------------------------------------------------ time
    def tick(self, dt: float) -> None:
        self._hold_stopped_leases()
        self._expire_leases()
        self._allocate()
        self._since_report += dt
        if self._since_report >= REPORT_EVERY_S:
            self._since_report = 0.0
            self._report()

    def _report(self) -> None:
        local = [w for w, _ in self.workers.values() if w.zone == self.zone]
        busy = {r[0] for r in self.con.execute("SELECT worker_id FROM task_assignments WHERE released_at IS NULL")}
        free = sum(1 for w in local if w.status == WorkerStatus.AVAILABLE and w.worker_id not in busy)
        active = self.con.execute("SELECT COUNT(*) FROM tasks WHERE owner_zone=? AND state IN ('RESERVED','ACCEPTED','IN_PROGRESS')",
                                  (self.zone.value,)).fetchone()[0]
        pending = len(self._waiting())
        self.send(Event.ZONE_STATUS, ZoneStatus(
            zone=self.zone, state=AgentState.ONLINE, workload=(len(local) - free) / len(local) if local else 0.0,
            pending_tasks=pending, active_tasks=active, workers_total=len(local), workers_available=free,
            last_updated=self.clock.now()))
        self.send(Event.AGENT_HEARTBEAT, AgentHeartbeat(
            agent_id=self.name, zone=self.zone, state=AgentState.ONLINE, queue_depth=pending,
            timestamp=self.clock.now()))
