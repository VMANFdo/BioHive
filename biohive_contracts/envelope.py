"""Message envelope v2 (spec §12.2): wraps every payload on the bus.

    env = make_envelope(Event.TASK_BID, "zone-agent-A", bid, sim_time=clock.now(),
                        correlation_id="ORD-1024", causation_id=adv_env.message_id)
    topic, qos, retain = route(env, zone="C")      # bids are addressed to the owner zone
    wire = env.model_dump_json()
    env2 = Envelope.model_validate_json(wire)
    bid2 = env2.parsed()                            # -> TaskBid

v2 changes: causation_id (the message that caused this one), sim_time and expires_at_sim
(expiry is decided on the SIM clock, rule 13), schema_version 2. The wall-clock `timestamp`
is kept only for latency measurement.
"""
from __future__ import annotations

import itertools
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .enums import Event
from .models import PAYLOAD_MODELS, Base
from . import topics

SCHEMA_VERSION = 2


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


_counter = itertools.count(1)


def new_message_id() -> str:
    return f"MSG-{uuid.uuid4().hex[:8]}-{next(_counter):06d}"


class Envelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message_id: str = Field(default_factory=new_message_id)
    correlation_id: Optional[str] = None   # order or task id: trace one order end to end
    causation_id: Optional[str] = None     # message_id of the message that caused this one
    event: Event
    sender: str
    sim_time: float = Field(ge=0)
    expires_at_sim: float
    timestamp: datetime = Field(default_factory=utcnow)   # wall clock, latency only
    schema_version: int = SCHEMA_VERSION
    payload: dict[str, Any]

    @model_validator(mode="after")
    def _check(self) -> "Envelope":
        PAYLOAD_MODELS[self.event].model_validate(self.payload)  # raises on mismatch
        if self.expires_at_sim <= self.sim_time:
            raise ValueError("expires_at_sim must be after sim_time")
        return self

    def parsed(self) -> Base:
        return PAYLOAD_MODELS[self.event].model_validate(self.payload)

    def is_expired(self, sim_now: float) -> bool:
        return sim_now >= self.expires_at_sim


def make_envelope(
    event: Event,
    sender: str,
    payload: Base,
    sim_time: float,
    correlation_id: Optional[str] = None,
    causation_id: Optional[str] = None,
    ttl_s: Optional[float] = None,
) -> Envelope:
    expected = PAYLOAD_MODELS[Event(event)]
    if not isinstance(payload, expected):
        raise TypeError(f"{event} needs {expected.__name__}, got {type(payload).__name__}")
    ttl = ttl_s if ttl_s is not None else topics.ttl_for(event)
    return Envelope(
        correlation_id=correlation_id,
        causation_id=causation_id,
        event=event,
        sender=sender,
        sim_time=sim_time,
        expires_at_sim=sim_time + ttl,
        payload=payload.model_dump(mode="json"),
    )


def route(env: Envelope, zone: Optional[str] = None) -> tuple[str, int, bool]:
    """(topic, qos, retain). Pass zone= for addressed events (advertisement, bid, confirm, decline)."""
    return (topics.topic_for(env.event, env.payload, zone),
            topics.qos_for(env.event), topics.retain_for(env.event))


class DuplicateFilter:
    """Small in-memory dedup cache. Call seen(env) in every subscriber."""

    def __init__(self, max_items: int = 20_000):
        self._seen: dict[str, None] = {}
        self._max = max_items

    def seen(self, env: Envelope) -> bool:
        if env.message_id in self._seen:
            return True
        self._seen[env.message_id] = None
        if len(self._seen) > self._max:
            self._seen.pop(next(iter(self._seen)))
        return False
