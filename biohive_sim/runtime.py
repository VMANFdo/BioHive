"""Agent Runtime (component 25): the base every agent in BIO-HIVE runs on.

One loop for everyone (spec §5/25):
    perceive   messages are queued in the INBOX as they arrive and drained at the start of tick();
               expired and duplicate messages are dropped; under back-pressure safety and ownership
               messages go first and telemetry is dropped (R1)
    predict    override predict()
    deliberate override decide(); check hard constraints BEFORE scoring
    commit     through the Ledger (CAS) and send()
    record     decision() writes a DECISION_RECORD (stored + published, QoS 0); outcome() fills in
               what actually happened later (R4)
    learn      override learn()

Also here: BeliefStore (value + time + source + confidence that falls with age; keys follow the
prefix convention in BELIEF_PREFIXES, R5), agent modes, heartbeats, snapshots of beliefs and local
queues for recovery (R3), and `alive` (False = crashed: the agent neither receives nor sends).
"""
from __future__ import annotations

import itertools
import json
import math
from collections import Counter
from dataclasses import dataclass
from typing import Any, Callable, Optional

from biohive_contracts import (
    AgentMode, AutonomyLevel, Config, DecisionType, DuplicateFilter, Envelope, Event, make_envelope, topics,
)
from biohive_contracts.models import (
    AgentHeartbeat, Base, BeliefUsed, DecisionRecord, OptionScore, RemovedOption,
)

from .bus import InMemoryBus
from .clock import SimClock

Handler = Callable[[Envelope, Base], None]

# ---------------------------------------------------------------- belief key convention (R5)
# Every belief key starts with one of these prefixes. Decision records list the keys they used.
BELIEF_PREFIXES: dict[str, str] = {
    "worker:": "worker:<id> -> status of a resource (WORKER_STATUS)",
    "field:": "field:<aisle> -> own pressure-field value (06)",
    "zone:": "zone:load -> own zone load now; zone:<key> other own-zone facts",
    "forecast:": "forecast:<zone> -> a neighbour's FORECAST_UPDATE (dict)",
    "hb:": "hb:<agent> -> sim time of that agent's last heartbeat",
    "signal:": "signal:<aisle> -> a neighbour's active signal (dict with expires_sim)",
    "stock:": "stock:<sku>@<location> -> available units of own stock (06 S4)",
    "param:": "param:<key> -> a parameter chosen online (bandit, 10.2)",
}

# Messages processed first when the inbox is past inbox_high_water (spec 25: safety and ownership).
PRIORITY_EVENTS = frozenset({
    Event.SAFETY_STOP, Event.SAFETY_CLEAR, Event.AWARD, Event.CONFIRM, Event.DECLINE, Event.TASK_PROGRESS,
    Event.LEASE_EXPIRED, Event.LEASE_RENEWED,
})
# Latest-value-wins state: under back-pressure only the newest message per topic is kept.
COALESCE_EVENTS = frozenset({Event.WORKER_STATUS, Event.ZONE_STATUS, Event.FORECAST_UPDATE})


@dataclass
class Belief:
    value: Any
    t: float
    source: str = ""
    half_life_s: float = 15.0

    def age(self, now: float) -> float:
        return max(0.0, now - self.t)

    def confidence(self, now: float) -> float:
        return math.exp(-math.log(2) * self.age(now) / self.half_life_s)


class BeliefStore:
    """What an agent believes about the world. Old beliefs lose confidence."""

    def __init__(self, clock: SimClock, strict: bool = True):
        self.clock = clock
        self.strict = strict
        self._b: dict[str, Belief] = {}

    @staticmethod
    def check_key(key: str) -> None:
        if not any(key.startswith(p) for p in BELIEF_PREFIXES):
            raise ValueError(f"belief key {key!r} does not follow the prefix convention {sorted(BELIEF_PREFIXES)}")

    def set(self, key: str, value: Any, source: str = "", t: Optional[float] = None, half_life_s: float = 15.0) -> None:
        if self.strict:
            self.check_key(key)
        self._b[key] = Belief(value, self.clock.now() if t is None else t, source, half_life_s)

    def get(self, key: str, default: Any = None, min_confidence: float = 0.0) -> Any:
        b = self._b.get(key)
        if b is None or b.confidence(self.clock.now()) < min_confidence:
            return default
        return b.value

    def get_safe(self, key: str, safe_default: Any, min_confidence: float) -> Any:
        """Safety-relevant facts: below min_confidence the SAFE value is returned (spec 25),
        e.g. "aisle congested" or "worker unavailable"."""
        return self.get(key, safe_default, min_confidence)

    def belief(self, key: str) -> Optional[Belief]:
        return self._b.get(key)

    def used(self, key: str) -> BeliefUsed:
        b = self._b[key]
        now = self.clock.now()
        v = b.value
        if not (isinstance(v, (int, float, str, bool, dict)) or v is None):
            v = str(v)
        return BeliefUsed(key=key, value=v, age_s=round(b.age(now), 3), confidence=round(b.confidence(now), 3))

    def keys(self, prefix: str = "") -> list[str]:
        return [k for k in self._b if k.startswith(prefix)]

    def drop(self, key: str) -> None:
        self._b.pop(key, None)

    def clear(self) -> None:
        self._b.clear()

    # snapshots (R3)
    def dump(self) -> dict:
        return {k: {"value": b.value, "t": b.t, "source": b.source, "half_life_s": b.half_life_s}
                for k, b in sorted(self._b.items())}

    def load(self, data: dict) -> None:
        for k, d in data.items():
            self._b[k] = Belief(d["value"], d["t"], d.get("source", ""), d.get("half_life_s", 15.0))


