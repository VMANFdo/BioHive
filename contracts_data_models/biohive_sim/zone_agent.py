"""Autonomous Zone Agent (component 05) with its Signalling (06), Allocation (07) and a simple
congestion-aware routing view (08). Built on the Agent Runtime (25).

Each tick (spec §5/25 loop):
  perceive   beliefs about resources (WORKER_STATUS), neighbours (FORECAST_UPDATE, heartbeats),
             signals; owned tasks are READ from the ledger (the database is the authority)
  predict    zone load now / 60 s / 300 s from queued work + EWMA arrivals
  signal     pressure field per aisle (decay + occupancy deposits), hysteresis, dwell time,
             quorum for zone-level congestion; WORKLOAD_SPIKE / WORKLOAD_NORMAL
  decide     L0: assign the lowest-cost eligible local worker (cost in SECONDS, shared formula)
             L1: advertise tasks predicted to finish late; bid for neighbours with held workers;
                 close bid windows and award (contract net with holds and confirmation)
             L2: escalate to the coordinator after max hops without bids
  commit     Ledger commands (CAS); AWARD / BID_LOST / TASK_COMPLETED messages
  record     DECISION_RECORD for every decision
Execution (rule 11): resources report (CONFIRM, TASK_PROGRESS), only the owner writes state.
Resilience: AUTONOMOUS when the coordinator is silent; DEGRADED when the ledger is down;
CUSTODY of a silent neighbour's waiting tasks after custody_timeout_s.

Flags: allocate=False makes it execution-only (central baselines); cooperation=False is B3.
"""
from __future__ import annotations

import math
from typing import Optional

from biohive_contracts import (
    AgentMode, AutonomyLevel, Config, DecisionType, Event, PRIORITY_WEIGHT, Priority, SELF_SELECT_TYPES,
    Severity, SignalType, TaskState, ZoneId, cost_seconds, field_update, topics, zones_within,
)
from biohive_contracts.models import (
    Award, BidLost, Confirm, Decline, Escalated, ForecastUpdate, OptionScore, PickedLine, RemovedOption, Signal,
    TaskAccepted, TaskAdvertisement, TaskBid, TaskCompleted, TaskProgress, WorkerStatusMsg, ZoneModeChanged, ZoneStatus,
    AgentHeartbeat, CostComponents, TaskFailed,
)
from biohive_core.ledger import Conflict, Ledger, LedgerError, Rejected

from .allocation import components, eligible
from .learning import EstimatorStore, Ewma
from .runtime import Agent
from .services import task_created_from_row
from .world import World

AVG_TRAVEL_S = 20.0


