"""Message envelope: wraps every payload sent over MQTT.

    env = make_envelope(Event.TASK_BID, "zone-agent-A", bid, correlation_id="ORD-1024")
    topic, qos, retain = route(env, zone="C")
    wire = env.model_dump_json()
    ...
    env2 = Envelope.model_validate_json(wire)
    bid2 = env2.parsed()          # -> TaskBid instance
"""
from __future__ import annotations

import itertools
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .enums import Event
from .models import PAYLOAD_MODELS, Base
from . import topics

SCHEMA_VERSION = 1


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


_counter = itertools.count(1)


def new_message_id() -> str:
    """Unique and sortable per process: MSG-<8 hex of uuid>-<counter>."""
    return f"MSG-{uuid.uuid4().hex[:8]}-{next(_counter):06d}"


class Envelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message_id: str = Field(default_factory=new_message_id)
    correlation_id: Optional[str] = None   # order id / task id so one order can be traced end to end
    event: Event
    sender: str                            # "zone-agent-C", "global-coordinator", "simulator", ...
    timestamp: datetime = Field(default_factory=utcnow)
    expires_at: datetime
    schema_version: int = SCHEMA_VERSION
    payload: dict[str, Any]

    @model_validator(mode="after")
    def _payload_matches_event(self) -> "Envelope":
        PAYLOAD_MODELS[self.event].model_validate(self.payload)  # raises on mismatch
        if self.expires_at <= self.timestamp:
            raise ValueError("expires_at must be after timestamp")
        return self

    def parsed(self) -> Base:
        """Return the payload as its typed model."""
        return PAYLOAD_MODELS[self.event].model_validate(self.payload)

    def is_expired(self, now: Optional[datetime] = None) -> bool:
        return (now or utcnow()) >= self.expires_at


def make_envelope(
    event: Event,
    sender: str,
    payload: Base,
    correlation_id: Optional[str] = None,
    ttl_s: Optional[int] = None,
    now: Optional[datetime] = None,
) -> Envelope:
    
    expected = PAYLOAD_MODELS[event]
    if not isinstance(payload, expected):
        raise TypeError(f"{event} needs {expected.__name__}, got {type(payload).__name__}")
    ts = now or utcnow()
    ttl = ttl_s if ttl_s is not None else topics.ttl_for(event)
    return Envelope(
        correlation_id=correlation_id,
        event=event,
        sender=sender,
        timestamp=ts,
        expires_at=ts + timedelta(seconds=ttl),
        payload=payload.model_dump(mode="json"),
    )


def route(env: Envelope, zone: Optional[str] = None) -> tuple[str, int, bool]:
    """(topic, qos, retain) for publishing this envelope.

    Zone and topic key are read from the payload. Pass zone= only when the topic zone
    differs from the payload (ASSISTANCE_OFFER goes to the REQUESTING zone's topic).
    """
    zone = zone or env.payload.get("zone")
    key = topics.key_for(env.event, env.payload)
    return topics.topic_for(env.event, zone, key), topics.qos_for(env.event), topics.retain_for(env.event)


class DuplicateFilter:
    """Tiny in-memory dedup cache. Call seen(env) in every subscriber."""

    def __init__(self, max_items: int = 10_000):
        self._seen: dict[str, None] = {}
        self._max = max_items

    def seen(self, env: Envelope) -> bool:
        if env.message_id in self._seen:
            return True
        self._seen[env.message_id] = None
        if len(self._seen) > self._max:
            self._seen.pop(next(iter(self._seen)))
        return False
