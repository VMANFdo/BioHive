"""Shared vocabulary for BIO-HIVE. Import these everywhere; never retype the strings.

All enums are `str` enums so they serialise to plain JSON strings and compare
equal to the literal text (TaskState.RESERVED == "RESERVED").
"""
from enum import Enum


class StrEnum(str, Enum):
    def __str__(self) -> str:  # print the value, not "Class.NAME"
        return self.value


class ZoneId(StrEnum):
    A = "A"
    B = "B"
    C = "C"
    D = "D"


# Zone adjacency in the 2x2 demo layout. Neighbours receive advertisements.
ZONE_NEIGHBORS = {
    ZoneId.A: [ZoneId.B, ZoneId.C],
    ZoneId.B: [ZoneId.A, ZoneId.D],
    ZoneId.C: [ZoneId.A, ZoneId.D],
    ZoneId.D: [ZoneId.B, ZoneId.C],
}


class Priority(StrEnum):
    LOW = "LOW"
    NORMAL = "NORMAL"
    HIGH = "HIGH"
    URGENT = "URGENT"


PRIORITY_WEIGHT = {Priority.LOW: 1, Priority.NORMAL: 2, Priority.HIGH: 3, Priority.URGENT: 4}


class TaskState(StrEnum):
    CREATED = "CREATED"
    AVAILABLE = "AVAILABLE"
    ADVERTISED = "ADVERTISED"
    BIDDING = "BIDDING"
    RESERVED = "RESERVED"
    ACCEPTED = "ACCEPTED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"


class TaskType(StrEnum):
    PICKING = "PICKING"
    PACKING = "PACKING"
    REPLENISHMENT = "REPLENISHMENT"
    CONSOLIDATION = "CONSOLIDATION"


class OrderStatus(StrEnum):
    RECEIVED = "RECEIVED"
    VALIDATED = "VALIDATED"
    RESERVED = "RESERVED"
    PLANNED = "PLANNED"
    PICKING = "PICKING"
    PARTIALLY_PICKED = "PARTIALLY_PICKED"
    CONSOLIDATING = "CONSOLIDATING"
    PACKING = "PACKING"
    READY_FOR_DISPATCH = "READY_FOR_DISPATCH"
    DISPATCHED = "DISPATCHED"
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"
    REJECTED = "REJECTED"


class ResourceType(StrEnum):
    HUMAN = "HUMAN"
    AMR = "AMR"  # autonomous mobile robot


class WorkerStatus(StrEnum):
    AVAILABLE = "AVAILABLE"
    ASSIGNED = "ASSIGNED"
    IN_PROGRESS = "IN_PROGRESS"
    PAUSED = "PAUSED"
    BREAK = "BREAK"
    OFFLINE = "OFFLINE"
    UNAVAILABLE = "UNAVAILABLE"


# Statuses that can never receive a new task.
WORKER_BLOCKED_STATUSES = {
    WorkerStatus.PAUSED,
    WorkerStatus.BREAK,
    WorkerStatus.OFFLINE,
    WorkerStatus.UNAVAILABLE,
}


class Capability(StrEnum):
    PICKING = "PICKING"
    PACKING = "PACKING"
    FORKLIFT = "FORKLIFT"
    HEAVY_LIFT = "HEAVY_LIFT"
    COLD_STORAGE = "COLD_STORAGE"
    ROBOT_PICKING = "ROBOT_PICKING"


class SignalType(StrEnum):
    CONGESTION = "CONGESTION"
    CONGESTION_CLEARED = "CONGESTION_CLEARED"
    WORKLOAD_SPIKE = "WORKLOAD_SPIKE"
    LOW_STOCK = "LOW_STOCK"
    EQUIPMENT_FAILURE = "EQUIPMENT_FAILURE"
    ASSISTANCE_REQUEST = "ASSISTANCE_REQUEST"
    RECOVERY = "RECOVERY"  # generic "condition returned to normal"


