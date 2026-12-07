"""In-memory message bus for mode A (stand-in for Mosquitto / MQTT 5).

Behaves like MQTT where it matters for the contract:
  * topic wildcards: '+' one level, '#' everything below
  * retained messages: one per topic, delivered to new subscribers, and DROPPED when their
    envelope has expired (MQTT 5 message-expiry-interval; fixes review finding M3)
  * clear_retained(topic) = publishing an empty retained payload
  * every message is serialised to JSON and parsed by the receiver
  * delivery is queued, so a handler that publishes does not recurse

v2 adds fault injection, all seeded so runs are repeatable:
  * delay_s        messages are delivered this many sim seconds later
  * loss           probability a QoS 1 message is lost (QoS 0 too); 0 by default
  * partition      set of zone pairs that cannot talk (topic zone vs sender zone)
"""
from __future__ import annotations

import heapq
import itertools
import random
from dataclasses import dataclass
from typing import Callable, Optional

from biohive_contracts import Envelope, Event, route

from .clock import SimClock


def topic_matches(pattern: str, topic: str) -> bool:
    p, t = pattern.split("/"), topic.split("/")
    for i, seg in enumerate(p):
        if seg == "#":
            return True
        if i >= len(t) or (seg != "+" and seg != t[i]):
            return False
    return len(p) == len(t)


@dataclass
class LogEntry:
    t: float
    topic: str
    qos: int
    retain: bool
    env: Envelope
    dropped: bool = False


def _zone_of_sender(sender: str) -> Optional[str]:
    return sender.rsplit("-", 1)[-1] if sender.startswith("zone-agent-") else None


def _zone_of_topic(topic: str) -> Optional[str]:
    parts = topic.split("/")
    return parts[2] if len(parts) > 2 and parts[1] == "zones" else None


class InMemoryBus:
    def __init__(self, clock: SimClock, seed: int = 0, delay_s: float = 0.0, loss: float = 0.0):
        self.clock = clock
        self.rng = random.Random(seed)
        self.delay_s = delay_s
        self.loss = loss
        self.partition: set[frozenset] = set()
        self.down = False                                   # whole bus down
        self._subs: list[tuple[str, Callable[[str, str], None], str]] = []
        self._queue: list = []                              # heap of (due, seq, topic, wire, only)
        self._seq = itertools.count()
        self.retained: dict[str, tuple[str, float]] = {}    # topic -> (wire, expires_at_sim)
        self.log: list[LogEntry] = []
        self.errors: list[tuple] = []

    # ------------------------------------------------------------ api
    def subscribe(self, pattern: str, callback: Callable[[str, str], None], owner: str = "") -> None:
        self._subs.append((pattern, callback, owner))
        now = self.clock.now()
        for topic, (wire, exp) in list(self.retained.items()):
            if exp <= now:
                del self.retained[topic]
                continue
            if topic_matches(pattern, topic):
                heapq.heappush(self._queue, (now, next(self._seq), topic, wire, callback))

    def unsubscribe_owner(self, owner: str) -> None:
        self._subs = [s for s in self._subs if s[2] != owner]

    def publish(self, env: Envelope, zone: Optional[str] = None) -> None:
        topic, qos, retain = route(env, zone)
        wire = env.model_dump_json()
        dropped = self.down or self._lost(env, topic)
        self.log.append(LogEntry(self.clock.now(), topic, qos, retain, env, dropped))
        if dropped:
            return
        if retain:
            self.retained[topic] = (wire, env.expires_at_sim)
        heapq.heappush(self._queue, (self.clock.now() + self.delay_s, next(self._seq), topic, wire, None))

    def clear_retained(self, topic: str) -> None:
        self.retained.pop(topic, None)

    def publish_raw(self, topic: str, wire: str) -> None:
        """Inject text exactly as a faulty client might send it (negative tests)."""
        heapq.heappush(self._queue, (self.clock.now(), next(self._seq), topic, wire, None))

    def pump(self, limit: int = 500_000) -> int:
        """Deliver every message that is due by now."""
        n, now = 0, self.clock.now()
        while self._queue and self._queue[0][0] <= now:
            _, _, topic, wire, only = heapq.heappop(self._queue)
            targets = [only] if only else [cb for pat, cb, _ in list(self._subs) if topic_matches(pat, topic)]
            for cb in targets:
                cb(topic, wire)
            n += 1
            if n >= limit:
                raise RuntimeError(f"pump() limit {limit} reached: probably a publish loop")
        return n

    # ------------------------------------------------------------ faults
    def _lost(self, env: Envelope, topic: str) -> bool:
        a, b = _zone_of_sender(env.sender), _zone_of_topic(topic)
        if a and b and a != b and frozenset((a, b)) in self.partition:
            return True
        return self.loss > 0 and env.event not in (Event.SIM_COMMAND,) and self.rng.random() < self.loss

    def set_partition(self, a: str, b: str, on: bool = True) -> None:
        (self.partition.add if on else self.partition.discard)(frozenset((a, b)))

    # ------------------------------------------------------------ queries
    def events(self, event: Event, delivered_only: bool = True) -> list[LogEntry]:
        return [e for e in self.log if e.env.event == event and not (delivered_only and e.dropped)]

    def count(self, event: Event) -> int:
        return len(self.events(event))