class ZoneAgent(Agent):
    def __init__(self, zone: str, ledger: Ledger, bus, clock, cfg: Config, world: World, est: EstimatorStore,
                 cooperation: bool = True, allocate: bool = True, decision_sink=None, outcome_sink=None):
        super().__init__(f"zone-agent-{zone}", bus, clock, cfg, decision_sink)
        self.zone = ZoneId(zone)
        self.ledger, self.world, self.est = ledger, world, est
        self.cooperation, self.allocate = cooperation, allocate
        self.outcome_sink = outcome_sink
        self.workers: dict[str, WorkerStatusMsg] = {}
        self.seen: dict[str, float] = {}
        self.awarded: dict[str, float] = {}             # worker -> time I sent an AWARD (until status catches up)
        self.exclude: dict[str, set[str]] = {}          # task -> workers that declined / failed it
        self.hb: dict[str, float] = {}
        self.forecasts: dict[str, ForecastUpdate] = {}
        self.phi: dict[str, float] = {a: 0.0 for a in world.aisles_of(zone)}
        self.active_aisles: dict[str, tuple[str, float]] = {}
        self.zone_cong: Optional[tuple[str, float]] = None
        self.spike: Optional[tuple[str, float]] = None
        self.congested_elsewhere: set[str] = set()
        self.open_ads: dict[str, dict] = {}
        self.my_holds: dict[str, tuple[str, float]] = {}  # remote task -> (my held worker, hold until)
        self.custody: dict[str, set[str]] = {}
        self.escalated: set[str] = set()
        self.arrivals = Ewma(cfg["forecast_alpha"])
        self._bucket = 0.0
        self._since_status = math.inf
        self._sig_n = 0
        self._cache: list[dict] = []
        self.load_now = self.load_60 = self.load_300 = 0.0
        self.load_samples: list[float] = []

        me = self.zone.value
        self.listen(topics.ALL_RESOURCE_STATUS)
        self.listen(topics.ALL_RESOURCE_PROGRESS)
        self.listen(topics.ALL_RESOURCE_COMMANDS)
        self.listen(topics.zone_topic(me, "advertisements"))
        self.listen(topics.zone_topic(me, "bids"))
        self.listen(topics.zone_topic(me, "tasks"))
        self.listen(topics.ALL_ZONE_FORECAST)
        self.listen(topics.ALL_ZONE_SIGNALS)
        self.listen(topics.ALL_HEARTBEATS)
        self.on(Event.WORKER_STATUS, self._on_worker)
        self.on(Event.WORKER_OFFLINE, self._on_worker_offline)
        self.on(Event.RESOURCE_HEARTBEAT, lambda e, p: self.seen.__setitem__(p.worker_id, self.clock.now()))
        self.on(Event.TASK_PROGRESS, self._on_progress)
        self.on(Event.TASK_ADVERTISEMENT, self._on_advertisement)
        self.on(Event.TASK_BID, self._on_bid)
        self.on(Event.CONFIRM, self._on_confirm)
        self.on(Event.DECLINE, self._on_decline)
        self.on(Event.BID_LOST, self._on_bid_lost)
        self.on(Event.LEASE_EXPIRED, self._on_lease_expired)
        self.on(Event.TASK_CREATED, lambda e, p: self.arrivals.add_event() if p.owner_zone == self.zone else None)
        self.on(Event.FORECAST_UPDATE, lambda e, p: self.forecasts.__setitem__(p.zone.value, p))
        self.on(Event.AGENT_HEARTBEAT, lambda e, p: self.hb.__setitem__(p.agent_id, self.clock.now()))
        for ev in (Event.CONGESTION, Event.CONGESTION_CLEARED, Event.AISLE_BLOCKED):
            self.on(ev, self._on_signal)

    # ================================================================ perception
    def _on_worker(self, env, p: WorkerStatusMsg) -> None:
        self.workers[p.worker_id] = p
        self.seen[p.worker_id] = self.clock.now()
        self.beliefs.set(f"worker:{p.worker_id}", p.status.value, env.sender)
        if p.active_task_id or p.status.value != "AVAILABLE":
            self.awarded.pop(p.worker_id, None)

    def _on_worker_offline(self, env, p: WorkerStatusMsg) -> None:
        self.workers[p.worker_id] = p
        if not self._ledger_ok():
            return
        for t in self._owned():
            if t["assigned_worker"] == p.worker_id and t["state"] in ("RESERVED", "ACCEPTED", "IN_PROGRESS"):
                try:
                    self.ledger.release(t["task_id"], self.zone.value, self.clock.now(), "WORKER_OFFLINE", reassign=True)
                    self.exclude.setdefault(t["task_id"], set()).add(p.worker_id)
                except (Rejected, Conflict):
                    pass

    def _on_lease_expired(self, env, p) -> None:
        if p.owner_zone == self.zone and p.worker_id:
            self.exclude.setdefault(p.task_id, set()).add(p.worker_id)   # do not re-award to a silent worker
            self.awarded.pop(p.worker_id, None)

    def _on_signal(self, env, p: Signal) -> None:
        if p.zone == self.zone or not p.aisle:
            return
        if p.signal in (SignalType.CONGESTION, SignalType.AISLE_BLOCKED):
            self.congested_elsewhere.add(p.aisle)
        else:
            self.congested_elsewhere.discard(p.aisle)

    def congested(self) -> set[str]:
        return set(self.active_aisles) | self.congested_elsewhere | set(self.world.blocked)

    def _ledger_ok(self) -> bool:
        return self.ledger.available

    def _owned(self) -> list[dict]:
        if self._ledger_ok():
            self._cache = self.ledger.owned_tasks(self.zone.value)
        return self._cache

    def local_workers(self) -> list[WorkerStatusMsg]:
        return [w for w in self.workers.values() if w.zone == self.zone and w.status.value != "OFFLINE"]

    # ================================================================ tick
    def step(self, dt: float) -> None:
        now = self.clock.now()
        self.my_holds = {k: v for k, v in self.my_holds.items() if v[1] > now}
        stale = self.cfg["lease_reserved_s"] + 2
        self.awarded = {w: t for w, t in self.awarded.items() if now - t <= stale}
        self._update_mode()
        if self.mode == AgentMode.DEGRADED:
            self._publish_status(dt)
            return
        tasks = self._owned()
        self._reconcile(tasks)
        self._sense(dt)
        self._predict(tasks, dt)
        self._custody()
        if self.allocate:
            self._close_windows()
            self._allocate(self._owned())
        self._publish_status(dt)
        self.load_samples.append(self.load_now)

    def _update_mode(self) -> None:
        now = self.clock.now()
        if not self._ledger_ok():
            return self.set_mode(AgentMode.DEGRADED, "LEDGER_UNAVAILABLE")
        coord_age = now - self.hb.get("global-coordinator", now)
        if self.custody:
            return self.set_mode(AgentMode.CUSTODY, "HOLDING_NEIGHBOUR_TASKS")
        if coord_age > self.cfg["heartbeat_s"] * self.cfg["offline_after_missed"]:
            return self.set_mode(AgentMode.AUTONOMOUS, "COORDINATOR_SILENT")
        self.set_mode(AgentMode.NORMAL, "OK")

    def on_mode_change(self, old, new, reason) -> None:
        self.send(Event.ZONE_MODE_CHANGED, ZoneModeChanged(zone=self.zone, mode=new, previous=old, reason=reason,
                                                           sim_time=self.clock.now()))

    def on_heartbeat(self) -> None:
        self.heartbeat(zone=self.zone, queue_depth=len(self.open_ads))

    def on_recover(self) -> None:
        """Resynchronise: drop stale in-flight negotiations; database wins."""
        self.open_ads.clear()
        self.awarded.clear()
        for t in self._owned():
            if t["state"] in ("ADVERTISED", "BIDDING"):
                try:
                    self.ledger.no_bids(t["task_id"], self.zone.value, self.clock.now())
                except (Rejected, Conflict):
                    pass

    # ================================================================ execution side (owner writes)
    def _on_confirm(self, env, p: Confirm) -> None:
        try:
            self.ledger.accept(p.task_id, p.reservation_id, p.worker_id, self.zone.value, self.clock.now())
            self.send(Event.TASK_ACCEPTED, TaskAccepted(task_id=p.task_id, owner_zone=self.zone, reservation_id=p.reservation_id,
                                                        worker_id=p.worker_id, accepted_sim=self.clock.now()),
                      correlation_id=p.task_id, causation_id=env.message_id)
        except (Rejected, Conflict, LedgerError):
            self.stats["confirm_refused"] += 1

    def _on_decline(self, env, p: Decline) -> None:
        self.exclude.setdefault(p.task_id, set()).add(p.worker_id)
        self.awarded.pop(p.worker_id, None)
        try:
            self.ledger.decline(p.task_id, p.reservation_id, p.worker_id, self.zone.value, self.clock.now())
        except (Rejected, Conflict, LedgerError):
            pass

    def _on_progress(self, env, p: TaskProgress) -> None:
        t = self.ledger.task(p.task_id) if self._ledger_ok() else None
        if not t or t["owner_zone"] != self.zone.value:
            return
        try:
            if p.phase == "STARTED" and t["state"] == "ACCEPTED":
                self.ledger.start(p.task_id, p.worker_id, self.zone.value, self.clock.now())
            elif p.phase == "LINE_CONFIRMED" and t["state"] == "IN_PROGRESS" and t["remaining_qty"] == 0:
                self._complete(t)
        except (Rejected, Conflict, LedgerError):
            self.stats["progress_refused"] += 1

    def _complete(self, t: dict) -> None:
        picked = t["picked_qty"]
        self.ledger.complete(t["task_id"], self.zone.value, self.clock.now())
        dur = self.clock.now() - (self.ledger.db.scalar(
            "SELECT MIN(sim_time) FROM task_history WHERE task_id = ? AND to_state = 'ACCEPTED'", (t["task_id"],)) or self.clock.now())
        self.send(Event.TASK_COMPLETED, TaskCompleted(
            task_id=t["task_id"], order_id=t["order_id"], worker_id=t["assigned_worker"], zone=self.zone,
            picked=[PickedLine(sku=t["sku"], quantity=picked)] if t["sku"] and t["task_type"] == "PICKING" else [],
            duration_s=max(0.0, dur)), correlation_id=t["order_id"] or t["task_id"])
        if self.outcome_sink:
            self.outcome_sink(t["task_id"], self.clock.now())

    def _reconcile(self, tasks: list[dict]) -> None:
        """Robust to lost messages: finish tasks whose lines are all confirmed; tidy orphan negotiations."""
        for t in tasks:
            try:
                if t["state"] == "IN_PROGRESS" and t["remaining_qty"] == 0:
                    self._complete(t)
                elif t["state"] in ("ADVERTISED", "BIDDING") and t["task_id"] not in self.open_ads and self.allocate:
                    self.ledger.no_bids(t["task_id"], self.zone.value, self.clock.now())
            except (Rejected, Conflict, LedgerError):
                pass

    # ================================================================ signalling (06)
    def _signal(self, ev: Event, stype: SignalType, severity: Severity, aisle: Optional[str] = None,
                field: Optional[float] = None, value: Optional[float] = None, sources: int = 1,
                clears: Optional[str] = None, act: Optional[float] = None, rec: Optional[float] = None) -> str:
        self._sig_n += 1
        sid = f"SIG-{self.zone.value}-{self._sig_n:05d}"
        self.send(ev, Signal(signal_id=sid, signal=stype, zone=self.zone, severity=severity, aisle=aisle,
                             field=None if field is None else round(field, 4), value=value, sources=sources,
                             activation_threshold=act, recovery_threshold=rec, activated_sim=self.clock.now(),
                             ttl_s=self.cfg["signal_ttl_s"], clears_signal_id=clears))
        self.decision(DecisionType.SIGNAL, aisle or self.zone.value, stype.value, f"field {field} value {value}",
                      beliefs=[f"field:{aisle}"] if aisle else [])
        return sid

    def _sense(self, dt: float) -> None:
        now, k = self.clock.now(), self.cfg["field_decay_k"]
        act, rec, dwell = self.cfg["congestion_activate"], self.cfg["congestion_recover"], self.cfg["min_signal_dwell_s"]
        for a in self.phi:
            occ = self.world.occupancy(a)
            # decaying field; deposits proportional to the occupancy sensor (spec 6/06 A)
            self.phi[a] = field_update(self.phi[a], dt, k, deposit=(1 - math.exp(-k * dt)) * occ)
            self.beliefs.set(f"field:{a}", round(self.phi[a], 4), "occupancy-sensor")
            active = self.active_aisles.get(a)
            if active is None and self.phi[a] >= act:
                self.active_aisles[a] = (self._signal(Event.CONGESTION, SignalType.CONGESTION, Severity.WARNING, a,
                                                      self.phi[a], round(occ, 3), act=act, rec=rec), now)
            elif active and self.phi[a] <= rec and now - active[1] >= dwell:
                self._signal(Event.CONGESTION_CLEARED, SignalType.CONGESTION_CLEARED, Severity.INFO, a, self.phi[a],
                             round(occ, 3), clears=active[0], act=act, rec=rec)
                del self.active_aisles[a]
        # quorum: zone-level CRITICAL only when enough independent aisles agree
        q = len(self.active_aisles)
        if self.zone_cong is None and q >= self.cfg["quorum_sources"]:
            self.zone_cong = (self._signal(Event.CONGESTION, SignalType.CONGESTION, Severity.CRITICAL, sources=q), now)
        elif self.zone_cong and q < self.cfg["quorum_sources"] and now - self.zone_cong[1] >= dwell:
            self._signal(Event.CONGESTION_CLEARED, SignalType.CONGESTION_CLEARED, Severity.INFO, clears=self.zone_cong[0])
            self.zone_cong = None

    # ================================================================ prediction (10.1)
    def _predict(self, tasks: list[dict], dt: float) -> None:
        now = self.clock.now()
        self._bucket += dt
        if self._bucket >= 60:
            self._bucket = 0.0
            self.arrivals.close_bucket()
        waiting = [t for t in tasks if t["state"] in ("AVAILABLE", "ADVERTISED", "BIDDING")]
        work = sum(t["est_duration_s"] + AVG_TRAVEL_S for t in tasks)
        n = max(1, len(self.local_workers()))
        H = self.cfg["zone_load_horizon_s"]
        lam = self.arrivals.value / 60.0
        eff = 20.0 + AVG_TRAVEL_S
        self.load_now = work / (n * H)
        self.load_60 = (work + lam * 60 * eff) / (n * H)
        self.load_300 = (work + lam * 300 * eff) / (n * H)
        self.beliefs.set("zone:load", round(self.load_now, 4), "forecast")
        pending = len(waiting)
        spike_on = self.load_now >= self.cfg["workload_spike"] or pending >= self.cfg["pending_spike"]
        if self.spike is None and spike_on:
            self.spike = (self._signal(Event.WORKLOAD_SPIKE, SignalType.WORKLOAD_SPIKE, Severity.CRITICAL,
                                       value=round(self.load_now, 3), act=self.cfg["workload_spike"],
                                       rec=self.cfg["workload_recover"]), now)
        elif self.spike and self.load_now <= self.cfg["workload_recover"] and pending < self.cfg["pending_spike"] / 2 \
                and now - self.spike[1] >= self.cfg["min_signal_dwell_s"]:
            self._signal(Event.WORKLOAD_NORMAL, SignalType.WORKLOAD_NORMAL, Severity.INFO, value=round(self.load_now, 3),
                         clears=self.spike[0])
            self.spike = None

    def predicted_local_finish(self, t: dict, position: int) -> float:
        """When would this task finish if it waits for a local worker? Queue model, spec 07 C."""
        now = self.clock.now()
        ws = self.local_workers()
        n = max(1, len(ws))
        avg = t["est_duration_s"] + AVG_TRAVEL_S
        busy_left = sorted(max(0.0, w.load * self.cfg["zone_load_horizon_s"]) for w in ws) or [avg]
        first_free = busy_left[min(position, len(busy_left) - 1)] if position < n else busy_left[0] + (position // n) * avg
        return now + first_free + avg

    # ================================================================ allocation (07)
    def _candidates(self, t: dict, exclude: set[str]) -> tuple[list, list[RemovedOption]]:
        now = self.clock.now()
        cands, removed = eligible(self.workers.values(), t, now, self.cfg, zone=self.zone.value,
                                  exclude=exclude | set(self.awarded) | {w for w, _ in self.my_holds.values()}, seen=self.seen,
                                  stale_s=self.cfg["heartbeat_s"] * self.cfg["offline_after_missed"])
        out = []
        for w in cands:
            c = components(w, t, self.world, self.est, self.cfg, self.congested())
            if c is None:
                removed.append(RemovedOption(option=w.worker_id, constraint="NO_ROUTE"))
                continue
            cost, terms = cost_seconds(c, self.cfg, now, t["deadline_sim"])
            out.append((cost, w.load, w.worker_id, w, c, terms))
        out.sort(key=lambda x: x[:3])
        return out, removed

    def _allocate(self, tasks: list[dict]) -> None:
        now = self.clock.now()
        grace = 30.0
        waiting = [t for t in tasks if t["state"] == "AVAILABLE"
                   and not (t["task_type"] in {x.value for x in SELF_SELECT_TYPES} and now - t["created_sim"] < grace)]
        waiting.sort(key=lambda t: (-PRIORITY_WEIGHT[Priority(t["priority"])], t["deadline_sim"] or math.inf, t["task_id"]))
        ads = 0
        for pos, t in enumerate(waiting):
            cands, removed = self._candidates(t, self.exclude.get(t["task_id"], set()))
            if cands:
                self._assign_local(t, cands, removed)
                continue
            if not self.cooperation or t["hops"] >= self.cfg["max_hops"] or ads >= self.cfg["max_ads_per_tick"]:
                if self.cooperation and t["hops"] >= self.cfg["max_hops"] and t["task_id"] not in self.escalated:
                    self._escalate(t)
                continue
            finish = self.predicted_local_finish(t, pos)
            late = t["deadline_sim"] is not None and finish > t["deadline_sim"] - self.cfg["advertise_margin_s"]
            # nobody local is merely busy: capability, battery or exclusions rule every local worker out
            no_capacity = not any(r.constraint.startswith("STATUS_") for r in removed)
            if late or self.spike is not None or no_capacity:
                why = "PREDICTED_LATE" if late else ("WORKLOAD_SPIKE" if self.spike is not None else "NO_LOCAL_CAPACITY")
                if self._advertise(t, finish, why):
                    ads += 1

    def _assign_local(self, t: dict, cands: list, removed: list[RemovedOption]) -> bool:
        now = self.clock.now()
        options = [OptionScore(option=c[2], cost_s=c[0], terms={k: round(v, 3) for k, v in c[5].items()}) for c in cands[:5]]
        for cost, _, wid, w, comp, terms in cands:
            try:
                rsv = self.ledger.reserve_task(t["task_id"], wid, self.zone.value, t["version"], now)
            except Rejected:
                continue
            except Conflict:
                return False
            self._award(t, wid, rsv, None, w.zone)
            self.decision(DecisionType.ASSIGN, t["task_id"], wid, "lowest cost eligible local worker", options, removed,
                          beliefs=[f"worker:{wid}"], level=AutonomyLevel.L0,
                          predicted_finish=now + comp.t_travel + comp.t_queue + comp.t_cong + comp.t_handle)
            return True
        return False

    def _award(self, t: dict, wid: str, rsv: str, bid_id: Optional[str], worker_zone: ZoneId) -> None:
        self.awarded[wid] = self.clock.now()
        fresh = self.ledger.task(t["task_id"])
        self.send(Event.AWARD, Award(task_id=t["task_id"], reservation_id=rsv, worker_id=wid, owner_zone=self.zone,
                                     worker_zone=worker_zone, bid_id=bid_id, lease_expires_sim=fresh["lease_expires_sim"],
                                     task=task_created_from_row(fresh)), correlation_id=t["order_id"] or t["task_id"])

    def _escalate(self, t: dict) -> None:
        self.escalated.add(t["task_id"])
        self.decision(DecisionType.ESCALATE, t["task_id"], "global-coordinator", "no bids after max hops",
                      level=AutonomyLevel.L2)
        self.send(Event.ESCALATED, Escalated(agent_id=self.name, level=AutonomyLevel.L2, subject=t["task_id"],
                                             reason="NO_BIDS_AT_MAX_HOPS", sim_time=self.clock.now()),
                  correlation_id=t["task_id"])

    # ---------------------------------------------------------------- contract net: owner side
    def _advertise(self, t: dict, finish: float, why: str) -> bool:
        now = self.clock.now()
        try:
            self.ledger.advertise(t["task_id"], self.zone.value, now)
        except (Rejected, Conflict):
            return False
        radius = t["hops"] + 1
        targets = zones_within(self.zone, radius)
        self.open_ads[t["task_id"]] = {"end": now + self.cfg["bid_window_s"], "bids": [], "radius": radius}
        ad = TaskAdvertisement(task_id=t["task_id"], origin_zone=self.zone, task_type=t["task_type"], location=t["graph_node"],
                               priority=Priority(t["priority"]), estimated_duration_s=t["est_duration_s"],
                               required_capabilities=[c for c in t["required_caps"].split(",") if c],
                               deadline_sim=t["deadline_sim"], bid_window_s=self.cfg["bid_window_s"], hops=t["hops"],
                               radius=min(3, radius))
        for z in targets:
            self.send(Event.TASK_ADVERTISEMENT, ad, correlation_id=t["order_id"] or t["task_id"], zone=z.value)
        self.decision(DecisionType.ADVERTISE, t["task_id"], ",".join(z.value for z in targets), why,
                      level=AutonomyLevel.L1, predicted_finish=finish, beliefs=["zone:load"])
        return True

    def _on_bid(self, env, p: TaskBid) -> None:
        ad = self.open_ads.get(p.task_id)
        if ad is None or self.clock.now() > ad["end"]:
            self.stats["late_bid"] += 1
            return
        t = self.ledger.task(p.task_id)
        if t and t["state"] == "ADVERTISED":
            try:
                self.ledger.first_bid(p.task_id, self.zone.value, self.clock.now())
            except (Rejected, Conflict):
                pass
        cost, terms = cost_seconds(p.components, self.cfg, self.clock.now(), t["deadline_sim"] if t else None)
        self.ledger.record_bid(p.bid_id, p.task_id, p.bidder_zone.value, p.worker_id, p.components.model_dump(), cost,
                               self.clock.now())
        ad["bids"].append((cost, p, terms))

    def _close_windows(self) -> None:
        now = self.clock.now()
        for tid, ad in list(self.open_ads.items()):
            if now < ad["end"]:
                continue
            del self.open_ads[tid]
            t = self.ledger.task(tid)
            if not t or t["state"] not in ("ADVERTISED", "BIDDING"):
                continue
            options = [(c, "bid", p, terms) for c, p, terms in ad["bids"]]
            local, removed = self._candidates(t, self.exclude.get(tid, set()))
            options += [(c[0], "local", c, c[5]) for c in local[:1]]
            options.sort(key=lambda o: o[0])
            won = None
            if t["state"] == "ADVERTISED" and options:
                # only local options (no bids arrived): back to AVAILABLE first
                t = self.ledger.no_bids(tid, self.zone.value, now)
            for cost, kind, obj, terms in options:
                try:
                    t = self.ledger.task(tid)
                    if kind == "bid":
                        rsv = self.ledger.reserve_task(tid, obj.worker_id, self.zone.value, t["version"], now, bid_id=obj.bid_id)
                        self._award(t, obj.worker_id, rsv, obj.bid_id, obj.bidder_zone)
                        won = (obj.worker_id, cost, kind)
                    else:
                        rsv = self.ledger.reserve_task(tid, obj[2], self.zone.value, t["version"], now)
                        self._award(t, obj[2], rsv, None, self.zone)
                        won = (obj[2], cost, kind)
                    break
                except (Rejected, Conflict):
                    continue
            for cost, p, _ in ad["bids"]:
                if not won or p.worker_id != won[0]:
                    self.send(Event.BID_LOST, BidLost(task_id=tid, bid_id=p.bid_id, worker_id=p.worker_id,
                                                      bidder_zone=p.bidder_zone), correlation_id=tid)
            opts = [OptionScore(option=(o[2].worker_id + "@" + o[2].bidder_zone.value) if o[1] == "bid" else o[2][2] + "@local",
                                cost_s=o[0], terms={k: round(v, 3) for k, v in o[3].items()}) for o in options]
            if won:
                self.decision(DecisionType.AWARD, tid, won[0], f"lowest cost of {len(options)} options ({won[2]})", opts,
                              level=AutonomyLevel.L1)
            else:
                t = self.ledger.task(tid)
                if t["state"] in ("ADVERTISED", "BIDDING"):
                    self.ledger.no_bids(tid, self.zone.value, now)
                self.decision(DecisionType.AWARD, tid, None, "no valid bid: hops + 1", opts, level=AutonomyLevel.L1)

    # ---------------------------------------------------------------- contract net: bidder side
    def _on_advertisement(self, env, p: TaskAdvertisement) -> None:
        if not self.cooperation or not self.allocate or p.origin_zone == self.zone or self.spike is not None:
            return
        if self.mode == AgentMode.DEGRADED:
            return
        t = self.ledger.task(p.task_id)
        if not t:
            return
        cands, _ = self._candidates(t, set())
        now = self.clock.now()
        for cost, _, wid, w, comp, terms in cands:
            until = now + p.bid_window_s + self.cfg["hold_extra_s"]
            hold = self.ledger.place_hold(wid, p.task_id, self.zone.value, until, now)
            if not hold:
                continue
            self.my_holds[p.task_id] = (wid, until)
            bid = TaskBid(bid_id=f"BID-{self.zone.value}-{hold}", task_id=p.task_id, bidder_zone=self.zone, worker_id=wid,
                          components=comp, bidder_cost_s=cost, hold_until_sim=until)
            self.send(Event.TASK_BID, bid, correlation_id=p.task_id, zone=p.origin_zone.value, causation_id=env.message_id)
            self.decision(DecisionType.BID, p.task_id, wid, f"help zone {p.origin_zone.value}",
                          [OptionScore(option=wid, cost_s=cost, terms={k: round(v, 3) for k, v in terms.items()})],
                          level=AutonomyLevel.L1)
            return

    def _on_bid_lost(self, env, p: BidLost) -> None:
        if p.bidder_zone != self.zone:
            return
        if self.my_holds.get(p.task_id, (None,))[0] == p.worker_id:
            del self.my_holds[p.task_id]
        try:
            self.ledger.release_hold(p.worker_id, p.task_id)
        except LedgerError:
            pass

    # ================================================================ custody (12)
    def _custody(self) -> None:
        now = self.clock.now()
        limit = self.cfg["custody_timeout_s"]
        for n in zones_within(self.zone, 1):
            agent = f"zone-agent-{n.value}"
            silent = now - self.hb.get(agent, now) > limit
            if silent:
                # the alive neighbour with the lowest letter takes custody (deterministic, no double custody)
                alive = [z for z in zones_within(n, 1) if now - self.hb.get(f"zone-agent-{z.value}", now) <= limit
                         or z == self.zone]
                if alive and min(alive, key=lambda z: z.value) == self.zone:
                    moved = self.ledger.take_custody(n.value, self.zone.value, now)
                    if moved:
                        self.custody.setdefault(n.value, set()).update(moved)
                        self.decision(DecisionType.CUSTODY, n.value, self.zone.value, f"took {len(moved)} waiting tasks",
                                      level=AutonomyLevel.L1)
            elif n.value in self.custody:
                back = self.ledger.return_custody(n.value, self.zone.value, self.custody.pop(n.value), now)
                self.stats["custody_returned"] += len(back)

    # ================================================================ status (1 Hz)
    def _publish_status(self, dt: float) -> None:
        self._since_status += dt
        if self._since_status < self.cfg["zone_status_s"]:
            return
        self._since_status = 0.0
        now = self.clock.now()
        local = self.local_workers()
        free = [w for w in local if w.status.value == "AVAILABLE" and not w.active_task_id and w.worker_id not in self.awarded]
        tasks = self._cache
        self.send(Event.ZONE_STATUS, ZoneStatus(
            zone=self.zone, mode=self.mode, load=round(self.load_now, 4),
            pending_tasks=sum(t["state"] in ("AVAILABLE", "ADVERTISED", "BIDDING") for t in tasks),
            active_tasks=sum(t["state"] in ("RESERVED", "ACCEPTED", "IN_PROGRESS", "ON_HOLD") for t in tasks),
            workers_total=len(local), workers_available=len(free),
            loans_in=sum(w.home_zone != self.zone for w in local),
            active_signals=[s for s, _ in self.active_aisles.values()] + ([self.spike[0]] if self.spike else []),
            sim_time=now))
        self.send(Event.FORECAST_UPDATE, ForecastUpdate(
            zone=self.zone, load_now=round(self.load_now, 4), load_60s=round(self.load_60, 4),
            load_300s=round(self.load_300, 4), arrivals_per_min=round(self.arrivals.value, 4), idle_workers=len(free),
            sim_time=now))
