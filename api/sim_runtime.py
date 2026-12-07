"""Dashboard-facing runtime adapter around the authoritative biohive_sim.Simulation.

Translates simulation state, seeded warehouse layout, KPIs, and bus events into
JSON-safe snapshots without duplicating simulation logic or modifying existing modules.
"""
from __future__ import annotations

import json
import math
import threading
from dataclasses import dataclass
from typing import Any, Callable, Optional

from biohive_contracts import Config, Controller, Event, Priority, SafetyScope, ZoneId
from biohive_sim.scenarios import C_SKUS, ORD_1024, SCENARIOS
from biohive_sim.sim import Simulation

from .movement_guard import MovementConflictGuard
from .safety_layer import IndependentSafetyLayer

TELEMETRY_EVENTS = {
    Event.WORKER_LOCATION.value,
    Event.MOVEMENT_INTENT.value,
    Event.AGENT_HEARTBEAT.value,
    Event.RESOURCE_HEARTBEAT.value,
    Event.FORECAST_UPDATE.value,
}


def _clean_json(val: Any) -> Any:
    """Recursively convert NaN/Inf floats to None for strict RFC-8259 JSON serialization."""
    if isinstance(val, float):
        return None if (math.isnan(val) or math.isinf(val)) else val
    if isinstance(val, dict):
        return {k: _clean_json(v) for k, v in val.items()}
    if isinstance(val, (list, tuple)):
        return [_clean_json(v) for v in val]
    return val


@dataclass
class ScheduledAction:
    at_sim_time: float
    fn: Callable[[Simulation, "TwinSimulationRuntime"], None]
    description: str


