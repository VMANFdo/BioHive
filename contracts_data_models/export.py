"""Generate example messages and JSON Schemas from the models.

    python export.py

Writes:
  fixtures/<EVENT>.json   one valid example envelope per event (use as test data / mocks)
  schemas/<Model>.json    JSON Schema per payload model + envelope.json
  schemas/events.json     event -> payload model name -> topic, qos, retain
For the React dashboard:  npx json-schema-to-typescript schemas/*.json -o types/
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from biohive_contracts import topics
from biohive_contracts.enums import (
    AgentState, Capability, Event, InventoryTxnType, Priority, SafetyScope, Severity,
    SignalType, TaskState, WorkerStatus, ZoneId,
)
from biohive_contracts.envelope import Envelope, make_envelope
from biohive_contracts.models import (
    PAYLOAD_MODELS, AgentHeartbeat, AssistanceOffer, AssistanceRequest, ConfigUpdated,
    FulfilmentProgress, InventoryAlert, InventoryEvent, MovementAlert, MovementIntent,
    OrderLine, OrderPayload, OrderPlan, PickedLine, PlannedTask, RouteUpdate, SafetyCommand,
    ScoreTerms, Signal, SimCommand, SystemStatus, TaskAccepted, TaskAdvertisement, TaskBid,
    TaskCancelled, TaskCompleted, TaskCreated, TaskFailed, TaskReserved, TaskStatus,
    WorkerLocation, WorkerStatusMsg, ZoneStatus,
)

HERE = Path(__file__).parent
T0 = datetime(2026, 12, 1, 17, 26, 0, tzinfo=timezone.utc)
LEASE = T0 + timedelta(seconds=10)

ORDER = OrderPayload(order_id="ORD-1024", priority=Priority.HIGH, due_at=T0 + timedelta(minutes=30), items=[
    OrderLine(sku="SKU-101", quantity=2), OrderLine(sku="SKU-205", quantity=1), OrderLine(sku="SKU-310", quantity=3)])
SIGNAL = Signal(signal_id="SIG-0007", signal=SignalType.CONGESTION, zone=ZoneId.C, severity=Severity.WARNING,
                aisle="C-04", value=0.90, activation_threshold=0.85, recovery_threshold=0.60, activated_at=T0, ttl_s=60)
WORKER = WorkerStatusMsg(worker_id="W7", zone=ZoneId.C, location="C-HUB", status=WorkerStatus.AVAILABLE,
                         current_workload=0.40, capabilities=[Capability.PICKING, Capability.PACKING], last_updated=T0)
INV = InventoryEvent(txn_id="TXN-0001", txn_type=InventoryTxnType.RESERVE, sku="SKU-205", location_id="C-02-R03",
                     quantity=1, order_id="ORD-1024", task_id="TASK-502")
PROGRESS = FulfilmentProgress(order_id="ORD-1024", completed_tasks=2, total_tasks=3, zones_done=[ZoneId.A, ZoneId.C],
                              missing_skus=["SKU-310"])

# event -> (sender, correlation id, payload, zone for zone-scoped topics)
EXAMPLES = {
    Event.ORDER_RECEIVED: ("order-manager", "ORD-1024", ORDER, None),
    Event.ORDER_ACCEPTED: ("order-manager", "ORD-1024", ORDER, None),
    Event.ORDER_REJECTED: ("order-manager", "ORD-1025", OrderPayload(order_id="ORD-1025", reason="UNKNOWN_SKU: SKU-999"), None),
    Event.ORDER_CANCELLED: ("order-manager", "ORD-1024", OrderPayload(order_id="ORD-1024", reason="CUSTOMER_REQUEST"), None),
    Event.ORDER_PLAN: ("global-coordinator", "ORD-1024", OrderPlan(
        order_id="ORD-1024", priority=Priority.HIGH, zones=[ZoneId.A, ZoneId.C, ZoneId.D], tasks=[
            PlannedTask(task_id="TASK-501", zone=ZoneId.A, location_id="A-01-R01", graph_node="A-01", sku="SKU-101", quantity=2),
            PlannedTask(task_id="TASK-502", zone=ZoneId.C, location_id="C-02-R03", graph_node="C-02", sku="SKU-205", quantity=1),
            PlannedTask(task_id="TASK-503", zone=ZoneId.D, location_id="D-01-R02", graph_node="D-01", sku="SKU-310", quantity=3)]), None),
    Event.TASK_CREATED: ("global-coordinator", "ORD-1024", TaskCreated(
        task_id="TASK-502", order_id="ORD-1024", owner_zone=ZoneId.C, location_id="C-02-R03", graph_node="C-02",
        sku="SKU-205", quantity=1, priority=Priority.HIGH), None),
    Event.TASK_ADVERTISEMENT: ("zone-agent-C", "TASK-501", TaskAdvertisement(
        task_id="TASK-501", source_zone=ZoneId.C, location="C-04", priority=Priority.HIGH, estimated_duration=8,
        required_capabilities=[Capability.PICKING], assistance_required=1, deadline=T0 + timedelta(minutes=14)), None),
    Event.TASK_BID: ("zone-agent-A", "TASK-501", TaskBid(
        bid_id="BID-0031", task_id="TASK-501", bidder_zone=ZoneId.A, worker_id="W1", score=0.31,
        terms=ScoreTerms(distance=0.40, workload=0.20, congestion=0.10, suitability=0.05), eta_s=42), None),
    Event.TASK_RESERVED: ("zone-agent-C", "TASK-501", TaskReserved(
        task_id="TASK-501", reservation_id="RSV-0009", worker_id="W1", worker_zone=ZoneId.A, owner_zone=ZoneId.C,
        lease_expires_at=LEASE, losing_bids=["BID-0032"]), None),
    Event.TASK_ACCEPTED: ("zone-agent-A", "TASK-501", TaskAccepted(
        task_id="TASK-501", reservation_id="RSV-0009", worker_id="W1", accepted_at=T0 + timedelta(seconds=3)), None),
    Event.TASK_STATUS: ("zone-agent-A", "TASK-501", TaskStatus(
        task_id="TASK-501", state=TaskState.IN_PROGRESS, worker_id="W1", progress=0.4), None),
    Event.TASK_COMPLETED: ("zone-agent-A", "ORD-1024", TaskCompleted(
        task_id="TASK-501", order_id="ORD-1024", worker_id="W1", zone=ZoneId.A,
        picked=[PickedLine(sku="SKU-101", quantity=2)], duration_s=95.5), None),
    Event.TASK_FAILED: ("zone-agent-A", "TASK-501", TaskFailed(
        task_id="TASK-501", reason="REASSIGN_LIMIT_REACHED", reassign_count=3), None),
    Event.TASK_CANCELLED: ("task-lifecycle", "ORD-1024", TaskCancelled(task_id="TASK-501", reason="ORDER_CANCELLED"), None),
    Event.CONGESTION: ("zone-agent-C", "SIG-0007", SIGNAL, "C"),
    Event.CONGESTION_CLEARED: ("zone-agent-C", "SIG-0007", SIGNAL.model_copy(update={
        "signal_id": "SIG-0008", "signal": SignalType.CONGESTION_CLEARED, "severity": Severity.INFO, "value": 0.55,
        "clears_signal_id": "SIG-0007"}), "C"),
    Event.WORKLOAD_SPIKE: ("zone-agent-C", "SIG-0009", Signal(
        signal_id="SIG-0009", signal=SignalType.WORKLOAD_SPIKE, zone=ZoneId.C, severity=Severity.CRITICAL, value=0.92,
        activation_threshold=0.80, activated_at=T0, ttl_s=60), "C"),
    Event.LOW_STOCK: ("zone-agent-C", "SIG-0010", Signal(
        signal_id="SIG-0010", signal=SignalType.LOW_STOCK, zone=ZoneId.C, sku="SKU-205", value=12,
        activation_threshold=8, activated_at=T0, ttl_s=300), "C"),
    Event.EQUIPMENT_FAILURE: ("zone-agent-A", "SIG-0011", Signal(
        signal_id="SIG-0011", signal=SignalType.EQUIPMENT_FAILURE, zone=ZoneId.A, resource_id="R1",
        severity=Severity.CRITICAL, activated_at=T0, ttl_s=300), "A"),
    Event.ASSISTANCE_REQUEST: ("zone-agent-C", "REQ-0004", AssistanceRequest(
        request_id="REQ-0004", zone=ZoneId.C, task_ids=["TASK-501", "TASK-504"], workers_needed=2), "C"),
    Event.ASSISTANCE_OFFER: ("zone-agent-A", "REQ-0004", AssistanceOffer(
        request_id="REQ-0004", from_zone=ZoneId.A, worker_ids=["W1", "W2"]), "C"),
    Event.WORKER_STATUS: ("worker-manager", "W7", WORKER, None),
    Event.WORKER_OFFLINE: ("worker-manager", "W7", WORKER.model_copy(update={"status": WorkerStatus.OFFLINE}), None),
    Event.WORKER_LOCATION: ("simulator", "W7", WorkerLocation(worker_id="W7", node="C-02", x=6.0, y=45.0, speed_mps=1.2, timestamp=T0), None),
    Event.ZONE_STATUS: ("zone-agent-C", None, ZoneStatus(
        zone=ZoneId.C, state=AgentState.ONLINE, workload=0.72, pending_tasks=6, active_tasks=3, workers_total=4,
        workers_available=1, active_signals=["SIG-0007"], last_updated=T0), "C"),
    Event.AGENT_HEARTBEAT: ("zone-agent-C", None, AgentHeartbeat(agent_id="zone-agent-C", zone=ZoneId.C, timestamp=T0), None),
    Event.ROUTE_UPDATE: ("movement-engine", "TASK-501", RouteUpdate(
        worker_id="W1", task_id="TASK-501", path=["A-HUB", "C-HUB", "C-02"], distance_m=56.0, cost=71.4,
        congestion_cost=15.4, reason="CONGESTION"), None),
    Event.MOVEMENT_INTENT: ("simulator", "W1", MovementIntent(
        worker_id="W1", from_node="A-HUB", to_node="C-HUB", speed_mps=1.2), None),
    Event.MOVEMENT_ALERT: ("movement-engine", None, MovementAlert(
        alert_id="MVA-0002", node="C-04", worker_ids=["W3", "W9"], kind="YIELD"), None),
    Event.INVENTORY_RESERVED: ("inventory-manager", "ORD-1024", INV, None),
    Event.INVENTORY_RELEASED: ("inventory-manager", "ORD-1024", INV.model_copy(update={"txn_type": InventoryTxnType.RELEASE}), None),
    Event.INVENTORY_PICKED: ("inventory-manager", "ORD-1024", INV.model_copy(update={"txn_type": InventoryTxnType.PICK}), None),
    Event.INVENTORY_ALERT: ("inventory-manager", None, InventoryAlert(
        sku="SKU-205", location_id="C-02-R03", zone=ZoneId.C, available=7, threshold=8), "C"),
    Event.FULFILMENT_PROGRESS: ("fulfilment-manager", "ORD-1024", PROGRESS, None),
    Event.FULFILMENT_COMPLETE: ("fulfilment-manager", "ORD-1024", PROGRESS.model_copy(update={
        "completed_tasks": 3, "zones_done": [ZoneId.A, ZoneId.C, ZoneId.D], "missing_skus": []}), None),
    Event.SAFETY_STOP: ("safety-layer", None, SafetyCommand(scope=SafetyScope.AISLE, target="C-04", reason="SENSOR_UNCERTAIN"), None),
    Event.SAFETY_CLEAR: ("safety-layer", None, SafetyCommand(scope=SafetyScope.AISLE, target="C-04", reason="SENSOR_OK"), None),
    Event.CONFIG_UPDATED: ("config-service", None, ConfigUpdated(key="w_distance", value=0.4, version=2), None),
    Event.SYSTEM_STATUS: ("global-coordinator", None, SystemStatus(
        coordinator=AgentState.ONLINE, agents_online=4, agents_total=4, timestamp=T0), None),
    Event.SIM_COMMAND: ("dashboard", None, SimCommand(command="FORCE_CONGESTION", params={"aisle": "C-04", "occupancy": 0.9}), None),
}


def main() -> None:
    missing = set(Event) - set(EXAMPLES)
    assert not missing, f"no example for: {sorted(missing)}"

    (HERE / "fixtures").mkdir(exist_ok=True)
    (HERE / "schemas").mkdir(exist_ok=True)

    catalogue = {}
    for event, (sender, corr, payload, zone) in EXAMPLES.items():
        env = make_envelope(event, sender, payload, correlation_id=corr, now=T0)
        env = env.model_copy(update={"message_id": f"MSG-FIXTURE-{event.value}"})
        (HERE / "fixtures" / f"{event.value}.json").write_text(env.model_dump_json(indent=2) + "\n")
        topic = topics.topic_for(event, "{zone}", "{key}")
        catalogue[event.value] = {
            "payload_model": PAYLOAD_MODELS[event].__name__,
            "topic": topic, "qos": topics.qos_for(event),
            "retain": topics.retain_for(event), "ttl_s": topics.ttl_for(event),
        }

    for model in {m for m in PAYLOAD_MODELS.values()}:
        (HERE / "schemas" / f"{model.__name__}.json").write_text(json.dumps(model.model_json_schema(), indent=2) + "\n")
    (HERE / "schemas" / "Envelope.json").write_text(json.dumps(Envelope.model_json_schema(), indent=2) + "\n")
    (HERE / "schemas" / "events.json").write_text(json.dumps(catalogue, indent=2) + "\n")
    print(f"wrote {len(EXAMPLES)} fixtures and {len(set(PAYLOAD_MODELS.values())) + 2} schemas")


if __name__ == "__main__":
    main()
