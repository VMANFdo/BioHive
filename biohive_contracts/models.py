"""Payload models (spec v2.0 §12): the exact shape of data inside every message.

One Event == one payload model (see PAYLOAD_MODELS at the bottom).

Rules
  * ids are strings; unknown fields are rejected so typos fail loudly
  * ALL times inside payloads are simulated seconds (float, field names end in `_sim`
    or are called `sim_time`). Wall-clock time lives only in the envelope `timestamp`.
    This is rule 13 "one clock" and is the main breaking change from v1.
  * durations end in `_s`
"""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .enums import (
    AgentMode, AutonomyLevel, Capability, Controller, DecisionType, Event, FactType,
    InventoryTxnType, Priority, ResourceType, SafetyScope, Severity, SignalType, TaskState,
    TaskType, WorkerStatus, ZoneId,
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
    due_sim: Optional[float] = None
    reason: Optional[str] = None  # used for REJECTED / CANCELLED


class PlannedTask(Base):
    task_id: str
    zone: ZoneId
    location_id: str          # rack, e.g. "C-02-R03"
    graph_node: str           # routing node, e.g. "C-02"
    sku: str
    quantity: int = Field(gt=0)


class OrderPlan(Base):
    """ORDER_PLAN: Global Coordinator -> Zone Agents"""
    order_id: str
    priority: Priority
    zones: list[ZoneId]
    tasks: list[PlannedTask]
    due_sim: Optional[float] = None


class PriorityUpdate(Base):
    """PRIORITY_UPDATE: coordinator re-ranks an order (level L3)."""
    order_id: str
    priority: Priority
    reason: str = "URGENT_ORDER"


class ReturnToStockCreated(Base):
    """RETURN_TO_STOCK_CREATED: picked lines of a cancelled order go back."""
    order_id: str
    task_id: str
    sku: str
    quantity: int = Field(gt=0)
    from_location: str        # tote location, e.g. "TOTE-W3"
    to_location: str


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
    """TASK_CREATED (the location is already bound when this is sent)."""
    task_id: str
    order_id: Optional[str] = None
    task_type: TaskType = TaskType.PICKING
    owner_zone: ZoneId
    location_id: str
    graph_node: str
    sku: Optional[str] = None
    quantity: int = Field(default=1, ge=1)
    priority: Priority = Priority.NORMAL
    required_capabilities: list[Capability] = Field(default_factory=lambda: [Capability.PICKING])
    estimated_duration_s: float = 20.0
    deadline_sim: Optional[float] = None


class TaskAdvertisement(Base):
    """TASK_ADVERTISEMENT: a zone asks neighbours for help (contract net step 1)."""
    task_id: str
    batch_id: Optional[str] = None
    origin_zone: ZoneId
    task_type: TaskType = TaskType.PICKING
    location: str                       # graph node of the task, e.g. "C-04"
    priority: Priority
    estimated_duration_s: float
    required_capabilities: list[Capability]
    deadline_sim: Optional[float] = None
    bid_window_s: float = 2.0
    hops: int = Field(default=0, ge=0, le=2)
    radius: int = Field(default=1, ge=1, le=3)


class CostComponents(Base):
    """Raw quantities a bidder sends. The OWNER computes the cost from these with
    biohive_contracts.scoring.cost_seconds(), so bids from different zones are comparable
    (fixes review finding C2: per-set normalisation made scores incomparable)."""
    t_travel: float = Field(ge=0)        # route time to the task, s
    t_queue: float = Field(ge=0)         # time until the worker is free, s
    t_cong: float = Field(ge=0)          # expected extra delay on congested edges, s
    t_handle: float = Field(ge=0)        # learned handling time, s
    load: float = Field(ge=0, le=1)      # worker load 0..1
    cap_match: float = Field(default=1.0, ge=0, le=1)
    battery_penalty: float = Field(default=0.0, ge=0)   # s, AMRs only


class TaskBid(Base):
    """TASK_BID: contract net step 2. The bidder has placed a hold on worker_id."""
    bid_id: str
    task_id: str
    bidder_zone: ZoneId
    worker_id: str
    components: CostComponents
    bidder_cost_s: float = Field(ge=0)   # bidder's own view; for display only
    hold_until_sim: float


class Award(Base):
    """AWARD: owner -> resource (and bidder zone). Task is RESERVED; lease runs."""
    task_id: str
    reservation_id: str
    worker_id: str
    owner_zone: ZoneId
    worker_zone: ZoneId
    bid_id: Optional[str] = None          # None for a local (same-zone) assignment
    lease_expires_sim: Optional[float] = None   # None for a queued award: the lease starts on activation
    task: TaskCreated                     # full task so a resource never needs TASK_CREATED
    queued: bool = False                  # look-ahead: do this after the current task (07 A1)
    batch_id: Optional[str] = None        # set when the task is part of a pick batch (07 A2)
    batch_task_ids: Optional[list[str]] = None   # the whole batch in pick sequence


class Confirm(Base):
    """CONFIRM: resource accepts an AWARD within the lease."""
    task_id: str
    reservation_id: str
    worker_id: str


class Decline(Base):
    """DECLINE: resource cannot take the AWARD; owner takes the next-best bid."""
    task_id: str
    reservation_id: str
    worker_id: str
    reason: str


class BidLost(Base):
    """BID_LOST: tells a bidder to release its hold."""
    task_id: str
    bid_id: str
    worker_id: str
    bidder_zone: ZoneId


class TaskReserved(Base):
    """TASK_RESERVED: ledger record of a reservation (informational, for dashboard / 04)."""
    task_id: str
    reservation_id: str
    worker_id: str
    worker_zone: ZoneId
    owner_zone: ZoneId
    lease_expires_sim: Optional[float] = None   # None while queued behind the worker's live task
    losing_bids: list[str] = Field(default_factory=list)
    queued: bool = False
    batch_id: Optional[str] = None


class TaskAccepted(Base):
    """TASK_ACCEPTED: RESERVED -> ACCEPTED written by the owner."""
    task_id: str
    owner_zone: ZoneId
    reservation_id: str
    worker_id: str
    accepted_sim: float


class TaskProgress(Base):
    """TASK_PROGRESS: executor reports, owner writes (rule 11)."""
    task_id: str
    worker_id: str
    phase: str = Field(pattern="^(STARTED|TRAVEL|PICKING|LINE_CONFIRMED|ON_HOLD)$")
    from_node: Optional[str] = None      # TRAVEL: where the leg started
    duration_s: Optional[float] = Field(default=None, ge=0)   # TRAVEL: measured leg time (learning, 27)
    line: Optional[int] = None
    qty_confirmed: int = 0
    remaining_qty: int = Field(default=0, ge=0)
    position: Optional[str] = None
    idempotency_key: Optional[str] = None


class TaskStatus(Base):
    """TASK_STATUS: any state change of a task, published by the ledger."""
    task_id: str
    state: TaskState
    previous: Optional[TaskState] = None
    owner_zone: Optional[ZoneId] = None
    worker_id: Optional[str] = None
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
    owner_zone: ZoneId
    reason: str
    worker_id: Optional[str] = None
    reassign_count: int = 0


class TaskCancelled(Base):
    """TASK_CANCELLED"""
    task_id: str
    owner_zone: ZoneId
    reason: str


class LeaseEvent(Base):
    """LEASE_RENEWED / LEASE_EXPIRED"""
    task_id: str
    owner_zone: ZoneId
    worker_id: str
    reservation_id: Optional[str] = None
    lease_expires_sim: float
    remaining_qty: Optional[int] = None


# ======================================================================
# Signals (quorum sensing / pressure fields)
# ======================================================================
class Signal(Base):
    """CONGESTION, CONGESTION_CLEARED, WORKLOAD_SPIKE, WORKLOAD_NORMAL, LOW_STOCK,
    EQUIPMENT_FAILURE, AISLE_BLOCKED."""
    signal_id: str
    signal: SignalType
    zone: ZoneId
    severity: Severity = Severity.WARNING
    aisle: Optional[str] = None          # graph node, e.g. "C-04"
    resource_id: Optional[str] = None    # EQUIPMENT_FAILURE
    sku: Optional[str] = None            # LOW_STOCK
    field: Optional[float] = None        # pressure-field value (spec 6/06 A)
    value: Optional[float] = None        # raw measurement, e.g. occupancy 0.90
    sources: int = Field(default=1, ge=1)  # independent sources agreeing (quorum)
    activation_threshold: Optional[float] = None
    recovery_threshold: Optional[float] = None
    activated_sim: float
    ttl_s: float = 60
    clears_signal_id: Optional[str] = None   # set on *_CLEARED / *_NORMAL


class AssistanceRequest(Base):
    """ASSISTANCE_REQUEST"""
    request_id: str
    zone: ZoneId
    task_ids: list[str]
    workers_needed: int = 1
    reason: str = "WORKLOAD_SPIKE"


class AssistanceOffer(Base):
    """ASSISTANCE_OFFER: also used for pre-emptive loan offers (spec 10.1)."""
    request_id: Optional[str] = None
    from_zone: ZoneId
    to_zone: ZoneId
    worker_ids: list[str]
    preemptive: bool = False


# ======================================================================
# Workers, zones and agents
# ======================================================================
class WorkerStatusMsg(Base):
    """WORKER_STATUS / WORKER_OFFLINE (retained per worker)"""
    worker_id: str
    resource_type: ResourceType = ResourceType.HUMAN
    home_zone: ZoneId
    zone: ZoneId                        # current zone (differs from home while loaned)
    location: str                       # graph node
    status: WorkerStatus
    load: float = Field(ge=0, le=1)     # remaining effort / horizon (spec 4/04)
    queue_s: float = Field(default=0, ge=0)
    capabilities: list[Capability]
    active_task_id: Optional[str] = None
    queued_task_id: Optional[str] = None  # look-ahead task to do next (07 A1)
    battery: Optional[float] = Field(default=None, ge=0, le=1)   # AMR only
    sim_time: float


class WorkerLocation(Base):
    """WORKER_LOCATION (QoS 0, 5 s TTL)"""
    worker_id: str
    node: str
    x: float
    y: float
    speed_mps: float = 0.0
    sim_time: float


class ResourceHeartbeat(Base):
    """RESOURCE_HEARTBEAT every 5 s from each Resource Agent."""
    worker_id: str
    status: WorkerStatus
    active_task_id: Optional[str] = None
    battery: Optional[float] = Field(default=None, ge=0, le=1)
    sim_time: float


class WorkerLoan(Base):
    """WORKER_LOANED / WORKER_RETURNED"""
    loan_id: str
    worker_id: str
    from_zone: ZoneId
    to_zone: ZoneId
    task_id: Optional[str] = None       # None for a pre-emptive loan
    preemptive: bool = False
    sim_time: float


class ZoneStatus(Base):
    """ZONE_STATUS (retained, 1 Hz and on significant change)"""
    zone: ZoneId
    mode: AgentMode
    load: float = Field(ge=0)           # zone_load, may exceed 1 when overloaded
    pending_tasks: int = Field(ge=0)
    active_tasks: int = Field(ge=0)
    workers_total: int = Field(ge=0)
    workers_available: int = Field(ge=0)
    loans_in: int = 0
    loans_out: int = 0
    active_signals: list[str] = Field(default_factory=list)
    help_given: Optional[int] = None      # bids this zone won for neighbours (fairness, 07 H)
    help_received: Optional[int] = None   # own tasks done by a neighbour's worker
    sim_time: float


class ZoneModeChanged(Base):
    """ZONE_MODE_CHANGED"""
    zone: ZoneId
    mode: AgentMode
    previous: AgentMode
    reason: str
    sim_time: float


class ForecastUpdate(Base):
    """FORECAST_UPDATE (retained): zone load now and predicted (spec 10.1)."""
    zone: ZoneId
    load_now: float = Field(ge=0)
    load_60s: float = Field(ge=0)
    load_300s: float = Field(ge=0)
    arrivals_per_min: float = Field(ge=0)
    idle_workers: int = Field(ge=0)
    sim_time: float


class AgentHeartbeat(Base):
    """AGENT_HEARTBEAT every 5 s; OFFLINE after 3 missed."""
    agent_id: str                       # "zone-agent-C", "global-coordinator"
    zone: Optional[ZoneId] = None
    mode: AgentMode = AgentMode.NORMAL
    queue_depth: int = 0
    sim_time: float


class Escalated(Base):
    """ESCALATED: a decision moved up the autonomy ladder (spec 10.3)."""
    agent_id: str
    level: AutonomyLevel
    subject: str                        # task id, request id ...
    reason: str
    sim_time: float


class ArbitrationDecision(Base):
    """ARBITRATION_DECISION: coordinator ranks ZONE requests, never workers (rule 2)."""
    subject: str
    ranking: list[ZoneId]
    reason: str
    sim_time: float


class RemovedOption(Base):
    option: str
    constraint: str                     # e.g. BATTERY_INSUFFICIENT, CAPABILITY, HOLD


class OptionScore(Base):
    option: str                         # worker id, zone id, route id ...
    cost_s: float
    terms: dict[str, float] = Field(default_factory=dict)


class BeliefUsed(Base):
    key: str
    value: Any
    age_s: float = Field(ge=0)
    confidence: float = Field(ge=0, le=1)


class DecisionRecord(Base):
    """DECISION_RECORD: every agent decision, explainable (spec 10.4)."""
    decision_id: str
    agent: str
    sim_time: float
    type: DecisionType
    subject: str
    level: AutonomyLevel = AutonomyLevel.L0
    beliefs_used: list[BeliefUsed] = Field(default_factory=list)
    options: list[OptionScore] = Field(default_factory=list)
    removed: list[RemovedOption] = Field(default_factory=list)
    chosen: Optional[str] = None
    reason: str = ""
    predicted_finish_sim: Optional[float] = None


# ======================================================================
# Movement
# ======================================================================
class RouteUpdate(Base):
    """ROUTE_UPDATE"""
    worker_id: str
    task_id: Optional[str] = None
    path: list[str]
    distance_m: float
    time_s: float
    cost: float                         # alpha*L + beta*G + gamma*K
    congestion_cost: float = 0.0
    risk_cost: float = 0.0
    reason: str = "INITIAL"             # INITIAL | CONGESTION | BLOCKED | CONFLICT | DEADLOCK


class MovementIntent(Base):
    """MOVEMENT_INTENT: shared with the k nearest movers (QoS 0)."""
    worker_id: str
    from_node: str
    next_nodes: list[str] = Field(default_factory=list)
    speed_mps: float = 0.0
    priority: Priority = Priority.NORMAL
    sim_time: float


class MovementAlert(Base):
    """MOVEMENT_ALERT / DEADLOCK_RESOLVED"""
    alert_id: str
    node: str
    worker_ids: list[str]
    kind: str                           # CONFLICT | YIELD | BLOCKED | STOPPED | DEADLOCK | BACKOFF
    severity: Severity = Severity.WARNING


# ======================================================================
# Inventory
# ======================================================================
class InventoryEvent(Base):
    """INVENTORY_RESERVED / BOUND / RELEASED / PICKED"""
    txn_id: str
    txn_type: InventoryTxnType
    sku: str
    location_id: Optional[str] = None   # None for SKU-level soft reservations
    to_location: Optional[str] = None   # PICK / RETURN / MOVE destination (tote, staging...)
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
    minutes_to_stockout: Optional[float] = None


class ShortPick(Base):
    """SHORT_PICK: less stock at the location than expected."""
    task_id: str
    zone: ZoneId
    sku: str
    location_id: str
    expected: int
    found: int
    rebound_location: Optional[str] = None
    new_task_id: Optional[str] = None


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
    scope: str = "global"               # "global", a zone id or a resource type
    profile: str = "default"
    version: int


class SystemStatus(Base):
    """SYSTEM_STATUS (retained)"""
    coordinator: AgentMode
    bus_ok: bool = True
    database_ok: bool = True
    agents_online: int = 0
    agents_total: int = 0
    controller: Controller = Controller.BIOHIVE
    sim_time: float


class SimCommand(Base):
    """SIM_COMMAND: dashboard simulation controls and fault injection."""
    command: str = Field(pattern=(
        "^(GENERATE_ORDERS|ADD_WORKER|REMOVE_WORKER|MOVE_WORKER|RAISE_WORKLOAD|FORCE_CONGESTION|"
        "CLEAR_CONGESTION|BLOCK_AISLE|UNBLOCK_AISLE|MAKE_UNAVAILABLE|RESTORE|DISCONNECT_COORDINATOR|"
        "DISCONNECT_ZONE|RECONNECT|PARTITION|HEAL|SET_MESSAGE_LOSS|SET_DELAY|DATABASE_DOWN|"
        "DATABASE_UP|SHORT_STOCK|SET_SPEED|RESET)$"))
    params: dict[str, str | int | float | bool] = Field(default_factory=dict)


class Fact(Base):
    """A queued fact replayed after an outage through Ledger.report_fact (not a bus event)."""
    fact_type: FactType
    task_id: str
    worker_id: str
    line: Optional[int] = None
    quantity: int = 0
    sim_time: float
    idempotency_key: str

    @model_validator(mode="after")
    def _qty(self) -> "Fact":
        if self.fact_type == FactType.LINE_PICKED and self.quantity <= 0:
            raise ValueError("LINE_PICKED needs quantity > 0")
        return self


# ======================================================================
# Event -> payload model registry
# ======================================================================
PAYLOAD_MODELS: dict[Event, type[Base]] = {
    Event.ORDER_RECEIVED: OrderPayload,
    Event.ORDER_ACCEPTED: OrderPayload,
    Event.ORDER_REJECTED: OrderPayload,
    Event.ORDER_CANCELLED: OrderPayload,
    Event.ORDER_PLAN: OrderPlan,
    Event.PRIORITY_UPDATE: PriorityUpdate,
    Event.RETURN_TO_STOCK_CREATED: ReturnToStockCreated,
    Event.TASK_CREATED: TaskCreated,
    Event.TASK_ADVERTISEMENT: TaskAdvertisement,
    Event.TASK_BID: TaskBid,
    Event.AWARD: Award,
    Event.CONFIRM: Confirm,
    Event.DECLINE: Decline,
    Event.BID_LOST: BidLost,
    Event.TASK_RESERVED: TaskReserved,
    Event.TASK_ACCEPTED: TaskAccepted,
    Event.TASK_PROGRESS: TaskProgress,
    Event.TASK_STATUS: TaskStatus,
    Event.TASK_COMPLETED: TaskCompleted,
    Event.TASK_FAILED: TaskFailed,
    Event.TASK_CANCELLED: TaskCancelled,
    Event.LEASE_RENEWED: LeaseEvent,
    Event.LEASE_EXPIRED: LeaseEvent,
    Event.CONGESTION: Signal,
    Event.CONGESTION_CLEARED: Signal,
    Event.WORKLOAD_SPIKE: Signal,
    Event.WORKLOAD_NORMAL: Signal,
    Event.LOW_STOCK: Signal,
    Event.EQUIPMENT_FAILURE: Signal,
    Event.AISLE_BLOCKED: Signal,
    Event.ASSISTANCE_REQUEST: AssistanceRequest,
    Event.ASSISTANCE_OFFER: AssistanceOffer,
    Event.WORKER_STATUS: WorkerStatusMsg,
    Event.WORKER_OFFLINE: WorkerStatusMsg,
    Event.WORKER_LOCATION: WorkerLocation,
    Event.WORKER_LOANED: WorkerLoan,
    Event.WORKER_RETURNED: WorkerLoan,
    Event.RESOURCE_HEARTBEAT: ResourceHeartbeat,
    Event.ZONE_STATUS: ZoneStatus,
    Event.ZONE_MODE_CHANGED: ZoneModeChanged,
    Event.FORECAST_UPDATE: ForecastUpdate,
    Event.AGENT_HEARTBEAT: AgentHeartbeat,
    Event.ESCALATED: Escalated,
    Event.ARBITRATION_DECISION: ArbitrationDecision,
    Event.DECISION_RECORD: DecisionRecord,
    Event.ROUTE_UPDATE: RouteUpdate,
    Event.MOVEMENT_INTENT: MovementIntent,
    Event.MOVEMENT_ALERT: MovementAlert,
    Event.DEADLOCK_RESOLVED: MovementAlert,
    Event.INVENTORY_RESERVED: InventoryEvent,
    Event.INVENTORY_BOUND: InventoryEvent,
    Event.INVENTORY_RELEASED: InventoryEvent,
    Event.INVENTORY_PICKED: InventoryEvent,
    Event.INVENTORY_ALERT: InventoryAlert,
    Event.SHORT_PICK: ShortPick,
    Event.FULFILMENT_PROGRESS: FulfilmentProgress,
    Event.FULFILMENT_COMPLETE: FulfilmentProgress,
    Event.SAFETY_STOP: SafetyCommand,
    Event.SAFETY_CLEAR: SafetyCommand,
    Event.CONFIG_UPDATED: ConfigUpdated,
    Event.SYSTEM_STATUS: SystemStatus,
    Event.SIM_COMMAND: SimCommand,
}

__all__ = [n for n, v in list(globals().items())
           if isinstance(v, type) and issubclass(v, Base)] + ["PAYLOAD_MODELS"]
