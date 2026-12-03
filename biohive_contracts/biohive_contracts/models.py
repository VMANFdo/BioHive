"""Payload models: the exact shape of data inside every message.

One Event == one payload model (see PAYLOAD_MODELS at the bottom).
Rules: ids are strings, times are timezone-aware datetimes (serialised as ISO 8601),
unknown fields are rejected so typos fail loudly.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from .enums import (
    AgentState, Capability, Event, InventoryTxnType, Priority, ResourceType,
    SafetyScope, Severity, SignalType, TaskState, TaskType, WorkerStatus, ZoneId,
)


class Base(BaseModel):
    model_config = ConfigDict(extra="forbid", use_enum_values=False)


# ======================================================================
# Orders
# ======================================================================
class OrderLine(Base):
    sku: str
    quantity: int = Field(gt=0)


class OrderPayload(Base):
    """ORDER_RECEIVED / ORDER_ACCEPTED / ORDER_REJECTED / ORDER_CANCELLED"""
    order_id: str
    priority: Priority = Priority.NORMAL
    items: list[OrderLine] = Field(default_factory=list)
    due_at: Optional[datetime] = None
    reason: Optional[str] = None  # used for REJECTED / CANCELLED


class PlannedTask(Base):
    task_id: str
    zone: ZoneId
    location_id: str          # rack or aisle id, e.g. "C-02-R03"
    graph_node: str           # routing node, e.g. "C-02"
    sku: str
    quantity: int = Field(gt=0)


class OrderPlan(Base):
    """ORDER_PLAN: Global Coordinator -> Zone Agents"""
    order_id: str
    priority: Priority
    zones: list[ZoneId]
    tasks: list[PlannedTask]
    due_at: Optional[datetime] = None


class FulfilmentProgress(Base):
    """FULFILMENT_PROGRESS / FULFILMENT_COMPLETE"""
    order_id: str
    completed_tasks: int
    total_tasks: int
    zones_done: list[ZoneId] = Field(default_factory=list)
    missing_skus: list[str] = Field(default_factory=list)


# ======================================================================
# Tasks
# ======================================================================
class TaskCreated(Base):
    """TASK_CREATED"""
    task_id: str
    order_id: Optional[str] = None
    task_type: TaskType = TaskType.PICKING
    owner_zone: ZoneId
    location_id: str
    graph_node: str
    sku: Optional[str] = None
    quantity: int = 1
    priority: Priority = Priority.NORMAL
    required_capabilities: list[Capability] = Field(default_factory=lambda: [Capability.PICKING])
    estimated_duration_s: int = 60
    deadline: Optional[datetime] = None


class TaskAdvertisement(Base):
    """TASK_ADVERTISEMENT: a zone asks neighbours for help."""
    task_id: str
    source_zone: ZoneId
    task_type: TaskType = TaskType.PICKING
    location: str                       # graph node of the task, e.g. "C-04"
    priority: Priority
    estimated_duration: int             # minutes in the concept paper example (8)
    required_capabilities: list[Capability]
    assistance_required: int = 1
    deadline: Optional[datetime] = None
    bid_window_s: float = 2.0
    hops: int = Field(default=0, ge=0, le=2)   # re-advertisement depth, capped at 2


class ScoreTerms(Base):
    """Normalised 0..1 cost terms, so the dashboard can explain a decision."""
    distance: float = Field(ge=0, le=1)
    workload: float = Field(ge=0, le=1)
    congestion: float = Field(ge=0, le=1)
    suitability: float = Field(ge=0, le=1)


class TaskBid(Base):
    """TASK_BID: lower score is better."""
    bid_id: str
    task_id: str
    bidder_zone: ZoneId
    worker_id: str
    score: float
    terms: ScoreTerms
    eta_s: int


class TaskReserved(Base):
    """TASK_RESERVED: winner chosen; lease starts."""
    task_id: str
    reservation_id: str
    worker_id: str
    worker_zone: ZoneId
    owner_zone: ZoneId
    lease_expires_at: datetime
    losing_bids: list[str] = Field(default_factory=list)   # bid_ids told "task is taken"


class TaskAccepted(Base):
    """TASK_ACCEPTED"""
    task_id: str
    reservation_id: str
    worker_id: str
    accepted_at: datetime


class TaskStatus(Base):
    """TASK_STATUS: any state change plus optional progress."""
    task_id: str
    state: TaskState
    worker_id: Optional[str] = None
    progress: float = Field(default=0.0, ge=0, le=1)
    reason: Optional[str] = None


class PickedLine(Base):
    sku: str
    quantity: int = Field(ge=0)


class TaskCompleted(Base):
    """TASK_COMPLETED"""
    task_id: str
    order_id: Optional[str] = None
    worker_id: str
    zone: ZoneId
    picked: list[PickedLine] = Field(default_factory=list)
    duration_s: float = Field(ge=0)


class TaskFailed(Base):
    """TASK_FAILED"""
    task_id: str
    reason: str
    worker_id: Optional[str] = None
    reassign_count: int = 0


class TaskCancelled(Base):
    """TASK_CANCELLED"""
    task_id: str
    reason: str


# ======================================================================
# Signals (quorum sensing)
# ======================================================================
class Signal(Base):
    """CONGESTION, CONGESTION_CLEARED, WORKLOAD_SPIKE, LOW_STOCK, EQUIPMENT_FAILURE."""
    signal_id: str
    signal: SignalType
    zone: ZoneId
    severity: Severity = Severity.WARNING
    aisle: Optional[str] = None          # graph node, e.g. "C-04"
    resource_id: Optional[str] = None    # for EQUIPMENT_FAILURE
    sku: Optional[str] = None            # for LOW_STOCK
    value: Optional[float] = None        # measured value, e.g. occupancy 0.90
    activation_threshold: Optional[float] = None   # e.g. 0.85
    recovery_threshold: Optional[float] = None     # e.g. 0.60
    activated_at: datetime
    ttl_s: int = 60
    clears_signal_id: Optional[str] = None   # set on *_CLEARED


class AssistanceRequest(Base):
    """ASSISTANCE_REQUEST"""
    request_id: str
    zone: ZoneId
    task_ids: list[str]
    workers_needed: int = 1
    reason: str = "WORKLOAD_SPIKE"


class AssistanceOffer(Base):
    """ASSISTANCE_OFFER"""
    request_id: str
    from_zone: ZoneId
    worker_ids: list[str]


# ======================================================================
# Workers and agents
# ======================================================================
class WorkerStatusMsg(Base):
    """WORKER_STATUS / WORKER_OFFLINE"""
    worker_id: str
    resource_type: ResourceType = ResourceType.HUMAN
    zone: ZoneId
    location: str                       # graph node
    status: WorkerStatus
    current_workload: float = Field(ge=0, le=1)
    capabilities: list[Capability]
    active_task_id: Optional[str] = None
    battery: Optional[float] = Field(default=None, ge=0, le=1)   # AMR only
    last_updated: datetime


class WorkerLocation(Base):
    """WORKER_LOCATION (QoS 0, 5 s TTL, not stored at high frequency)"""
    worker_id: str
    node: str
    x: float
    y: float
    speed_mps: float = 0.0
    timestamp: datetime


class ZoneStatus(Base):
    """ZONE_STATUS (retained)"""
    zone: ZoneId
    state: AgentState
    workload: float = Field(ge=0, le=1)
    pending_tasks: int = Field(ge=0)
    active_tasks: int = Field(ge=0)
    workers_total: int = Field(ge=0)
    workers_available: int = Field(ge=0)
    active_signals: list[str] = Field(default_factory=list)   # signal_ids
    last_updated: datetime


class AgentHeartbeat(Base):
    """AGENT_HEARTBEAT every 5 s; OFFLINE after 3 missed."""
    agent_id: str                       # "zone-agent-C", "global-coordinator"
    zone: Optional[ZoneId] = None
    state: AgentState = AgentState.ONLINE
    queue_depth: int = 0
    timestamp: datetime


# ======================================================================
# Movement
# ======================================================================
class RouteUpdate(Base):
    """ROUTE_UPDATE"""
    worker_id: str
    task_id: Optional[str] = None
    path: list[str]                     # ordered graph nodes
    distance_m: float
    cost: float                         # alpha*L + beta*G + gamma*K
    congestion_cost: float = 0.0
    risk_cost: float = 0.0
    reason: str = "INITIAL"             # INITIAL | CONGESTION | BLOCKED | CONFLICT


class MovementIntent(Base):
    """MOVEMENT_INTENT: shared with nearby agents (QoS 0)."""
    worker_id: str
    from_node: str
    to_node: str
    direction: Optional[str] = None
    speed_mps: float = 0.0
    priority: Priority = Priority.NORMAL


class MovementAlert(Base):
    """MOVEMENT_ALERT"""
    alert_id: str
    node: str
    worker_ids: list[str]
    kind: str                           # CONFLICT | YIELD | BLOCKED | STOPPED
    severity: Severity = Severity.WARNING


# ======================================================================
# Inventory
# ======================================================================
class InventoryEvent(Base):
    """INVENTORY_RESERVED / RELEASED / PICKED"""
    txn_id: str
    txn_type: InventoryTxnType
    sku: str
    location_id: str
    quantity: int
    order_id: Optional[str] = None
    task_id: Optional[str] = None


class InventoryAlert(Base):
    """INVENTORY_ALERT"""
    sku: str
    location_id: str
    zone: ZoneId
    available: int
    threshold: int


# ======================================================================
# System
# ======================================================================
class SafetyCommand(Base):
    """SAFETY_STOP / SAFETY_CLEAR"""
    scope: SafetyScope
    target: Optional[str] = None        # zone id, aisle node or resource id
    reason: str


class ConfigUpdated(Base):
    """CONFIG_UPDATED"""
    key: str
    value: float | int | str | bool
    scope: str = "global"               # "global" or a zone id
    version: int


class SystemStatus(Base):
    """SYSTEM_STATUS (retained)"""
    coordinator: AgentState
    broker_ok: bool = True
    database_ok: bool = True
    agents_online: int = 0
    agents_total: int = 0
    timestamp: datetime


class SimCommand(Base):
    """SIM_COMMAND: dashboard simulation controls."""
    command: str     # GENERATE_ORDERS | ADD_WORKER | REMOVE_WORKER | MOVE_WORKER |
                     # RAISE_WORKLOAD | FORCE_CONGESTION | MAKE_UNAVAILABLE |
                     # DISCONNECT_COORDINATOR | DISCONNECT_ZONE | RECONNECT | SET_SPEED | RESET
    params: dict[str, str | int | float | bool] = Field(default_factory=dict)


# ======================================================================
# Event -> payload model registry
# ======================================================================
PAYLOAD_MODELS: dict[Event, type[Base]] = {
    Event.ORDER_RECEIVED: OrderPayload,
    Event.ORDER_ACCEPTED: OrderPayload,
    Event.ORDER_REJECTED: OrderPayload,
    Event.ORDER_CANCELLED: OrderPayload,
    Event.ORDER_PLAN: OrderPlan,
    Event.TASK_CREATED: TaskCreated,
    Event.TASK_ADVERTISEMENT: TaskAdvertisement,
    Event.TASK_BID: TaskBid,
    Event.TASK_RESERVED: TaskReserved,
    Event.TASK_ACCEPTED: TaskAccepted,
    Event.TASK_STATUS: TaskStatus,
    Event.TASK_COMPLETED: TaskCompleted,
    Event.TASK_FAILED: TaskFailed,
    Event.TASK_CANCELLED: TaskCancelled,
    Event.CONGESTION: Signal,
    Event.CONGESTION_CLEARED: Signal,
    Event.WORKLOAD_SPIKE: Signal,
    Event.LOW_STOCK: Signal,
    Event.EQUIPMENT_FAILURE: Signal,
    Event.ASSISTANCE_REQUEST: AssistanceRequest,
    Event.ASSISTANCE_OFFER: AssistanceOffer,
    Event.WORKER_STATUS: WorkerStatusMsg,
    Event.WORKER_OFFLINE: WorkerStatusMsg,
    Event.WORKER_LOCATION: WorkerLocation,
    Event.ZONE_STATUS: ZoneStatus,
    Event.AGENT_HEARTBEAT: AgentHeartbeat,
    Event.ROUTE_UPDATE: RouteUpdate,
    Event.MOVEMENT_INTENT: MovementIntent,
    Event.MOVEMENT_ALERT: MovementAlert,
    Event.INVENTORY_RESERVED: InventoryEvent,
    Event.INVENTORY_RELEASED: InventoryEvent,
    Event.INVENTORY_PICKED: InventoryEvent,
    Event.INVENTORY_ALERT: InventoryAlert,
    Event.FULFILMENT_PROGRESS: FulfilmentProgress,
    Event.FULFILMENT_COMPLETE: FulfilmentProgress,
    Event.SAFETY_STOP: SafetyCommand,
    Event.SAFETY_CLEAR: SafetyCommand,
    Event.CONFIG_UPDATED: ConfigUpdated,
    Event.SYSTEM_STATUS: SystemStatus,
    Event.SIM_COMMAND: SimCommand,
}
