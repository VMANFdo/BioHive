"""Shared vocabulary for BIO-HIVE (spec v2.0). Import these everywhere; never retype the strings.

All enums are `str` enums so they serialise to plain JSON strings and compare
equal to the literal text (TaskState.RESERVED == "RESERVED").

v2.0 changes (see MIGRATION_v1_to_v2.md):
  TaskState      + ON_HOLD (safety stop pauses the task and its lease)
  TaskType       + RETURN_TO_STOCK, TOTE_RECOVERY, CYCLE_COUNT
  WorkerStatus   + CHARGING
  AgentMode      replaces AgentState: NORMAL / AUTONOMOUS / DEGRADED / CUSTODY / OFFLINE
  SignalType     + WORKLOAD_NORMAL, AISLE_BLOCKED
  InventoryTxnType: RESERVE split into SOFT_RESERVE (SKU level) and BIND (location level);
                 + RETURN, QUARANTINE; PICK is now a move location -> tote
  LocationType   + TOTE, STAGING, QUARANTINE, PASSING
  new enums      AutonomyLevel, DecisionType, Controller, FactType
  Event          + 20 events (contract net, leases, loans, forecasts, decisions, exceptions)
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


# Zone adjacency in the 2x2 demo layout. Neighbours receive advertisements (radius 1).
ZONE_NEIGHBORS = {
    ZoneId.A: [ZoneId.B, ZoneId.C],
    ZoneId.B: [ZoneId.A, ZoneId.D],
    ZoneId.C: [ZoneId.A, ZoneId.D],
    ZoneId.D: [ZoneId.B, ZoneId.C],
}


def zones_within(origin: "ZoneId | str", radius: int) -> list["ZoneId"]:
    """Zones reachable in 1..radius hops from origin (origin excluded), nearest first."""
    origin = ZoneId(origin)
    seen, frontier, out = {origin}, [origin], []
    for _ in range(max(0, radius)):
        nxt = []
        for z in frontier:
            for n in ZONE_NEIGHBORS[z]:
                if n not in seen:
                    seen.add(n)
                    nxt.append(n)
                    out.append(n)
        frontier = nxt
    return out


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
    ON_HOLD = "ON_HOLD"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"


class TaskType(StrEnum):
    PICKING = "PICKING"
    PACKING = "PACKING"
    REPLENISHMENT = "REPLENISHMENT"
    CONSOLIDATION = "CONSOLIDATION"
    RETURN_TO_STOCK = "RETURN_TO_STOCK"
    TOTE_RECOVERY = "TOTE_RECOVERY"
    CYCLE_COUNT = "CYCLE_COUNT"


# Low-priority work types that idle Resource Agents may self-select (response thresholds, 07 E).
SELF_SELECT_TYPES = {TaskType.REPLENISHMENT, TaskType.CYCLE_COUNT, TaskType.RETURN_TO_STOCK}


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
    CHARGING = "CHARGING"
    OFFLINE = "OFFLINE"
    UNAVAILABLE = "UNAVAILABLE"


# Statuses that can never receive a new task (CHARGING is allowed only for URGENT work, spec 4/04).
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
    WORKLOAD_NORMAL = "WORKLOAD_NORMAL"
    LOW_STOCK = "LOW_STOCK"
    EQUIPMENT_FAILURE = "EQUIPMENT_FAILURE"
    AISLE_BLOCKED = "AISLE_BLOCKED"
    ASSISTANCE_REQUEST = "ASSISTANCE_REQUEST"
    RECOVERY = "RECOVERY"  # generic "condition returned to normal"


class Severity(StrEnum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class AgentMode(StrEnum):
    """Operating mode of an agent (spec 25 and 7/12)."""
    NORMAL = "NORMAL"
    AUTONOMOUS = "AUTONOMOUS"   # coordinator or bus unreachable: owned work + neighbour bidding
    DEGRADED = "DEGRADED"       # ledger unreachable: finish in-progress picks, queue facts only
    CUSTODY = "CUSTODY"         # temporarily holding a failed neighbour's AVAILABLE tasks
    OFFLINE = "OFFLINE"


class AutonomyLevel(StrEnum):
    """Who decides (spec 10.3)."""
    L0 = "L0"   # zone assigns, resource executes
    L1 = "L1"   # zones negotiate (advertise, bid, loan)
    L2 = "L2"   # coordinator arbitrates between zones
    L3 = "L3"   # coordinator re-plans under global constraints
    L4 = "L4"   # safety layer / human operator


class DecisionType(StrEnum):
    ASSIGN = "ASSIGN"
    ADVERTISE = "ADVERTISE"
    BID = "BID"
    AWARD = "AWARD"
    SIGNAL = "SIGNAL"
    LOAN = "LOAN"
    ESCALATE = "ESCALATE"
    REROUTE = "REROUTE"
    CUSTODY = "CUSTODY"
    SELF_SELECT = "SELF_SELECT"
    PREEMPT = "PREEMPT"         # URGENT work took a not-started task's worker (07 G)
    ADAPT = "ADAPT"             # online parameter change, e.g. the advertise-margin bandit (10.2 L2)


class LocationType(StrEnum):
    ZONE_HUB = "ZONE_HUB"
    AISLE = "AISLE"
    RACK = "RACK"
    SHELF = "SHELF"
    PACKING = "PACKING"
    DOCK = "DOCK"
    CHARGING = "CHARGING"
    TOTE = "TOTE"              # one per resource: stock in a worker's tote after a pick
    STAGING = "STAGING"        # consolidation / dispatch staging
    QUARANTINE = "QUARANTINE"  # damaged items
    PASSING = "PASSING"        # passing node in a narrow aisle (deadlock back-off)


class InventoryTxnType(StrEnum):
    RECEIVE = "RECEIVE"
    SOFT_RESERVE = "SOFT_RESERVE"   # SKU-level, on order acceptance
    BIND = "BIND"                   # location-level, when the task is planned
    RELEASE = "RELEASE"
    PICK = "PICK"                   # move: location on_hand -> tote on_hand
    MOVE = "MOVE"
    DISPATCH = "DISPATCH"
    RETURN = "RETURN"               # tote -> location (cancelled after pick)
    ADJUST = "ADJUST"               # short pick, cycle count
    QUARANTINE = "QUARANTINE"


class SafetyScope(StrEnum):
    ALL = "ALL"
    ZONE = "ZONE"
    AISLE = "AISLE"
    RESOURCE = "RESOURCE"


class Controller(StrEnum):
    """Which controller ran a scenario (spec 9/22)."""
    BIOHIVE = "BIOHIVE"
    B1_GREEDY = "B1_GREEDY"            # central nearest-available
    B2_OPTIMIZER = "B2_OPTIMIZER"      # central assignment with the same cost function
    B3_NO_COOP = "B3_NO_COOP"          # BIO-HIVE without advertising / bidding / loans


class FactType(StrEnum):
    """Things that physically happened, queued during an outage and replayed (rule 12)."""
    LINE_PICKED = "LINE_PICKED"
    TASK_STARTED = "TASK_STARTED"


class Event(StrEnum):
    """Every message type on the bus. One event name == one payload model."""
    # orders
    ORDER_RECEIVED = "ORDER_RECEIVED"
    ORDER_ACCEPTED = "ORDER_ACCEPTED"
    ORDER_REJECTED = "ORDER_REJECTED"
    ORDER_CANCELLED = "ORDER_CANCELLED"
    ORDER_PLAN = "ORDER_PLAN"
    PRIORITY_UPDATE = "PRIORITY_UPDATE"
    RETURN_TO_STOCK_CREATED = "RETURN_TO_STOCK_CREATED"
    # tasks
    TASK_CREATED = "TASK_CREATED"
    TASK_ADVERTISEMENT = "TASK_ADVERTISEMENT"
    TASK_BID = "TASK_BID"
    AWARD = "AWARD"
    CONFIRM = "CONFIRM"
    DECLINE = "DECLINE"
    BID_LOST = "BID_LOST"
    TASK_RESERVED = "TASK_RESERVED"
    TASK_ACCEPTED = "TASK_ACCEPTED"
    TASK_PROGRESS = "TASK_PROGRESS"
    TASK_STATUS = "TASK_STATUS"
    TASK_COMPLETED = "TASK_COMPLETED"
    TASK_FAILED = "TASK_FAILED"
    TASK_CANCELLED = "TASK_CANCELLED"
    LEASE_RENEWED = "LEASE_RENEWED"
    LEASE_EXPIRED = "LEASE_EXPIRED"
    # signals
    CONGESTION = "CONGESTION"
    CONGESTION_CLEARED = "CONGESTION_CLEARED"
    WORKLOAD_SPIKE = "WORKLOAD_SPIKE"
    WORKLOAD_NORMAL = "WORKLOAD_NORMAL"
    LOW_STOCK = "LOW_STOCK"
    EQUIPMENT_FAILURE = "EQUIPMENT_FAILURE"
    AISLE_BLOCKED = "AISLE_BLOCKED"
    ASSISTANCE_REQUEST = "ASSISTANCE_REQUEST"
    ASSISTANCE_OFFER = "ASSISTANCE_OFFER"
    # workers, zones and agents
    WORKER_STATUS = "WORKER_STATUS"
    WORKER_LOCATION = "WORKER_LOCATION"
    WORKER_OFFLINE = "WORKER_OFFLINE"
    WORKER_LOANED = "WORKER_LOANED"
    WORKER_RETURNED = "WORKER_RETURNED"
    RESOURCE_HEARTBEAT = "RESOURCE_HEARTBEAT"
    ZONE_STATUS = "ZONE_STATUS"
    ZONE_MODE_CHANGED = "ZONE_MODE_CHANGED"
    FORECAST_UPDATE = "FORECAST_UPDATE"
    AGENT_HEARTBEAT = "AGENT_HEARTBEAT"
    ESCALATED = "ESCALATED"
    ARBITRATION_DECISION = "ARBITRATION_DECISION"
    DECISION_RECORD = "DECISION_RECORD"
    # movement
    ROUTE_UPDATE = "ROUTE_UPDATE"
    MOVEMENT_INTENT = "MOVEMENT_INTENT"
    MOVEMENT_ALERT = "MOVEMENT_ALERT"
    DEADLOCK_RESOLVED = "DEADLOCK_RESOLVED"
    # inventory
    INVENTORY_RESERVED = "INVENTORY_RESERVED"
    INVENTORY_BOUND = "INVENTORY_BOUND"
    INVENTORY_RELEASED = "INVENTORY_RELEASED"
    INVENTORY_PICKED = "INVENTORY_PICKED"
    INVENTORY_ALERT = "INVENTORY_ALERT"
    SHORT_PICK = "SHORT_PICK"
    # fulfilment
    FULFILMENT_PROGRESS = "FULFILMENT_PROGRESS"
    FULFILMENT_COMPLETE = "FULFILMENT_COMPLETE"
    # system
    SAFETY_STOP = "SAFETY_STOP"
    SAFETY_CLEAR = "SAFETY_CLEAR"
    CONFIG_UPDATED = "CONFIG_UPDATED"
    SYSTEM_STATUS = "SYSTEM_STATUS"
    SIM_COMMAND = "SIM_COMMAND"
