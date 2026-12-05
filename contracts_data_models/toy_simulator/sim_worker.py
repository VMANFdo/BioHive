"""SimWorker: one simulated human worker or robot. This is the agent to study first.

What it does (each line is a contract message it sends or receives):

  announce / every 5 s ........ sends WORKER_STATUS            (heartbeat + latest state)
  receives TASK_CREATED ....... remembers the task (location, sku, quantity)
  receives TASK_RESERVED ...... if it is for me and I am free: sends TASK_ACCEPTED, starts walking
  while walking ............... sends WORKER_LOCATION every tick (QoS 0 telemetry)
  on arrival .................. sends TASK_STATUS(IN_PROGRESS), starts picking
  when picking is done ........ sends TASK_COMPLETED, repeats it until the zone agent answers,
                                then becomes AVAILABLE again
  receives TASK_CANCELLED ..... drops the task
  receives SAFETY_STOP ........ halts and reports PAUSED until SAFETY_CLEAR
  receives SIM_COMMAND ........ MAKE_UNAVAILABLE -> sends WORKER_OFFLINE and drops its task
                                RESTORE          -> comes back AVAILABLE

Flags for testing: deaf=True means it never answers a reservation (tests lease expiry).
It does NOT decide anything about task allocation: Zone Agents decide, workers obey.
"""
from __future__ import annotations

from biohive_contracts import (
    Capability, Event, ResourceType, TaskState, WorkerStatus, ZoneId, topics,
)
from biohive_contracts.models import (
    PickedLine, SimCommand, TaskAccepted, TaskCancelled, TaskCompleted, TaskCreated, TaskReserved, TaskStatus,
    WorkerLocation, WorkerStatusMsg,
)

from .agent_base import BaseAgent
from .safety import SafetyState
from .world import World

HEARTBEAT_S = 5.0
PHASE_IDLE, PHASE_TRAVEL, PHASE_PICK, PHASE_REPORT = "IDLE", "TRAVEL", "PICK", "REPORT"


