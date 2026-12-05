"""Resource Agent (component 26): one per human worker or AMR. The "individual forager".

Messages and ledger calls (rule 11: executor reports, owner writes):
  AWARD (resources/<R>/commands) ... confirm within the lease -> CONFIRM to the owner zone,
                                     or DECLINE (busy, battery, offline)
  travel ........................... congestion-aware route; enters/leaves aisles in the world
  arrival .......................... TASK_PROGRESS(STARTED) -> owner moves task to IN_PROGRESS
  pick ............................. Ledger.confirm_line (its OWN bound lines only); a hidden
                                     shortage -> Ledger.report_short; then TASK_PROGRESS(LINE_CONFIRMED)
  every lease_renew_s .............. Ledger.renew_lease; refused -> the task is no longer mine: drop it
  every heartbeat_s ................ RESOURCE_HEARTBEAT + WORKER_STATUS (retained)
  ledger down ...................... picks are queued as FACTS and replayed later (rule 12)
  idle ............................. self-selects low-priority work (response thresholds, 07 E);
                                     AMRs opportunity-charge at the hub
"""
from __future__ import annotations

import random
import zlib
from typing import Optional

from biohive_contracts import (
    Capability, Config, DecisionType, Event, FactType, ResourceType, SELF_SELECT_TYPES, TaskType, WorkerStatus,
    ZoneId, response_probability, topics,
)
from biohive_contracts.models import (
    Award, BidLost, Confirm, Decline, Fact, LeaseEvent, OptionScore, ResourceHeartbeat, Signal, TaskCreated,
    TaskProgress, WorkerLocation, WorkerStatusMsg,
)
from biohive_core.ledger import Conflict, Ledger, LedgerError, Rejected

from .learning import EstimatorStore
from .runtime import Agent
from .world import World

IDLE, CONFIRMING, TRAVEL, PICK, RETURN, CHARGE = "IDLE", "CONFIRMING", "TRAVEL", "PICK", "RETURN", "CHARGE"