class Agent:
    _ids = itertools.count(1)

    def __init__(self, name: str, bus: InMemoryBus, clock: SimClock, cfg: Config,
                 decision_sink: Optional[Callable[[DecisionRecord], None]] = None):
        self.name, self.bus, self.clock, self.cfg = name, bus, clock, cfg
        self.stats: Counter = Counter()
        self.beliefs = BeliefStore(clock)
        self.mode = AgentMode.NORMAL
        self.alive = True
        self.decisions: list[DecisionRecord] = []
        self.outcomes: dict[str, dict] = {}            # decision_id -> outcome (R4)
        self._handlers: dict[Event, list[Handler]] = {}
        self._dedup = DuplicateFilter()
        self._decision_sink = decision_sink
        self._since_hb = math.inf
        self._dec_n = itertools.count(1)
        self.inbox: list[tuple[str, Envelope]] = []     # (topic, envelope), drained at the start of tick (R1)
        self.snapshot_db = None                          # a Db to write agent_snapshots into (R3); None = off
        self._since_snapshot = 0.0

    # ------------------------------------------------------------ messaging
    def listen(self, pattern: str) -> None:
        self.bus.subscribe(pattern, self._on_wire, owner=self.name)

    def on(self, event: Event, handler: Handler) -> None:
        self._handlers.setdefault(Event(event), []).append(handler)

    def send(self, event: Event, payload: Base, correlation_id: Optional[str] = None, zone: Optional[str] = None,
             causation_id: Optional[str] = None, ttl_s: Optional[float] = None) -> Optional[Envelope]:
        if not self.alive:
            return None
        env = make_envelope(event, self.name, payload, sim_time=self.clock.now(), correlation_id=correlation_id,
                            causation_id=causation_id, ttl_s=ttl_s)
        self.bus.publish(env, zone)
        self.stats["sent"] += 1
        return env

    def _on_wire(self, topic: str, wire: str) -> None:
        """Called by the bus. Parse, keep only what a handler wants, and QUEUE it (handled in tick)."""
        if not self.alive:
            self.stats["missed_while_down"] += 1
            return
        try:
            env = Envelope.model_validate_json(wire)
        except Exception as exc:  # contract violation: record, never crash the agent
            self.bus.errors.append((self.name, topic, repr(exc)))
            return
        if env.sender == self.name or env.event not in self._handlers:
            return
        self.inbox.append((topic, env))
        self.stats["inbox_peak"] = max(self.stats["inbox_peak"], len(self.inbox))

    def drain_inbox(self) -> int:
        """Perceive: handle every queued message. Past inbox_high_water, safety and ownership messages
        are handled first, telemetry (QoS 0) is dropped and latest-value state is coalesced (R1)."""
        if not self.inbox:
            return 0
        batch, self.inbox = self.inbox, []
        if len(batch) > self.cfg["inbox_high_water"]:
            self.stats["backpressure_ticks"] += 1
            first, rest, latest = [], [], {}
            for topic, env in batch:
                if env.event in PRIORITY_EVENTS:
                    first.append((topic, env))
                elif topics.qos_for(env.event) == 0:
                    self.stats["dropped_backpressure"] += 1
                elif env.event in COALESCE_EVENTS:
                    if topic in latest:
                        self.stats["coalesced_backpressure"] += 1
                    latest[topic] = (topic, env)
                else:
                    rest.append((topic, env))
            batch = first + rest + list(latest.values())
        n = 0
        for topic, env in batch:
            if not self.alive:
                break
            self._handle(env)
            n += 1
        return n

    def _handle(self, env: Envelope) -> None:
        if env.is_expired(self.clock.now()):
            self.stats["expired"] += 1
            return
        if self._dedup.seen(env):
            self.stats["duplicate"] += 1
            return
        payload = env.parsed()
        for h in self._handlers.get(env.event, ()):
            h(env, payload)
        self.stats["handled"] += 1

    # ------------------------------------------------------------ decisions (spec 10.4)
    def decision(self, type: DecisionType, subject: str, chosen: Optional[str], reason: str,
                 options: Optional[list[OptionScore]] = None, removed: Optional[list[RemovedOption]] = None,
                 beliefs: Optional[list[str]] = None, level: AutonomyLevel = AutonomyLevel.L0,
                 predicted_finish: Optional[float] = None) -> DecisionRecord:
        rec = DecisionRecord(
            decision_id=f"DEC-{self.name}-{next(self._dec_n):06d}", agent=self.name, sim_time=self.clock.now(),
            type=type, subject=subject, level=level, chosen=chosen, reason=reason, options=options or [],
            removed=removed or [], beliefs_used=[self.beliefs.used(k) for k in (beliefs or []) if self.beliefs.belief(k)],
            predicted_finish_sim=predicted_finish)
        self.decisions.append(rec)
        if self._decision_sink:
            self._decision_sink(rec)
        self.send(Event.DECISION_RECORD, rec, correlation_id=subject)
        return rec

    def outcome(self, decision_id: str, **fields: Any) -> None:
        """Record what actually happened after a decision (R4): bids received, signal duration ..."""
        self.outcomes.setdefault(decision_id, {}).update(fields)
        sink = getattr(self._decision_sink, "record_outcome", None)
        if sink:
            sink(decision_id, self.outcomes[decision_id])

    # ------------------------------------------------------------ lifecycle
    def set_mode(self, mode: AgentMode, reason: str) -> None:
        if mode != self.mode:
            self.on_mode_change(self.mode, mode, reason)
            self.mode = mode

    def on_mode_change(self, old: AgentMode, new: AgentMode, reason: str) -> None:
        """Override to publish ZONE_MODE_CHANGED etc."""

    def heartbeat(self, zone: Optional[str] = None, queue_depth: int = 0) -> None:
        self.send(Event.AGENT_HEARTBEAT, AgentHeartbeat(agent_id=self.name, zone=zone, mode=self.mode,
                                                         queue_depth=queue_depth, sim_time=self.clock.now()))

    def tick(self, dt: float) -> None:
        if not self.alive:
            return
        self.drain_inbox()
        if not self.alive:
            return
        self._since_hb += dt
        if self._since_hb >= self.cfg["heartbeat_s"]:
            self._since_hb = 0.0
            self.on_heartbeat()
        self.step(dt)
        self._since_snapshot += dt
        if self.snapshot_db is not None and self._since_snapshot >= self.cfg["snapshot_s"]:
            self._since_snapshot = 0.0
            self.save_snapshot()

    def on_heartbeat(self) -> None:
        self.heartbeat()

    def step(self, dt: float) -> None:
        """Override: predict -> decide -> commit -> learn for one tick."""

    def crash(self) -> None:
        """The process dies: no messages in or out, the inbox is lost, volatile state is lost."""
        self.alive = False
        self.inbox.clear()
        self.on_crash()

    def on_crash(self) -> None:
        """Override: forget volatile state (simulates a process restart)."""

    def recover(self) -> None:
        self.alive = True
        self._since_hb = math.inf
        snap = self.load_snapshot()
        if snap is not None:
            self.restore_snapshot(snap)
        self.on_recover()

    def on_recover(self) -> None:
        """Override: resynchronise from the ledger (database wins)."""

    # ------------------------------------------------------------ snapshots (R3)
    def snapshot_queues(self) -> dict:
        """Override: the local queues worth keeping (JSON-serialisable)."""
        return {}

    def restore_queues(self, queues: dict) -> None:
        """Override: put local queues back from a snapshot (then reconcile with the ledger)."""

    def snapshot_writable(self) -> bool:
        return self.snapshot_db is not None

    def save_snapshot(self) -> None:
        if not self.snapshot_writable():
            return
        beliefs = json.dumps(self.beliefs.dump(), default=str)
        queues = json.dumps(self.snapshot_queues(), default=str)
        now = self.clock.now()
        if self.snapshot_db.rowcount("UPDATE agent_snapshots SET beliefs = ?, queues = ? WHERE agent_id = ? AND sim_time = ?",
                                     (beliefs, queues, self.name, now)) == 0:
            self.snapshot_db.execute("INSERT INTO agent_snapshots VALUES (?,?,?,?)", (self.name, now, beliefs, queues))
        # keep the two newest snapshots per agent: recovery needs only the latest, the table stays small
        self.snapshot_db.execute("DELETE FROM agent_snapshots WHERE agent_id = ? AND sim_time < ?",
                                 (self.name, now - 1.5 * self.cfg["snapshot_s"]))
        self.stats["snapshots"] += 1

    def load_snapshot(self) -> Optional[dict]:
        if not self.snapshot_writable():
            return None
        row = self.snapshot_db.one("SELECT sim_time, beliefs, queues FROM agent_snapshots WHERE agent_id = ? "
                                   "ORDER BY sim_time DESC LIMIT 1", (self.name,))
        if row is None:
            return None
        return {"sim_time": row["sim_time"], "beliefs": json.loads(row["beliefs"]), "queues": json.loads(row["queues"])}

    def restore_snapshot(self, snap: dict) -> None:
        self.beliefs.load(snap["beliefs"])
        self.restore_queues(snap["queues"])
        self.stats["snapshot_restored"] += 1