class SimWorker(BaseAgent):
    def __init__(self, row: dict, bus, clock, world: World, deaf: bool = False, pick_scale: float = 0.1):
        super().__init__(f"sim-{row['worker_id']}", bus, clock)
        self.id = row["worker_id"]
        self.rtype = ResourceType(row["resource_type"])
        self.zone = ZoneId(row["home_zone"])
        self.caps = [Capability(c) for c in row["capabilities"].split(",")]
        self.speed = float(row["speed_mps"])
        self.node = row["location_node"]
        self.battery = row["battery"]
        self.world = world
        self.deaf = deaf
        self.pick_scale = pick_scale          # real picking time = estimated_duration_s * pick_scale

        self.status = WorkerStatus.AVAILABLE
        self.workload = 0.0
        self.task_id: str | None = None
        self.phase = PHASE_IDLE
        self.path: list[str] = []
        self.edge_progress = 0.0
        self.pick_left = 0.0
        self.task_started = 0.0
        self.known: dict[str, TaskCreated] = {}
        self._since_status = 0.0
        self.safety = SafetyState()
        self.unconfirmed: TaskCompleted | None = None      # completion waiting for the zone's answer

        self.listen(topics.TASKS_ASSIGNMENTS)
        self.listen(topics.SIM)
        self.on(Event.TASK_CREATED, self._on_task_created)
        self.on(Event.TASK_RESERVED, self._on_reserved)
        self.on(Event.SIM_COMMAND, self._on_sim_command)
        self.listen(topics.TASKS_COMPLETION)
        self.listen(topics.ALL_SAFETY)
        self.on(Event.TASK_STATUS, self._on_task_status)
        self.on(Event.TASK_CANCELLED, self._on_cancelled)
        self.on(Event.SAFETY_STOP, self._on_safety)
        self.on(Event.SAFETY_CLEAR, self._on_safety)

    def halted(self) -> bool:
        """True while a safety stop covers me, where I am, or where I am about to step."""
        return self.safety.blocks(self.id, self.zone.value, self.node, self.path[0] if self.path else None)

    # ------------------------------------------------------------ messages out
    def _status_msg(self, status: WorkerStatus | None = None, task_id: str | None = None) -> WorkerStatusMsg:
        return WorkerStatusMsg(
            worker_id=self.id, resource_type=self.rtype, zone=self.zone, location=self.node,
            status=status or (WorkerStatus.PAUSED if self.halted() else self.status), current_workload=self.workload, capabilities=self.caps,
            active_task_id=task_id if task_id is not None else self.task_id,
            battery=self.battery, last_updated=self.clock.now())

    def publish_status(self) -> None:
        self.send(Event.WORKER_STATUS, self._status_msg(), correlation_id=self.id)
        self._since_status = 0.0

    announce = publish_status

    # ------------------------------------------------------------ handlers
    def _on_task_created(self, env, p: TaskCreated) -> None:
        self.known[p.task_id] = p

    def _on_reserved(self, env, p: TaskReserved) -> None:
        if p.worker_id != self.id or self.deaf:
            return
        if self.status != WorkerStatus.AVAILABLE or self.halted():
            self.stats["refused_busy"] += 1
            return
        task = self.known.get(p.task_id)
        if task is None:
            # Contract note: TASK_RESERVED does not carry the location. A worker that missed
            # TASK_CREATED must ask the database / REST API. Here we just count it.
            self.stats["unknown_task"] += 1
            return
        self.task_id, self.status, self.workload = p.task_id, WorkerStatus.ASSIGNED, 0.6
        self.task_started = self.clock.elapsed()
        self.send(Event.TASK_ACCEPTED, TaskAccepted(
            task_id=p.task_id, reservation_id=p.reservation_id, worker_id=self.id,
            accepted_at=self.clock.now()), correlation_id=p.task_id)
        path, _ = self.world.route(self.node, task.graph_node)
        self.path, self.edge_progress, self.phase = path[1:], 0.0, PHASE_TRAVEL
        self.publish_status()

    def _on_task_status(self, env, p: TaskStatus) -> None:
        if p.worker_id != self.id or p.task_id != self.task_id or self.status == WorkerStatus.OFFLINE:
            return
        answered = self.unconfirmed and p.reason in ("COMPLETION_RECORDED", "COMPLETION_REJECTED")
        revoked = p.reason == "REVOKED" and not self.unconfirmed     # a finished pick waits for its answer
        if answered or revoked:
            self._become_idle()

    def _on_cancelled(self, env, p: TaskCancelled) -> None:
        if p.task_id == self.task_id:
            self._become_idle()

    def _on_safety(self, env, p) -> None:
        was = self.halted()
        self.safety.apply(env.event, p)
        if self.halted() != was and self.status != WorkerStatus.OFFLINE:
            self.publish_status()

    def _become_idle(self) -> None:
        self.task_id, self.unconfirmed, self.path = None, None, []
        self.phase, self.status, self.workload = PHASE_IDLE, WorkerStatus.AVAILABLE, 0.0
        self.publish_status()

    def _on_sim_command(self, env, p: SimCommand) -> None:
        if p.params.get("worker_id") != self.id:
            return
        if p.command == "MAKE_UNAVAILABLE":
            self.go_offline()
        elif p.command == "RESTORE":
            self._become_idle()

    def go_offline(self) -> None:
        """Simulates a crash with an MQTT 'last will': the broker announces the worker as OFFLINE."""
        dropped = self.task_id
        self.task_id, self.phase, self.path, self.workload = None, PHASE_IDLE, [], 0.0
        self.status, self.unconfirmed = WorkerStatus.OFFLINE, None
        self.send(Event.WORKER_OFFLINE, self._status_msg(WorkerStatus.OFFLINE, task_id=dropped or ""),
                  correlation_id=self.id)

    # ------------------------------------------------------------ time
    def tick(self, dt: float) -> None:
        if self.status == WorkerStatus.OFFLINE:
            return
        if not self.halted():
            if self.phase == PHASE_TRAVEL:
                self._walk(dt)
            elif self.phase == PHASE_PICK:
                self._pick(dt)
        self._since_status += dt
        if self._since_status >= HEARTBEAT_S:
            self.publish_status()
            if self.unconfirmed:
                self._send_completion()

    def _walk(self, dt: float) -> None:
        dist = self.speed * dt
        while dist > 0 and self.path and not self.halted():
            nxt = self.path[0]
            left = self.world.edge_len(self.node, nxt) - self.edge_progress
            if dist >= left:
                dist -= left
                self.node, self.edge_progress = nxt, 0.0
                self.path.pop(0)
            else:
                self.edge_progress += dist
                dist = 0
        nxt = self.path[0] if self.path else None
        x, y = self.world.position(self.node, nxt, self.edge_progress)
        self.send(Event.WORKER_LOCATION, WorkerLocation(
            worker_id=self.id, node=self.node, x=x, y=y, speed_mps=self.speed if self.path else 0.0,
            timestamp=self.clock.now()), correlation_id=self.id)
        if not self.path:
            self._arrive()

    def _arrive(self) -> None:
        task = self.known[self.task_id]
        self.status, self.phase = WorkerStatus.IN_PROGRESS, PHASE_PICK
        self.pick_left = task.estimated_duration_s * self.pick_scale
        self.send(Event.TASK_STATUS, TaskStatus(
            task_id=self.task_id, state=TaskState.IN_PROGRESS, worker_id=self.id, progress=0.0),
            correlation_id=self.task_id)
        self.publish_status()

    def _pick(self, dt: float) -> None:
        self.pick_left -= dt
        if self.pick_left > 0:
            return
        task = self.known[self.task_id]
        picked = [PickedLine(sku=task.sku, quantity=task.quantity)] if task.sku else []
        self.unconfirmed = TaskCompleted(
            task_id=task.task_id, order_id=task.order_id, worker_id=self.id, zone=task.owner_zone,
            picked=picked, duration_s=self.clock.elapsed() - self.task_started)
        self.phase = PHASE_REPORT                    # keep the task, and its lease, until answered
        self._send_completion()

    def _send_completion(self) -> None:
        self.send(Event.TASK_COMPLETED, self.unconfirmed,
                  correlation_id=self.unconfirmed.order_id or self.unconfirmed.task_id)
