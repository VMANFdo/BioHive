"""BaseAgent: what every component (simulated worker, zone agent, backend...) inherits.

This is the "shared client library" from the plan. It does the same four jobs for everyone:

  send()    build a valid envelope and publish it
  listen()  subscribe to a topic pattern
  on()      register a handler for an event type
  receive   parse + validate, drop expired messages, drop duplicates, drop own messages,
            then call the handler with a typed payload

"""

from __future__ import annotations
from collections import Counter
from typing import Callable, Optional

from biohive_contracts import DuplicateFilter, Envelope, Event, make_envelope
from biohive_contracts.models import Base

from .bus import InMemoryBus
from .clock import SimClock

Handler = Callable[[Envelope, Base], None]

class BaseAgent:
    def __init__(self, name: str, bus: InMemoryBus, clock: SimClock):
        self.name = name
        self.bus = bus
        self.clock = clock
        self.stats: Counter = Counter()
        self._handlers: dict[Event, list[Handler]] = {}
        self._dedup = DuplicateFilter()

    def listen(self, pattern:str) -> None:
        self.bus.subscribe(pattern, self._on_wire)

    def on(self, event: Event, handler: Handler) -> None:
        self._handlers.setdefault(Event(event), []).append(handler)

    def send(self, event: Event, payload: Base, correlation_id: Optional[str] = None,zone: Optional[str] = None, ttl_s: Optional[str] = None ) -> Envelope:
        env  = make_envelope(event, self.name, payload, correlation_id, ttl_s, now=self.clock.now())
        self.bus.publish(env, zone)
        self.stats["sent"] += 1
        return env

    def _on_wire(self, topic:str, wire:str) -> None:
        try:
            env = Envelope.model_validate_json(wire)
        except Exception as exc:
            self.bus.errors.append((self.name, topic, repr(exc)))
            return
        if env.sender == self.name:
            return
        handlers = self._handlers.get(env.event)
        if not handlers:
            return
        if env.is_expired(self.clock.now()):
            self.stats["expired"]+=1
            return
        if self._dedup.seen(env):
            self.stats["duplicate"]+=1
            return
        payload = env.parsed()
        for handler in handlers:
            handler(env, payload)
    
    def tick(self, dt: float) -> None:
        """Called once per simulated step. Override."""

    