class TwinSimulationRuntime:
    """Thread-safe wrapper owning a live Simulation instance for the dashboard API."""

    def __init__(
        self,
        seed: int = 7,
        controller: str = Controller.BIOHIVE.value,
        layout: str = "star",
    ):
        self._lock = threading.RLock()
        self.running: bool = False
        self.speed: float = 1.0
        self.layout_name: str = layout if layout in ("star", "loops") else "star"
        self.active_scenario: Optional[str] = None
        self._scheduled: list[ScheduledAction] = []
        self._init_sim(seed=seed, controller=controller, layout=self.layout_name)

    def _init_sim(self, seed: int, controller: str, layout: str, deaf_workers: tuple[str, ...] = (), bus_loss: float = 0.0) -> None:
        cfg = Config(overrides={"layout": layout})
        self.sim = Simulation(
            seed=seed,
            controller=Controller(controller),
            config=cfg,
            deaf_workers=deaf_workers,
            bus_loss=bus_loss,
        )
        self.safety = IndependentSafetyLayer(self.sim)
        self.movement = MovementConflictGuard(self.sim, self.safety)
        self._scheduled.clear()

    # ------------------------------------------------------------ playback & reset
    def start(self) -> dict:
        with self._lock:
            self.running = True
            return self.snapshot()

    def pause(self) -> dict:
        with self._lock:
            self.running = False
            return self.snapshot()

    def resume(self) -> dict:
        with self._lock:
            self.running = True
            return self.snapshot()

    def set_speed(self, speed: float) -> dict:
        with self._lock:
            self.speed = max(0.25, min(16.0, float(speed)))
            return self.snapshot()

    def reset(
        self,
        seed: Optional[int] = None,
        controller: Optional[str] = None,
        layout: Optional[str] = None,
    ) -> dict:
        with self._lock:
            self.running = False
            self.active_scenario = None
            new_seed = self.sim.seed if seed is None else int(seed)
            new_ctrl = self.sim.controller.value if controller is None else str(controller)
            new_layout = self.layout_name if layout is None else str(layout)
            if new_layout not in ("star", "loops"):
                new_layout = "star"
            self.layout_name = new_layout
            self._init_sim(seed=new_seed, controller=new_ctrl, layout=new_layout)
            return self.snapshot()

    def step(self, dt: float = 1.0) -> dict:
        with self._lock:
            self.movement.before_tick()
            # Run scheduled scenario actions whose time has arrived
            now = self.sim.clock.now()
            due = [a for a in self._scheduled if a.at_sim_time <= now + 1e-6]
            if due:
                self._scheduled = [a for a in self._scheduled if a.at_sim_time > now + 1e-6]
                for action in due:
                    action.fn(self.sim, self)
            self.sim.step(dt)
            return self.snapshot()

    # ------------------------------------------------------------ orders & commands
    def submit_order(
        self,
        order_id: Optional[str],
        lines: list[tuple[str, int]],
        priority: str = "NORMAL",
        prefer_zones: Optional[list[str]] = None,
        due_in_s: Optional[float] = None,
    ) -> dict:
        with self._lock:
            if not order_id:
                self.sim._order_n += 1
                order_id = f"ORD-{2000 + self.sim._order_n}"
            ok, reason = self.sim.submit_order(
                order_id,
                [(sku, int(qty)) for sku, qty in lines],
                Priority(priority),
                prefer_zones=prefer_zones,
                due_in_s=due_in_s,
            )
            return {"ok": ok, "order_id": order_id, "reason": reason, "snapshot": self.snapshot()}

    def submit_random_order(self) -> dict:
        with self._lock:
            ok, reason = self.sim.random_order()
            return {"ok": ok, "reason": reason, "snapshot": self.snapshot()}

    def cancel_order(self, order_id: str) -> dict:
        with self._lock:
            returns = self.sim.cancel_order(order_id)
            return {"ok": True, "order_id": order_id, "returns": returns, "snapshot": self.snapshot()}

    def command(self, command: str, params: Optional[dict[str, Any]] = None) -> dict:
        with self._lock:
            p = params or {}
            if command == "SAFETY_STOP":
                rec = self.safety.trigger_stop(
                    p.get("scope", "ALL"),
                    p.get("target"),
                    str(p.get("reason", "OPERATOR_SAFETY_STOP")),
                )
                return {"ok": True, "safety": rec, "snapshot": self.snapshot()}
            if command == "SAFETY_CLEAR":
                cleared = self.safety.clear_stop(
                    stop_id=p.get("stop_id"),
                    scope=p.get("scope"),
                    target=p.get("target"),
                    reason=str(p.get("reason", "HAZARD_CLEARED")),
                )
                return {"ok": True, "cleared": cleared, "snapshot": self.snapshot()}
            self.sim.command(command, **p)
            return {"ok": True, "command": command, "snapshot": self.snapshot()}

    def launch_scenario(
        self,
        scenario_name: str,
        seed: Optional[int] = None,
        controller: Optional[str] = None,
        auto_start: bool = True,
    ) -> dict:
        """Initialize a repository scenario for live tick-by-tick visualization in 3D."""
        with self._lock:
            if scenario_name not in SCENARIOS:
                raise ValueError(f"Unsupported scenario: {scenario_name}")
            use_seed = self.sim.seed if seed is None else int(seed)
            use_ctrl = self.sim.controller.value if controller is None else str(controller)
            layout = "loops" if scenario_name == "congestion-loops" else self.layout_name
            deaf = ("W1", "R1", "R2") if scenario_name == "lease-expiry" else ()
            loss = 0.2 if scenario_name == "message-loss" else 0.0

            self.layout_name = layout
            self._init_sim(seed=use_seed, controller=use_ctrl, layout=layout, deaf_workers=deaf, bus_loss=loss)
            self.active_scenario = scenario_name

            if scenario_name == "happy":
                self.sim.submit_order("ORD-1024", ORD_1024, "HIGH")
            elif scenario_name == "workload-spike":
                for i in range(15):
                    self.sim.submit_order(f"ORD-{3000 + i}", [(C_SKUS[i % 4], 1)], "NORMAL", prefer_zones=["C"], due_in_s=120)
            elif scenario_name == "congestion":
                self.sim.command("FORCE_CONGESTION", aisle="C-04", occupancy=0.95)
                self._scheduled.append(ScheduledAction(10.0, lambda s, r: [
                    s.submit_order(f"ORD-{3100 + i}", [("SKU-340", 1)], "NORMAL", prefer_zones=["C"]) for i in range(4)
                ], "Submit zone-C orders under congestion"))
                self._scheduled.append(ScheduledAction(40.0, lambda s, r: s.command("CLEAR_CONGESTION", aisle="C-04"), "Clear C-04 congestion"))
            elif scenario_name == "worker-failure":
                self.sim.submit_order("ORD-1024", ORD_1024, "HIGH")
                def _crash_holder(s: Simulation, r: TwinSimulationRuntime) -> None:
                    holder = s.holder_of("TASK-501") or "W1"
                    s.command("MAKE_UNAVAILABLE", worker_id=holder)
                self._scheduled.append(ScheduledAction(5.0, _crash_holder, "Crash TASK-501 worker"))
            elif scenario_name == "lease-expiry":
                self.sim.submit_order("ORD-1024", ORD_1024, "HIGH")
            elif scenario_name == "stock-conflict":
                for i in range(3):
                    self.sim.submit_order(f"ORD-{2100 + i}", [("SKU-101", 30)], "NORMAL")
            elif scenario_name == "coordinator-failure":
                for i in range(6):
                    self.sim.submit_order(f"ORD-{2200 + i}", [(C_SKUS[i % 4], 1), ("SKU-101", 1)], "NORMAL")
                self._scheduled.append(ScheduledAction(3.0, lambda s, r: s.command("DISCONNECT_COORDINATOR"), "Disconnect coordinator"))
                self._scheduled.append(ScheduledAction(4.0, lambda s, r: [
                    s.submit_order(f"ORD-{2300 + i}", [("SKU-120", 1)], "NORMAL") for i in range(3)
                ], "Submit orders during coordinator outage"))
                self._scheduled.append(ScheduledAction(45.0, lambda s, r: s.command("RECONNECT"), "Reconnect coordinator"))
            elif scenario_name == "zone-failure":
                self.sim.command("DISCONNECT_ZONE", zone="C")
                for i in range(4):
                    self.sim.submit_order(f"ORD-{2400 + i}", [(C_SKUS[i % 4], 1)], "NORMAL", prefer_zones=["C"])
                self._scheduled.append(ScheduledAction(55.0, lambda s, r: s.command("RECONNECT", zone="C"), "Reconnect zone C"))
            elif scenario_name == "short-pick":
                self.sim.submit_order("ORD-1024", ORD_1024, "HIGH")
                self.sim.step()
                loc = self.sim.db.scalar("SELECT location_id FROM tasks WHERE order_id = 'ORD-1024' AND sku = 'SKU-310'")
                if loc:
                    self.sim.command("SHORT_STOCK", sku="SKU-310", location=loc, missing=2)
            elif scenario_name == "cancellation":
                self.sim.submit_order("ORD-1024", ORD_1024, "HIGH")
                self._scheduled.append(ScheduledAction(22.0, lambda s, r: s.cancel_order("ORD-1024"), "Cancel ORD-1024 mid-pick"))
            elif scenario_name == "database-down":
                self.sim.submit_order("ORD-1024", ORD_1024, "HIGH")
                self._scheduled.append(ScheduledAction(8.0, lambda s, r: s.command("DATABASE_DOWN"), "Take ledger offline"))
                self._scheduled.append(ScheduledAction(38.0, lambda s, r: s.command("DATABASE_UP"), "Restore ledger"))
            elif scenario_name == "message-loss":
                for i in range(10):
                    self._scheduled.append(ScheduledAction(float(i * 4), lambda s, r: s.random_order(), f"Order {i + 1}"))
            elif scenario_name in ("random-load", "random-load-multiline"):
                max_l = 6 if scenario_name == "random-load-multiline" else 3
                for i in range(16):
                    self._scheduled.append(ScheduledAction(float(i * 5), lambda s, r, ml=max_l: s.random_order(max_lines=ml), f"Random order {i + 1}"))
            elif scenario_name == "urgent-preemption":
                workers = self.sim.db.scalar("SELECT COUNT(*) FROM workers WHERE home_zone = 'C'") or 5
                for i in range(int(workers)):
                    self.sim.submit_order(f"ORD-{4500 + i}", [(C_SKUS[i % 4], 1)], "NORMAL", prefer_zones=["C"])
                self._scheduled.append(ScheduledAction(3.0, lambda s, r: s.submit_order(
                    "ORD-4599", [("SKU-340", 1)], "URGENT", prefer_zones=["C"], due_in_s=60
                ), "Inject URGENT order"))
            elif scenario_name == "congestion-loops":
                self.sim.command("FORCE_CONGESTION", aisle="C-02", occupancy=0.95)
                for i in range(10):
                    sku = ["SKU-310", "SKU-340", "SKU-230"][i % 3]
                    self._scheduled.append(ScheduledAction(float(i * 5 + 2), lambda s, r, idx=i, k=sku: s.submit_order(
                        f"ORD-{3700 + idx}", [(k, 1)], "NORMAL", prefer_zones=["C"]
                    ), f"Loop order {i + 1}"))
                self._scheduled.append(ScheduledAction(65.0, lambda s, r: s.command("CLEAR_CONGESTION", aisle="C-02"), "Clear C-02 congestion"))
            else:
                # noisy-congestion / predictable-wave
                for i in range(8):
                    self._scheduled.append(ScheduledAction(float(i * 6), lambda s, r, idx=i: s.submit_order(
                        f"ORD-{4000 + idx}", [(C_SKUS[idx % 4], 1)], "NORMAL", prefer_zones=["C"], due_in_s=180
                    ), f"Wave order {i + 1}"))

            self.running = auto_start
            return self.snapshot()

    # ------------------------------------------------------------ queries
    def layout_payload(self) -> dict:
        with self._lock:
            zones = self.sim.db.all("SELECT zone_id, name, neighbors FROM zones ORDER BY zone_id")
            locations = self.sim.db.all(
                "SELECT location_id, zone_id, type, parent_id, graph_node, x, y, capacity, restricted, passing_node "
                "FROM locations ORDER BY location_id"
            )
            edges = self.sim.db.all(
                "SELECT from_node, to_node, distance_m, width_m, narrow, one_way, restricted, allowed_types "
                "FROM location_edges ORDER BY from_node, to_node"
            )
            products = self.sim.db.all("SELECT sku, name, weight_kg, sku_class, reorder_min FROM products ORDER BY sku")
            inventory = self.sim.db.all(
                "SELECT sku, location_id, on_hand, reserved FROM inventory "
                "WHERE location_id NOT LIKE 'TOTE-%' ORDER BY location_id, sku"
            )
            return {
                "layout": self.layout_name,
                "zones": zones,
                "locations": locations,
                "edges": edges,
                "products": products,
                "inventory": inventory,
                "scenarios": sorted(SCENARIOS.keys()),
                "controllers": [c.value for c in Controller],
            }

    def snapshot(self) -> dict:
        with self._lock:
            now = self.sim.clock.now()
            resources = []
            for wid in sorted(self.sim.resources):
                r = self.sim.resources[wid]
                nxt = r.path[0] if r.path else None
                x, y = self.sim.world.position(r.node, nxt, r.edge_progress)
                target = r.path[-1] if r.path else (r.task.graph_node if r.task else None)
                resources.append({
                    "worker_id": r.id,
                    "resource_type": r.rtype.value,
                    "home_zone": r.home_zone.value,
                    "zone": r.zone.value,
                    "status": r.status.value,
                    "phase": r.phase,
                    "alive": r.alive,
                    "node": r.node,
                    "next_node": nxt,
                    "edge_progress": round(r.edge_progress, 3),
                    "x": round(x, 3),
                    "y": round(y, 3),
                    "target_node": target,
                    "path": [r.node, *r.path] if r.path else [r.node],
                    "active_task_id": r.task.task_id if r.task else None,
                    "queued_task_id": r.queued[0].task_id if r.queued else None,
                    "batch_id": r.batch_id,
                    "battery": None if r.battery is None else round(r.battery, 4),
                    "load": round(r.load(), 4),
                    "speed_mps": r.speed,
                    "dist_m": round(r.dist_m, 2),
                    "busy_s": round(r.busy_s, 2),
                    "yields": r.stats.get("yields", 0),
                    "safety_stopped": self.safety.is_worker_frozen(r.id),
                    "yielding": r.id in self.movement.yielding_workers or now < r._yield_until,
                })

            aisles = []
            for aisle_id, cap in sorted(self.sim.world.capacity.items()):
                occ = self.sim.world.occupancy(aisle_id)
                zone_id = self.sim.world.zone_of.get(aisle_id, "A")
                z_agent = self.sim.zones.get(zone_id)
                congested = bool(z_agent and aisle_id in z_agent.signals.active_aisles)
                aisles.append({
                    "aisle_id": aisle_id,
                    "zone": zone_id,
                    "occupancy": round(occ, 4),
                    "capacity": cap,
                    "occupants": sorted(self.sim.world.occupants.get(aisle_id, set())),
                    "forced_occupancy": self.sim.world.forced.get(aisle_id),
                    "congested": congested,
                    "blocked": aisle_id in self.sim.world.blocked,
                    "narrow": aisle_id in self.movement.narrow_aisles,
                    "reserved_by": self.movement.slot_reservations.get(aisle_id),
                    "safety_stopped": self.safety.is_aisle_stopped(aisle_id),
                })

            zones = []
            for zid in sorted(self.sim.zones):
                z = self.sim.zones[zid]
                active_sigs = list(z.signals.active_aisles.keys())
                if z.signals.spike:
                    active_sigs.append("WORKLOAD_SPIKE")
                if z.signals.zone_cong:
                    active_sigs.append("ZONE_CONGESTION")
                for sku in z.signals.low_stock:
                    active_sigs.append(f"LOW_STOCK:{sku}")
                waiting = sum(1 for r in resources if r["zone"] == zid and r["active_task_id"] is None)
                pending_t = self.sim.db.scalar(
                    "SELECT COUNT(*) FROM tasks WHERE owner_zone = ? AND state IN ('AVAILABLE','ADVERTISED','BIDDING')",
                    (zid,),
                ) or 0
                active_t = self.sim.db.scalar(
                    "SELECT COUNT(*) FROM tasks WHERE owner_zone = ? AND state IN ('RESERVED','ACCEPTED','IN_PROGRESS','ON_HOLD')",
                    (zid,),
                ) or 0
                zones.append({
                    "zone_id": zid,
                    "mode": z.mode.value,
                    "alive": z.alive,
                    "load_now": round(z.load_now, 4),
                    "load_60": round(z.load_60, 4),
                    "load_300": round(z.load_300, 4),
                    "pending_tasks": int(pending_t),
                    "active_tasks": int(active_t),
                    "idle_workers": waiting,
                    "active_signals": active_sigs,
                    "loans_out": len(z.loans_out),
                    "help_given": z.cnet.help_given,
                    "custody_of": sorted(z.custody.keys()),
                })

            orders = self.sim.db.all(
                "SELECT o.order_id, o.priority, o.status, o.arrival_sim, o.due_sim, o.ready_sim, o.reason, "
                "(SELECT COUNT(*) FROM tasks t WHERE t.order_id = o.order_id) AS total_tasks, "
                "(SELECT COUNT(*) FROM tasks t WHERE t.order_id = o.order_id AND t.state = 'COMPLETED') AS completed_tasks "
                "FROM orders o ORDER BY o.arrival_sim DESC, o.order_id DESC LIMIT 40"
            )
            tasks = self.sim.db.all(
                "SELECT task_id, order_id, task_type, state, priority, owner_zone, location_id, graph_node, "
                "sku, quantity, remaining_qty, picked_qty, assigned_worker, batch_id, queued_after, updated_sim "
                "FROM tasks ORDER BY updated_sim DESC, task_id DESC LIMIT 80"
            )
            inventory = self.sim.db.all(
                "SELECT sku, location_id, on_hand, reserved FROM inventory "
                "WHERE location_id NOT LIKE 'TOTE-%' ORDER BY location_id, sku"
            )

            # Collect recent operational events (prioritizing non-telemetry + recent bus log)
            events: list[dict] = []
            for entry in reversed(self.sim.bus.log[-400:]):
                ev_name = entry.env.event.value
                if ev_name in TELEMETRY_EVENTS and len(events) >= 20:
                    continue
                payload = entry.env.payload
                events.append({
                    "message_id": entry.env.message_id,
                    "sim_time": round(entry.t, 3),
                    "event": ev_name,
                    "topic": entry.topic,
                    "sender": entry.env.sender,
                    "correlation_id": entry.env.correlation_id,
                    "dropped": entry.dropped,
                    "payload": payload,
                })
                if len(events) >= 80:
                    break

            kpis = _clean_json(self.sim.kpis())

            return _clean_json({
                "adapter": "python-live",
                "sim_time": round(now, 3),
                "running": self.running,
                "speed": self.speed,
                "seed": self.sim.seed,
                "controller": self.sim.controller.value,
                "layout": self.layout_name,
                "active_scenario": self.active_scenario,
                "coordinator": {
                    "alive": self.sim.coordinator.alive,
                    "mode": self.sim.coordinator.mode.value,
                },
                "ledger_available": self.sim.ledger.available,
                "bus": {
                    "down": getattr(self.sim.bus, "down", False),
                    "loss": getattr(self.sim.bus, "loss", 0.0),
                    "delay_s": getattr(self.sim.bus, "delay_s", 0.0),
                },
                "kpis": kpis,
                "zones": zones,
                "resources": resources,
                "aisles": aisles,
                "orders": orders,
                "tasks": tasks,
                "inventory": inventory,
                "safety": self.safety.state(),
                "movement": self.movement.state(),
                "events": events,
                "recent_decisions": [
                    json.loads(r["payload"])
                    for r in self.sim.db.all("SELECT payload FROM decision_records ORDER BY rowid DESC LIMIT 20")
                ],
            })
