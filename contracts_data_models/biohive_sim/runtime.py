"""Agent Runtime (component 25): the base every agent in BIO-HIVE runs on.

One loop for everyone (spec §5/25):
    perceive   messages arrive through handlers registered with on(); expired and duplicate
               messages are dropped before the handler runs
    predict    override predict()
    deliberate override decide(); check hard constraints BEFORE scoring
    commit     through the Ledger (CAS) and send()
    record     decision() writes a DECISION_RECORD (stored + published, QoS 0)
    learn      override learn()

Also here: BeliefStore (value + time + source + confidence that falls with age), agent modes,
heartbeats, and `alive` (False = crashed: the agent neither receives nor sends).
"""
from __future__ import annotations

import itertools
import math
from collections import Counter
from dataclasses import dataclass
from typing import Any, Callable, Optional

from biohive_contracts import (
    AgentMode, AutonomyLevel, Config, DecisionType, DuplicateFilter, Envelope, Event, make_envelope,
)
from biohive_contracts.models import (
    AgentHeartbeat, Base, BeliefUsed, DecisionRecord, OptionScore, RemovedOption,
)

from .bus import InMemoryBus
from .clock import SimClock

Handler = Callable[[Envelope, Base], None]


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

    def __init__(self, clock: SimClock):
        self.clock = clock
        self._b: dict[str, Belief] = {}

    def set(self, key: str, value: Any, source: str = "", t: Optional[float] = None, half_life_s: float = 15.0) -> None:
        self._b[key] = Belief(value, self.clock.now() if t is None else t, source, half_life_s)

    def get(self, key: str, default: Any = None, min_confidence: float = 0.0) -> Any:
        b = self._b.get(key)
        if b is None or b.confidence(self.clock.now()) < min_confidence:
            return default
        return b.value

    def belief(self, key: str) -> Optional[Belief]:
        return self._b.get(key)

    def used(self, key: str) -> BeliefUsed:
        b = self._b[key]
        now = self.clock.now()
        v = b.value if isinstance(b.value, (int, float, str, bool)) or b.value is None else str(b.value)
        return BeliefUsed(key=key, value=v, age_s=round(b.age(now), 3), confidence=round(b.confidence(now), 3))

    def keys(self, prefix: str = "") -> list[str]:
        return [k for k in self._b if k.startswith(prefix)]

    def drop(self, key: str) -> None:
        self._b.pop(key, None)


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
        self._handlers: dict[Event, list[Handler]] = {}
        self._dedup = DuplicateFilter()
        self._decision_sink = decision_sink
        self._since_hb = math.inf
        self._dec_n = itertools.count(1)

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
        if not self.alive:
            self.stats["missed_while_down"] += 1
            return
        try:
            env = Envelope.model_validate_json(wire)
        except Exception as exc:  # contract violation: record, never crash the agent
            self.bus.errors.append((self.name, topic, repr(exc)))
            return
        if env.sender == self.name:
            return
        handlers = self._handlers.get(env.event)
        if not handlers:
            return
        if env.is_expired(self.clock.now()):
            self.stats["expired"] += 1
            return
        if self._dedup.seen(env):
            self.stats["duplicate"] += 1
            return
        payload = env.parsed()
        for h in handlers:
            h(env, payload)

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
        self._since_hb += dt
        if self._since_hb >= self.cfg["heartbeat_s"]:
            self._since_hb = 0.0
            self.on_heartbeat()
        self.step(dt)

    def on_heartbeat(self) -> None:
        self.heartbeat()

    def step(self, dt: float) -> None:
        """Override: predict -> decide -> commit -> learn for one tick."""

    def crash(self) -> None:
        self.alive = False

    def recover(self) -> None:
        self.alive = True
        self._since_hb = math.inf
        self.on_recover()

    def on_recover(self) -> None:
        """Override: resynchronise from the ledger (database wins)."""
