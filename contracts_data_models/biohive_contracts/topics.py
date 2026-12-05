"""MQTT topic tree, QoS and retain rules.

Tree (v1.1: worker and signal topics carry a key so each one can be retained separately):

biohive/
  global/{orders,priorities,system_status,config}
  zones/<Z>/{status,tasks,assistance,inventory}
  zones/<Z>/signals/<key>        key = aisle, resource id, sku or "zone"
  workers/<worker_id>/{status,location}
  tasks/{advertisements,bids,assignments,completion}
  movement/{routes,congestion,alerts}
  safety/<key>                   key = scope and target, e.g. AISLE-C-04 (retained per key)
  agents/{heartbeat,register}
  sim/

Why keys: MQTT keeps ONE retained message per topic. If all workers published to
biohive/workers/status, a restarted agent would only see the last worker. With
biohive/workers/W7/status it sees the latest status of every worker.
"""
from .enums import Event, ZoneId


def _t(*parts: str) -> str:
    return "/".join(("biohive", *parts))


# ---- fixed topics -------------------------------------------------------
GLOBAL_ORDERS = _t("global", "orders")
GLOBAL_PRIORITIES = _t("global", "priorities")
GLOBAL_SYSTEM_STATUS = _t("global", "system_status")
GLOBAL_CONFIG = _t("global", "config")

TASKS_ADVERTISEMENTS = _t("tasks", "advertisements")
TASKS_BIDS = _t("tasks", "bids")
TASKS_ASSIGNMENTS = _t("tasks", "assignments")
TASKS_COMPLETION = _t("tasks", "completion")

MOVEMENT_ROUTES = _t("movement", "routes")
MOVEMENT_CONGESTION = _t("movement", "congestion")
MOVEMENT_ALERTS = _t("movement", "alerts")

AGENTS_HEARTBEAT = _t("agents", "heartbeat")
AGENTS_REGISTER = _t("agents", "register")
SIM = _t("sim")


# ---- keyed topics -------------------------------------------------------
def worker_status(worker_id: str) -> str:
    return _t("workers", worker_id, "status")


def worker_location(worker_id: str) -> str:
    return _t("workers", worker_id, "location")


def safety(key: str) -> str:
    return _t("safety", key)


def zone_status(zone: ZoneId | str) -> str:
    return _t("zones", str(zone), "status")


def zone_tasks(zone: ZoneId | str) -> str:
    return _t("zones", str(zone), "tasks")


def zone_signals(zone: ZoneId | str, key: str) -> str:
    return _t("zones", str(zone), "signals", key)


def zone_assistance(zone: ZoneId | str) -> str:
    return _t("zones", str(zone), "assistance")


def zone_inventory(zone: ZoneId | str) -> str:
    return _t("zones", str(zone), "inventory")


# Wildcard subscriptions
ALL_WORKER_STATUS = _t("workers", "+", "status")
ALL_WORKER_LOCATION = _t("workers", "+", "location")
ALL_ZONE_STATUS = _t("zones", "+", "status")
ALL_ZONE_SIGNALS = _t("zones", "+", "signals", "+")
ALL_ZONE_ASSISTANCE = _t("zones", "+", "assistance")
ALL_SAFETY = _t("safety", "+")
EVERYTHING = _t("#")

WORKER_EVENTS = {Event.WORKER_STATUS, Event.WORKER_OFFLINE, Event.WORKER_LOCATION}
SIGNAL_EVENTS = {
    Event.CONGESTION, Event.CONGESTION_CLEARED, Event.WORKLOAD_SPIKE,
    Event.LOW_STOCK, Event.EQUIPMENT_FAILURE,
}

SAFETY_EVENTS = {Event.SAFETY_STOP, Event.SAFETY_CLEAR}

_ZONE_EVENTS = {
    Event.ZONE_STATUS: zone_status,
    Event.ASSISTANCE_REQUEST: zone_assistance,
    Event.ASSISTANCE_OFFER: zone_assistance,
    Event.INVENTORY_ALERT: zone_inventory,
}

_FIXED_EVENTS = {
    Event.ORDER_RECEIVED: GLOBAL_ORDERS,
    Event.ORDER_ACCEPTED: GLOBAL_ORDERS,
    Event.ORDER_REJECTED: GLOBAL_ORDERS,
    Event.ORDER_CANCELLED: GLOBAL_ORDERS,
    Event.ORDER_PLAN: GLOBAL_ORDERS,
    Event.FULFILMENT_PROGRESS: GLOBAL_ORDERS,
    Event.FULFILMENT_COMPLETE: GLOBAL_ORDERS,
    Event.TASK_CREATED: TASKS_ASSIGNMENTS,
    Event.TASK_ADVERTISEMENT: TASKS_ADVERTISEMENTS,
    Event.TASK_BID: TASKS_BIDS,
    Event.TASK_RESERVED: TASKS_ASSIGNMENTS,
    Event.TASK_ACCEPTED: TASKS_ASSIGNMENTS,
    Event.TASK_STATUS: TASKS_COMPLETION,
    Event.TASK_COMPLETED: TASKS_COMPLETION,
    Event.TASK_FAILED: TASKS_COMPLETION,
    Event.TASK_CANCELLED: TASKS_COMPLETION,
    Event.AGENT_HEARTBEAT: AGENTS_HEARTBEAT,
    Event.ROUTE_UPDATE: MOVEMENT_ROUTES,
    Event.MOVEMENT_INTENT: MOVEMENT_ROUTES,
    Event.MOVEMENT_ALERT: MOVEMENT_ALERTS,
    Event.INVENTORY_RESERVED: GLOBAL_ORDERS,
    Event.INVENTORY_RELEASED: GLOBAL_ORDERS,
    Event.INVENTORY_PICKED: GLOBAL_ORDERS,
    Event.CONFIG_UPDATED: GLOBAL_CONFIG,
    Event.SYSTEM_STATUS: GLOBAL_SYSTEM_STATUS,
    Event.SIM_COMMAND: SIM,
}