class ResourceAgent(Agent):
    def __init__(self, row: dict, bus, clock, cfg: Config, world: World, ledger: Ledger, est: EstimatorStore,
                 seed: int = 0, deaf: bool = False, pick_noise: float = 0.2, decision_sink=None):
        super().__init__(f"resource-{row['worker_id']}", bus, clock, cfg, decision_sink)
        self.id = row["worker_id"]
        self.rtype = ResourceType(row["resource_type"])
        self.home_zone = ZoneId(row["home_zone"])
        self.zone = ZoneId(row["zone_id"])
        self.caps = [Capability(c) for c in row["capabilities"].split(",")]
        self.speed = float(row["speed_mps"])
        self.node = row["location_node"]
        self.battery: Optional[float] = row["battery"]
        self.world, self.ledger, self.est = world, ledger, est
        self.rng = random.Random(seed * 1_000_003 + zlib.crc32(self.id.encode()))
        self.deaf, self.pick_noise = deaf, pick_noise

        self.status = WorkerStatus.AVAILABLE
        self.phase = IDLE
        self.task: Optional[TaskCreated] = None
        self.reservation: Optional[str] = None
        self.owner_zone: Optional[ZoneId] = None
        self.path: list[str] = []
        self.edge_progress = 0.0
        self.timer = 0.0
        self.pick_s = 0.0
        self.task_t0 = 0.0
        self.busy_s = 0.0
        self.facts: list[Fact] = []
        self.done_locally: set[str] = set()
        self.congested: set[str] = set()
        self._since_renew = 0.0
        self._since_loc = 0.0
        self.offers: dict[str, tuple[TaskCreated, float]] = {}
        self.theta = {t.value: 0.5 for t in SELF_SELECT_TYPES}

        self.listen(topics.resource_topic(self.id, "commands"))
        self.listen(topics.ALL_ZONE_SIGNALS)
        self.listen(topics.ALL_ZONE_TASKS)
        self.on(Event.AWARD, self._on_award)
        self.on(Event.BID_LOST, lambda e, p: None)
        self.on(Event.CONGESTION, self._on_signal)
        self.on(Event.CONGESTION_CLEARED, self._on_signal)
        self.on(Event.AISLE_BLOCKED, self._on_signal)
        self.on(Event.TASK_CREATED, self._on_task_created)

    # ------------------------------------------------------------ status messages
    def load(self) -> float:
        if not self.task:
            return 0.0
        left = max(0.0, self.pick_s) if self.phase == PICK else self.task.estimated_duration_s
        travel = self.world.distance(self.node, self.task.graph_node) / self.speed
        return max(0.0, min(1.0, (left + travel) / self.cfg["zone_load_horizon_s"]))

    def status_msg(self, status: Optional[WorkerStatus] = None) -> WorkerStatusMsg:
        return WorkerStatusMsg(
            worker_id=self.id, resource_type=self.rtype, home_zone=self.home_zone, zone=self.zone, location=self.node,
            status=status or self.status, load=self.load(), capabilities=self.caps,
            active_task_id=self.task.task_id if self.task else None,
            battery=None if self.battery is None else round(max(0.0, min(1.0, self.battery)), 4), sim_time=self.clock.now())

    def publish_status(self) -> None:
        self.send(Event.WORKER_STATUS, self.status_msg(), correlation_id=self.id)

    def on_heartbeat(self) -> None:
        self.send(Event.RESOURCE_HEARTBEAT, ResourceHeartbeat(
            worker_id=self.id, status=self.status, active_task_id=self.task.task_id if self.task else None,
            battery=None if self.battery is None else round(max(0.0, min(1.0, self.battery)), 4), sim_time=self.clock.now()))
        self.publish_status()

    # ------------------------------------------------------------ handlers
    def _on_signal(self, env, p: Signal) -> None:
        if not p.aisle:
            return
        if p.signal.value in ("CONGESTION", "AISLE_BLOCKED"):
            self.congested.add(p.aisle)
        else:
            self.congested.discard(p.aisle)

    def _on_task_created(self, env, p: TaskCreated) -> None:
        if p.task_type in SELF_SELECT_TYPES:
            self.offers[p.task_id] = (p, self.clock.now())

    def _on_award(self, env, p: Award) -> None:
        if p.worker_id != self.id or self.deaf:
            return
        if self.task is not None and self.task.task_id == p.task_id:
            return                                        # duplicate award for my own task
        reason = None
        if self.task is not None or self.status in (WorkerStatus.OFFLINE, WorkerStatus.UNAVAILABLE):
            reason = "BUSY"
        elif self.rtype == ResourceType.AMR and not self._energy_ok(p.task):
            reason = "BATTERY_INSUFFICIENT"
        if reason:
            self.send(Event.DECLINE, Decline(task_id=p.task_id, reservation_id=p.reservation_id, worker_id=self.id,
                                             reason=reason), correlation_id=p.task_id, zone=p.owner_zone.value,
                      causation_id=env.message_id)
            return
        self._take(p.task, p.reservation_id, p.owner_zone)

    def _take(self, task: TaskCreated, reservation_id: str, owner: ZoneId) -> None:
        self.task, self.reservation, self.owner_zone = task, reservation_id, owner
        self.status = WorkerStatus.ASSIGNED
        self.phase = CONFIRMING
        self.timer = self.cfg["human_accept_delay_s"] if self.rtype == ResourceType.HUMAN else 0.0
        self.task_t0 = self.clock.now()
        self.zone = owner
        self._since_renew = 0.0

    def _energy_ok(self, task: TaskCreated) -> bool:
        if self.battery is None:
            return True
        d = self.world.distance(self.node, task.graph_node) + self.world.distance(task.graph_node, f"{self.home_zone}-HUB")
        need = d * self.cfg["battery_drain_per_m"] + 0.10
        return self.battery - need >= self.cfg["battery_min_for_task"] - 0.10 and self.battery >= self.cfg["battery_min_for_task"]

    # ------------------------------------------------------------ lifecycle
    def crash(self) -> None:
        super().crash()
        self.world.leave_all(self.id)

    def recover(self) -> None:
        super().recover()
        self._drop("RESTORED")
        self.status = WorkerStatus.AVAILABLE
        self.publish_status()

    def _drop(self, why: str) -> None:
        self.stats[f"dropped_{why}"] += 1
        self.task, self.reservation, self.owner_zone = None, None, None
        self.phase, self.path, self.status = IDLE, [], WorkerStatus.AVAILABLE
        self.zone = self.home_zone

    # ------------------------------------------------------------ tick
    def step(self, dt: float) -> None:
        if self.task is not None:
            self.busy_s += dt
        self._replay_facts()
        self._renew(dt)
        if self.phase == CONFIRMING:
            self.timer -= dt
            if self.timer <= 0:
                self.send(Event.CONFIRM, Confirm(task_id=self.task.task_id, reservation_id=self.reservation, worker_id=self.id),
                          correlation_id=self.task.task_id, zone=self.owner_zone.value)
                self._route_to(self.task.graph_node)
                self.phase = TRAVEL
                self.publish_status()
        elif self.phase in (TRAVEL, RETURN):
            self._walk(dt)
        elif self.phase == PICK:
            self._pick(dt)
        elif self.phase == CHARGE:
            self.battery = min(1.0, self.battery + self.cfg["battery_charge_per_s"] * dt)
            if self.battery >= 0.95:
                self.phase, self.status = IDLE, WorkerStatus.AVAILABLE
                self.publish_status()
        if self.phase == IDLE and self.task is None:
            self._idle(dt)
        self._since_loc += dt
        if self._since_loc >= 5 and self.phase in (TRAVEL, RETURN):
            self._since_loc = 0.0
            x, y = self.world.position(self.node)
            self.send(Event.WORKER_LOCATION, WorkerLocation(worker_id=self.id, node=self.node, x=x, y=y,
                                                            speed_mps=self.speed, sim_time=self.clock.now()))

    def _renew(self, dt: float) -> None:
        if self.task is None or self.phase == CONFIRMING:
            return
        self._since_renew += dt
        if self._since_renew < self.cfg["lease_renew_s"]:
            return
        self._since_renew = 0.0
        try:
            lease = self.ledger.renew_lease(self.task.task_id, self.id, self.clock.now())
            self.send(Event.LEASE_RENEWED, LeaseEvent(task_id=self.task.task_id, owner_zone=self.owner_zone,
                                                      worker_id=self.id, reservation_id=self.reservation,
                                                      lease_expires_sim=lease), correlation_id=self.task.task_id)
        except Rejected:
            if self.ledger.task(self.task.task_id)["state"] == "RESERVED":
                return                                     # owner has not processed CONFIRM yet
            self.world.leave_all(self.id)
            self._drop("LEASE_LOST")
        except LedgerError:
            pass                                           # ledger down: keep working (DEGRADED)

    def _route_to(self, target: str) -> None:
        path, _ = self.world.route(self.node, target, self.congested, self.cfg["congestion_edge_penalty"])
        self.path, self.edge_progress = path[1:], 0.0

    def _walk(self, dt: float) -> None:
        dist = self.speed * dt
        moved = 0.0
        while dist > 0 and self.path:
            nxt = self.path[0]
            if nxt in self.world.blocked and nxt != (self.task.graph_node if self.task else None):
                self._route_to(self.path[-1])            # re-plan around a block
                if not self.path or self.path[0] == nxt:
                    break
                continue
            left = self.world.edge_len(self.node, nxt) - self.edge_progress
            if dist >= left:
                dist -= left
                moved += left
                self.node, self.edge_progress = nxt, 0.0
                self.path.pop(0)
                self.world.enter(self.id, self.node)
            else:
                self.edge_progress += dist
                moved += dist
                dist = 0
        if self.battery is not None:
            self.battery = max(0.0, self.battery - moved * self.cfg["battery_drain_per_m"])
        if not self.path:
            if self.phase == TRAVEL:
                self._arrive()
            else:
                self.phase = IDLE

    def _arrive(self) -> None:
        self.phase, self.status = PICK, WorkerStatus.IN_PROGRESS
        key = f"handle:{self.id}:{self.task.task_type.value}"
        base = self.est.predict(key, self.task.estimated_duration_s)
        self.pick_s = max(1.0, self.task.estimated_duration_s * (1 + self.rng.uniform(-self.pick_noise, self.pick_noise)))
        self._pick_t0 = self.clock.now()
        self._predicted_pick = base
        self._started()
        self.publish_status()

    def _started(self) -> None:
        self.send(Event.TASK_PROGRESS, TaskProgress(task_id=self.task.task_id, worker_id=self.id, phase="STARTED",
                                                    remaining_qty=self.task.quantity, position=self.node),
                  correlation_id=self.task.task_id)

    def _pick(self, dt: float) -> None:
        self.pick_s -= dt
        if self.pick_s > 0:
            return
        t = self.task
        if t.task_id in self.done_locally:
            return self._finish()
        row = self.ledger.task(t.task_id) if self.ledger.available else None
        remaining = row["remaining_qty"] if row else t.quantity
        missing = 0
        if t.task_type == TaskType.PICKING and t.sku:
            missing = min(remaining, self.world.shortage.get((t.sku, t.location_id), 0))
        found = remaining - missing
        key = f"{self.id}-{t.task_id}-{self.reservation}"
        try:
            if found > 0:
                self.ledger.confirm_line(t.task_id, self.id, found, self.clock.now(), key=f"{key}-L")
            if missing > 0:
                self.ledger.report_short(t.task_id, self.id, missing, self.clock.now(), key=f"{key}-S")
                self.world.shortage[(t.sku, t.location_id)] -= missing
        except Rejected as exc:
            if "NOT_IN_PROGRESS" in str(exc) and row and row["state"] in ("ACCEPTED", "RESERVED"):
                self.stats["start_resent"] += 1
                self._started()                       # STARTED may have been lost: say it again
                self.pick_s = 1.0
                return
            self.world.leave_all(self.id)
            return self._drop("REJECTED")
        except Conflict:
            self.pick_s = 1.0
            return
        except LedgerError:
            if found > 0:                             # DEGRADED: queue the fact, replay later
                self.facts.append(Fact(fact_type=FactType.LINE_PICKED, task_id=t.task_id, worker_id=self.id, line=1,
                                       quantity=found, sim_time=self.clock.now(), idempotency_key=f"{key}-L"))
            self.done_locally.add(t.task_id)
            self.stats["facts_queued"] += 1
        self.est.update(f"handle:{self.id}:{t.task_type.value}", self.clock.now() - self._pick_t0)
        if t.task_type.value in self.theta:
            self.theta[t.task_type.value] = max(self.cfg["theta_min"], self.theta[t.task_type.value] - self.cfg["theta_learn"])
        self._finish()

    def _finish(self) -> None:
        t = self.task
        if t.task_id in self.done_locally and self.facts:
            return                                    # wait for the ledger before reporting completion
        self.send(Event.TASK_PROGRESS, TaskProgress(task_id=t.task_id, worker_id=self.id, phase="LINE_CONFIRMED", line=1,
                                                    qty_confirmed=t.quantity, remaining_qty=0, position=self.node),
                  correlation_id=t.order_id or t.task_id)
        self.done_locally.discard(t.task_id)
        self.task, self.reservation, self.owner_zone = None, None, None
        self.status = WorkerStatus.AVAILABLE
        self.zone = self.home_zone
        hub = f"{self.zone}-HUB"
        self._route_to(hub)
        self.phase = RETURN if self.path else IDLE
        self.publish_status()

    def _replay_facts(self) -> None:
        if not self.facts or not self.ledger.available:
            return
        for f in list(self.facts):
            res = self.ledger.report_fact(f)
            if not res.get("applied") and "NOT_IN_PROGRESS" in res.get("reason", "") and self.task \
                    and self.task.task_id == f.task_id:
                self._started()                       # the owner never saw STARTED (ledger was down): retry
                self.stats["facts_waiting"] += 1
                continue
            self.stats["facts_replayed" if res.get("applied") else "facts_rejected"] += 1
            self.facts.remove(f)
        if self.task is not None and self.phase == PICK and self.task.task_id in self.done_locally:
            self._finish()

    def _idle(self, dt: float) -> None:
        if self.rtype == ResourceType.AMR and self.battery is not None and self.battery < self.cfg["battery_opportunity_charge"]:
            hub = f"{self.home_zone}-HUB"
            if self.node == hub:
                self.phase, self.status = CHARGE, WorkerStatus.CHARGING
                self.publish_status()
            else:
                self._route_to(hub)
                self.phase = RETURN
            return
        for k in list(self.theta):
            self.theta[k] = min(self.cfg["theta_max"], self.theta[k] + self.cfg["theta_forget"] * dt)
        self._self_select(dt)

    def _self_select(self, dt: float) -> None:
        """Response-threshold model: idle workers claim waiting low-priority work themselves."""
        now = self.clock.now()
        for tid, (t, t0) in sorted(self.offers.items()):
            if t.owner_zone != self.home_zone:
                continue
            s = (now - t0) / 60.0
            p = response_probability(s, self.theta.get(t.task_type.value, 0.5))
            if self.rng.random() >= p * dt * 0.2:
                continue
            row = self.ledger.task(tid) if self.ledger.available else None
            if not row or row["state"] != "AVAILABLE":
                self.offers.pop(tid, None)
                continue
            try:
                rsv = self.ledger.reserve_task(tid, self.id, None, row["version"], now, actor=self.name)
            except (Rejected, Conflict, LedgerError):
                continue
            self.offers.pop(tid, None)
            self.decision(DecisionType.SELF_SELECT, tid, self.id, f"stimulus {s:.2f} vs threshold {self.theta[t.task_type.value]:.2f}",
                          options=[OptionScore(option=self.id, cost_s=0.0, terms={"p": round(p, 3)})])
            self._take(t, rsv, t.owner_zone)
            return
