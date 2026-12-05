"""In-memory stand-in for the MQTT broker (Mosquitto).

It behaves like MQTT where it matters for testing the contract:
  * topic wildcards: '+' is one level, '#' is everything below
  * retained messages: ONE per topic, delivered to a new subscriber immediately
  * messages are serialised to JSON text and parsed again by the receiver, so a message
    that would not survive the wire fails here too
  * delivery is queued (a handler that publishes does not recurse into other handlers)

Later you can replace this class with a real MQTT client that has the same three methods:
publish(env), subscribe(pattern, callback), pump().
"""

from __future__ import annotations

from  collections import deque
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
    t: float            # simulated seconds since start
    topic: str
    qos: int
    retain: bool
    env: Envelope

class InMemoryBus:
    def __init__(self, clock: SimClock):
        self.clock = clock
        self._subs: list [tuple[str, Callable[[str, str], None]]] = []
        self._queue: deque = deque()
        self.retained: dict[str, str] = {}
        self.log: list[LogEntry] = []
        self.errors: list[tuple] = []      # messages that failed validation: should stay empty


    def subscribe(self, pattern: str, callback: Callable[[str, str], None]) -> None:
        self._subs.append((pattern, callback))
        for topic, wire in self.retained.items():      # new subscribers get retained state
            if topic_matches(pattern, topic):
                self._queue.append((topic, wire, callback))

    def publish(self, env: Envelope, zone: Optional[str] = None) -> None:
        topic , qos, retain = route(env, zone)
        wire = env.model_dump_json()
        self.log.append(LogEntry(self.clock.elapsed(), topic, qos, retain, env))
        if retain:
            self.retained[topic] = wire
        self._queue.append((topic, wire, None))      # None means broadcast to all matching subscribers

    def publish_raw(self, topic: str, wire: str) -> None:
        """Inject text exactly as a faulty client might send it (for negative tests)."""
        self._queue.append((topic, wire, None))  

    def pump(self, limit: int = 200_000) -> None:
        n = 0
        while self._queue:
            topic, wire, only = self._queue.popleft()
            targets = [only] if only else [cb for pat, cb in self._subs if topic_matches(pat, topic)] 
            for cb in targets:
                cb(topic, wire)
            n+=1
            if n >= limit:
                raise RuntimeError(f"pump() limit {limit} reached: probably a publish loop")
        return n

    def events(self, event: Event) -> list[LogEntry]:
        """Return all log entries for this event, in order."""
        return [e for e in self.log if e.env.event == event]

    def count(self, event: Event) -> int:
        """Return the number of log entries for this event."""
        return len(self.events(event))
    