def key_for(event: Event | str, payload: dict) -> str | None:
    """The topic key an event needs, read from its payload (None if it needs none)."""
    event = Event(event)
    if event in WORKER_EVENTS:
        return payload["worker_id"]
    if event in SIGNAL_EVENTS:
        return payload.get("aisle") or payload.get("resource_id") or payload.get("sku") or "zone"
    if event in SAFETY_EVENTS:
        return f"{payload['scope']}-{payload.get('target') or 'all'}"
    return None


def topic_for(event: Event | str, zone: ZoneId | str | None = None, key: str | None = None) -> str:
    """Return the topic an event must be published on.

    Worker events need key=worker_id. Signal events need zone= and key=
    (envelope.route() fills both in from the payload for you).
    """
    event = Event(event)
    if event in WORKER_EVENTS:
        if key is None:
            raise ValueError(f"{event} needs key=<worker_id>")
        return worker_location(key) if event == Event.WORKER_LOCATION else worker_status(key)
    if event in SAFETY_EVENTS:
        if key is None:
            raise ValueError(f"{event} needs key=<scope>-<target>")
        return safety(key)
    if event in SIGNAL_EVENTS:
        if zone is None or key is None:
            raise ValueError(f"{event} needs zone= and key= (aisle, resource id, sku or 'zone')")
        return zone_signals(zone, key)
    if event in _ZONE_EVENTS:
        if zone is None:
            raise ValueError(f"{event} is zone-scoped: pass zone=")
        return _ZONE_EVENTS[event](zone)
    return _FIXED_EVENTS[event]


# QoS: 0 = telemetry (loss is fine), 1 = at least once (handlers are idempotent),
# 2 = exactly once (reservations and completions).
QOS = {
    Event.WORKER_LOCATION: 0,
    Event.MOVEMENT_INTENT: 0,
    Event.AGENT_HEARTBEAT: 0,
    Event.TASK_RESERVED: 2,
    Event.TASK_ACCEPTED: 2,
    Event.TASK_COMPLETED: 2,
    Event.TASK_FAILED: 2,
    Event.SAFETY_STOP: 2,
    Event.SAFETY_CLEAR: 2,
}
DEFAULT_QOS = 1


def qos_for(event: Event | str) -> int:
    return QOS.get(Event(event), DEFAULT_QOS)


# Retained messages let a restarted agent see current state immediately.
# A *_CLEARED / OFFLINE event is retained too: it REPLACES the earlier retained
# message on the same keyed topic, so the retained value is always the latest state.
RETAINED = {
    Event.ZONE_STATUS,
    Event.WORKER_STATUS,
    Event.WORKER_OFFLINE,
    Event.SYSTEM_STATUS,
    Event.CONGESTION,
    Event.CONGESTION_CLEARED,
    Event.WORKLOAD_SPIKE,
    Event.EQUIPMENT_FAILURE,
    Event.CONFIG_UPDATED,
    Event.SAFETY_STOP,
    Event.SAFETY_CLEAR,
}


def retain_for(event: Event | str) -> bool:
    return Event(event) in RETAINED


# Records of something that happened, and the active safety state, must survive a slow or
# reconnecting receiver, so they effectively do not expire.
DURABLE_TTL_S = 7 * 24 * 3600
SAFETY_TTL_S = 10 * 365 * 24 * 3600     # a stop stays in force until it is cleared

# Default message time-to-live in seconds (envelope.expires_at = timestamp + TTL).
TTL_SECONDS = {
    Event.WORKER_LOCATION: 5,
    Event.MOVEMENT_INTENT: 5,
    Event.AGENT_HEARTBEAT: 15,
    Event.TASK_ADVERTISEMENT: 30,
    Event.TASK_BID: 10,
    Event.TASK_RESERVED: 30,
    Event.CONGESTION: 60,
    Event.WORKLOAD_SPIKE: 60,
    Event.WORKER_STATUS: 15,
    Event.ZONE_STATUS: 15,
    Event.TASK_COMPLETED: DURABLE_TTL_S,
    Event.TASK_FAILED: DURABLE_TTL_S,
    Event.TASK_CANCELLED: DURABLE_TTL_S,
    Event.INVENTORY_PICKED: DURABLE_TTL_S,
    Event.INVENTORY_RELEASED: DURABLE_TTL_S,
    Event.SAFETY_STOP: SAFETY_TTL_S,
    Event.SAFETY_CLEAR: SAFETY_TTL_S,
}
DEFAULT_TTL_S = 30


def ttl_for(event: Event | str) -> int:
    return TTL_SECONDS.get(Event(event), DEFAULT_TTL_S)
