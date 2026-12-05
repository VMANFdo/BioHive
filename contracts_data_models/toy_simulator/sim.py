"""Simulation: builds the whole simulated warehouse and steps time forward.

    sim = Simulation("biohive.db")            # database must exist: python seed.py biohive.db
    sim.backend.submit_order("ORD-1024", [("SKU-101", 2), ("SKU-205", 1), ("SKU-310", 3)], Priority.HIGH)
    sim.run_until(lambda: sim.order_status("ORD-1024") == "READY_FOR_DISPATCH")
    sim.command("MAKE_UNAVAILABLE", worker_id="W1")      # what the dashboard's simulation controls will send
"""
from __future__ import annotations

from typing import Callable, Iterable

from biohive_contracts import Event, SafetyScope, ZoneId
from biohive_contracts.models import SafetyCommand, SimCommand

from .agent_base import BaseAgent
from .backend_stub import BackendStub
from .bus import InMemoryBus
from .clock import SimClock
from .sim_worker import SimWorker
from .taskdb import connect
from .world import World
from .zone_agent_stub import ZoneAgentStub


class Simulation:
    def __init__(self, db_path: str, deaf_workers: Iterable[str] = (), pick_scale: float = 0.1):
        self.db_path = db_path
        self.clock = SimClock()
        self.bus = InMemoryBus(self.clock)
        self.con = connect(db_path)
        self.world = World(self.con)

        self.backend = BackendStub(db_path, self.bus, self.clock)
        self.zones = {z: ZoneAgentStub(z.value, db_path, self.bus, self.clock, self.world) for z in ZoneId}
        rows = self.con.execute(
            "SELECT w.worker_id, w.resource_type, w.home_zone, w.capabilities, w.speed_mps, "
            "s.location_node, s.battery FROM workers w JOIN worker_status s USING(worker_id) ORDER BY w.worker_id").fetchall()
        deaf = set(deaf_workers)
        self.workers = {r["worker_id"]: SimWorker(dict(r), self.bus, self.clock, self.world,
                                                  deaf=r["worker_id"] in deaf, pick_scale=pick_scale) for r in rows}
        self.console = BaseAgent("dashboard", self.bus, self.clock)     # sends simulation commands

        self.agents = [self.backend, *self.zones.values(), *self.workers.values()]
        for w in self.workers.values():
            w.announce()
        self.bus.pump()

    # ---- time
    def step(self, dt: float = 1.0) -> None:
        self.clock.advance(dt)
        for a in self.agents:
            a.tick(dt)
        self.bus.pump()

    def run(self, seconds: float, dt: float = 1.0) -> None:
        for _ in range(int(seconds / dt)):
            self.step(dt)

    def run_until(self, predicate: Callable[[], bool], timeout: float = 300.0, dt: float = 1.0) -> bool:
        waited = 0.0
        while waited < timeout:
            if predicate():
                return True
            self.step(dt)
            waited += dt
        return predicate()

    # ---- controls and queries
    def command(self, command: str, **params) -> None:
        self.console.send(Event.SIM_COMMAND, SimCommand(command=command, params=params))
        self.bus.pump()

    def safety_stop(self, scope: SafetyScope, target: str | None = None, reason: str = "MANUAL") -> None:
        self.console.send(Event.SAFETY_STOP, SafetyCommand(scope=scope, target=target, reason=reason))
        self.bus.pump()

    def safety_clear(self, scope: SafetyScope, target: str | None = None, reason: str = "MANUAL") -> None:
        self.console.send(Event.SAFETY_CLEAR, SafetyCommand(scope=scope, target=target, reason=reason))
        self.bus.pump()

    def order_status(self, order_id: str) -> str | None:
        r = self.con.execute("SELECT status FROM orders WHERE order_id=?", (order_id,)).fetchone()
        return r["status"] if r else None

    def task_states(self, order_id: str | None = None) -> dict[str, str]:
        q, args = "SELECT task_id, state FROM tasks", ()
        if order_id:
            q, args = q + " WHERE order_id=?", (order_id,)
        return {r["task_id"]: r["state"] for r in self.con.execute(q + " ORDER BY task_id", args)}

    def holder_of(self, task_id: str) -> str | None:
        r = self.con.execute("SELECT worker_id FROM task_assignments WHERE task_id=? AND released_at IS NULL", (task_id,)).fetchone()
        return r["worker_id"] if r else None