class Severity(StrEnum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class AgentState(StrEnum):
    ONLINE = "ONLINE"
    DEGRADED = "DEGRADED"
    AUTONOMOUS = "AUTONOMOUS"  # running without the Global Coordinator
    OFFLINE = "OFFLINE"


class LocationType(StrEnum):
    ZONE_HUB = "ZONE_HUB"
    AISLE = "AISLE"
    RACK = "RACK"
    SHELF = "SHELF"
    PACKING = "PACKING"
    DOCK = "DOCK"
    CHARGING = "CHARGING"


class InventoryTxnType(StrEnum):
    RECEIVE = "RECEIVE"
    RESERVE = "RESERVE"
    RELEASE = "RELEASE"
    PICK = "PICK"
    DISPATCH = "DISPATCH"
    MOVE = "MOVE"
    ADJUST = "ADJUST"


class SafetyScope(StrEnum):
    ALL = "ALL"
    ZONE = "ZONE"
    AISLE = "AISLE"
    RESOURCE = "RESOURCE"


class Event(StrEnum):
    """Every message type on the broker. One event name == one payload model."""
    # orders
    ORDER_RECEIVED = "ORDER_RECEIVED"
    ORDER_ACCEPTED = "ORDER_ACCEPTED"
    ORDER_REJECTED = "ORDER_REJECTED"
    ORDER_CANCELLED = "ORDER_CANCELLED"
    ORDER_PLAN = "ORDER_PLAN"
    # tasks
    TASK_CREATED = "TASK_CREATED"
    TASK_ADVERTISEMENT = "TASK_ADVERTISEMENT"
    TASK_BID = "TASK_BID"
    TASK_RESERVED = "TASK_RESERVED"
    TASK_ACCEPTED = "TASK_ACCEPTED"
    TASK_STATUS = "TASK_STATUS"
    TASK_COMPLETED = "TASK_COMPLETED"
    TASK_FAILED = "TASK_FAILED"
    TASK_CANCELLED = "TASK_CANCELLED"
    # signals
    CONGESTION = "CONGESTION"
    CONGESTION_CLEARED = "CONGESTION_CLEARED"
    WORKLOAD_SPIKE = "WORKLOAD_SPIKE"
    LOW_STOCK = "LOW_STOCK"
    EQUIPMENT_FAILURE = "EQUIPMENT_FAILURE"
    ASSISTANCE_REQUEST = "ASSISTANCE_REQUEST"
    ASSISTANCE_OFFER = "ASSISTANCE_OFFER"
    # workers and agents
    WORKER_STATUS = "WORKER_STATUS"
    WORKER_LOCATION = "WORKER_LOCATION"
    WORKER_OFFLINE = "WORKER_OFFLINE"
    ZONE_STATUS = "ZONE_STATUS"
    AGENT_HEARTBEAT = "AGENT_HEARTBEAT"
    # movement
    ROUTE_UPDATE = "ROUTE_UPDATE"
    MOVEMENT_INTENT = "MOVEMENT_INTENT"
    MOVEMENT_ALERT = "MOVEMENT_ALERT"
    # inventory
    INVENTORY_RESERVED = "INVENTORY_RESERVED"
    INVENTORY_RELEASED = "INVENTORY_RELEASED"
    INVENTORY_PICKED = "INVENTORY_PICKED"
    INVENTORY_ALERT = "INVENTORY_ALERT"
    # fulfilment
    FULFILMENT_PROGRESS = "FULFILMENT_PROGRESS"
    FULFILMENT_COMPLETE = "FULFILMENT_COMPLETE"
    # system
    SAFETY_STOP = "SAFETY_STOP"
    SAFETY_CLEAR = "SAFETY_CLEAR"
    CONFIG_UPDATED = "CONFIG_UPDATED"
    SYSTEM_STATUS = "SYSTEM_STATUS"
    SIM_COMMAND = "SIM_COMMAND"
