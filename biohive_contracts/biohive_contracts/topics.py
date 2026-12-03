"""MQTT topic tree, QoS and retain rules.

Tree (matches the plan, plus topics for the added components):

biohive/
  global/{orders,priorities,system_status,config}
  zones/<Z>/{status,tasks,signals,assistance,inventory}
  workers/{status,location}
  tasks/{advertisements,bids,assignments,completion}
  movement/{routes,congestion,alerts}
  safety/
  agents/{heartbeat,register}
  sim/
"""
from .enums import Event, ZoneId

ROOT = "biohive"


def _t(*parts: str) -> str:
    return "/".join((ROOT, *parts))


# ---- fixed topics -------------------------------------------------------
GLOBAL_ORDERS = _t("global", "orders")
GLOBAL_PRIORITIES = _t("global", "priorities")
GLOBAL_SYSTEM_STATUS = _t("global", "system_status")
GLOBAL_CONFIG = _t("global", "config")

WORKERS_STATUS = _t("workers", "status")
WORKERS_LOCATION = _t("workers", "location")

TASKS_ADVERTISEMENTS = _t("tasks", "advertisements")
TASKS_BIDS = _t("tasks", "bids")
TASKS_ASSIGNMENTS = _t("tasks", "assignments")
TASKS_COMPLETION = _t("tasks", "completion")

MOVEMENT_ROUTES = _t("movement", "routes")
MOVEMENT_CONGESTION = _t("movement", "congestion")
MOVEMENT_ALERTS = _t("movement", "alerts")

SAFETY = _t("safety")
AGENTS_HEARTBEAT = _t("agents", "heartbeat")
AGENTS_REGISTER = _t("agents", "register")
SIM = _t("sim")


# ---- per-zone topics ----------------------------------------------------
def zone_status(zone: ZoneId | str) -> str:
    return _t("zones", str(zone), "status")


def zone_tasks(zone: ZoneId | str) -> str:
    return _t("zones", str(zone), "tasks")


def zone_signals(zone: ZoneId | str) -> str:
    return _t("zones", str(zone), "signals")


def zone_assistance(zone: ZoneId | str) -> str:
    return _t("zones", str(zone), "assistance")


def zone_inventory(zone: ZoneId | str) -> str:
    return _t("zones", str(zone), "inventory")


# Wildcard subscriptions
ALL_ZONE_STATUS = _t("zones", "+", "status")
ALL_ZONE_SIGNALS = _t("zones", "+", "signals")
ALL_ZONE_ASSISTANCE = _t("zones", "+", "assistance")
EVERYTHING = _t("#")


# ---- event -> topic, QoS, retain ---------------------------------------
# Zone-scoped events need the zone to build the topic; use topic_for().
_ZONE_EVENTS = {
    Event.ZONE_STATUS: zone_status,
    Event.CONGESTION: zone_signals,
    Event.CONGESTION_CLEARED: zone_signals,
    Event.WORKLOAD_SPIKE: zone_signals,
    Event.EQUIPMENT_FAILURE: zone_signals,
    Event.LOW_STOCK: zone_signals,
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
    Event.WORKER_STATUS: WORKERS_STATUS,
    Event.WORKER_OFFLINE: WORKERS_STATUS,
    Event.WORKER_LOCATION: WORKERS_LOCATION,
    Event.AGENT_HEARTBEAT: AGENTS_HEARTBEAT,
    Event.ROUTE_UPDATE: MOVEMENT_ROUTES,
    Event.MOVEMENT_INTENT: MOVEMENT_ROUTES,
    Event.MOVEMENT_ALERT: MOVEMENT_ALERTS,
    Event.INVENTORY_RESERVED: GLOBAL_ORDERS,
    Event.INVENTORY_RELEASED: GLOBAL_ORDERS,
    Event.INVENTORY_PICKED: GLOBAL_ORDERS,
    Event.SAFETY_STOP: SAFETY,
    Event.SAFETY_CLEAR: SAFETY,
    Event.CONFIG_UPDATED: GLOBAL_CONFIG,
    Event.SYSTEM_STATUS: GLOBAL_SYSTEM_STATUS,
    Event.SIM_COMMAND: SIM,
}


def topic_for(event: Event | str, zone: ZoneId | str | None = None) -> str:
    """Return the topic an event must be published on."""
    event = Event(event)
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
RETAINED = {
    Event.ZONE_STATUS,
    Event.WORKER_STATUS,
    Event.SYSTEM_STATUS,
    Event.CONGESTION,
    Event.WORKLOAD_SPIKE,
    Event.EQUIPMENT_FAILURE,
    Event.CONFIG_UPDATED,
}


def retain_for(event: Event | str) -> bool:
    return Event(event) in RETAINED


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
}
DEFAULT_TTL_S = 30


def ttl_for(event: Event | str) -> int:
    return TTL_SECONDS.get(Event(event), DEFAULT_TTL_S)
