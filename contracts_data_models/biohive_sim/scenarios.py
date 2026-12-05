"""Scenario scripts (component 17, spec §14 and §16.3). Each returns the finished Simulation.

    from biohive_sim.scenarios import SCENARIOS
    sim = SCENARIOS["workload-spike"](seed=1, controller="BIOHIVE")

Spec scenarios 1-8 plus the exception flows of §11. All are deterministic for a given seed.
"""
from __future__ import annotations

from typing import Callable

from biohive_contracts import Controller

from .sim import Simulation

ORD_1024 = [("SKU-101", 2), ("SKU-205", 1), ("SKU-310", 3)]
C_SKUS = ["SKU-205", "SKU-310", "SKU-340", "SKU-230"]      # all stocked in zone C


def happy(seed: int = 0, controller: str = "BIOHIVE", **kw) -> Simulation:
    """Scenario 1: new multi-zone order ORD-1024 (zones A, C, D)."""
    sim = Simulation(seed=seed, controller=controller, **kw)
    sim.submit_order("ORD-1024", ORD_1024, "HIGH")   # most stock first -> zones A, C, D
    sim.run_until(sim.all_orders_done, timeout=300)
    return sim


def workload_spike(seed: int = 0, controller: str = "BIOHIVE", n: int = 15, **kw) -> Simulation:
    """Scenario 2: 15 orders land in zone C; C advertises, neighbours bid, workers are loaned."""
    sim = Simulation(seed=seed, controller=controller, **kw)
    for i in range(n):
        sim.submit_order(f"ORD-{3000 + i}", [(C_SKUS[i % 4], 1)], "NORMAL", prefer_zones=["C"], due_in_s=120)
    sim.run_until(sim.all_orders_done, timeout=900)
    return sim


def congestion(seed: int = 0, controller: str = "BIOHIVE", **kw) -> Simulation:
    """Scenario 3: aisle C-04 at 90 % -> pressure field passes 0.85 -> CONGESTION; cleared after it drops."""
    sim = Simulation(seed=seed, controller=controller, **kw)
    sim.command("FORCE_CONGESTION", aisle="C-04", occupancy=0.95)
    sim.run(90)
    for i in range(4):
        sim.submit_order(f"ORD-{3100 + i}", [("SKU-340", 1)], "NORMAL", prefer_zones=["C"])
    sim.run(30)
    sim.command("CLEAR_CONGESTION", aisle="C-04")
    sim.run_until(sim.all_orders_done, timeout=600)
    sim.run(60)
    return sim


def worker_failure(seed: int = 0, controller: str = "BIOHIVE", **kw) -> Simulation:
    """Scenario 4: the worker holding TASK-501 disappears mid-task; lease/offline returns the task."""
    sim = Simulation(seed=seed, controller=controller, **kw)
    sim.submit_order("ORD-1024", ORD_1024, "HIGH")   # most stock first -> zones A, C, D
    sim.run_until(lambda: (sim.ledger.task("TASK-501") or {}).get("state") in ("ACCEPTED", "IN_PROGRESS"), timeout=60)
    victim = sim.holder_of("TASK-501")
    sim.victim = victim
    sim.command("MAKE_UNAVAILABLE", worker_id=victim)
    sim.run_until(sim.all_orders_done, timeout=600)
    return sim


def lease_expiry(seed: int = 0, controller: str = "BIOHIVE", **kw) -> Simulation:
    """Workers that never answer an AWARD (deaf): each RESERVED lease expires, the silent worker is
    excluded for that task and the task is reassigned (or advertised when no local worker is left)."""
    sim = Simulation(seed=seed, controller=controller, deaf_workers=("W1", "R1", "R2"), **kw)
    sim.submit_order("ORD-1024", ORD_1024, "HIGH")   # most stock first -> zones A, C, D
    sim.run_until(sim.all_orders_done, timeout=600)
    return sim


def stock_conflict(seed: int = 0, controller: str = "BIOHIVE", **kw) -> Simulation:
    """Three orders want 30 x SKU-101 but only 80 exist: the third is rejected, nothing is oversold."""
    sim = Simulation(seed=seed, controller=controller, **kw)
    sim.results = [sim.submit_order(f"ORD-{2100 + i}", [("SKU-101", 30)], "NORMAL") for i in range(3)]
    sim.run_until(sim.all_orders_done, timeout=900)
    return sim


def coordinator_failure(seed: int = 0, controller: str = "BIOHIVE", **kw) -> Simulation:
    """Scenario 5: coordinator crashes. Owned work continues (AUTONOMOUS); new orders wait as RESERVED."""
    sim = Simulation(seed=seed, controller=controller, **kw)
    for i in range(6):
        sim.submit_order(f"ORD-{2200 + i}", [(C_SKUS[i % 4], 1), ("SKU-101", 1)], "NORMAL")
    sim.run(2)
    sim.command("DISCONNECT_COORDINATOR")
    sim.outage_start = sim.clock.now()
    sim.eligible_at_failure = [r["task_id"] for r in sim.db.all(
        "SELECT task_id FROM tasks WHERE state NOT IN ('COMPLETED','CANCELLED','FAILED')")]
    for i in range(3):
        sim.submit_order(f"ORD-{2300 + i}", [("SKU-120", 1)], "NORMAL")
    sim.run(90)
    sim.outage_end = sim.clock.now()
    sim.command("RECONNECT")
    sim.run_until(sim.all_orders_done, timeout=900)
    return sim


def zone_failure(seed: int = 0, controller: str = "BIOHIVE", **kw) -> Simulation:
    """Zone agent C crashes: after custody_timeout_s its neighbour takes C's WAITING tasks."""
    sim = Simulation(seed=seed, controller=controller, **kw)
    sim.command("DISCONNECT_ZONE", zone="C")
    for i in range(4):
        sim.submit_order(f"ORD-{2400 + i}", [(C_SKUS[i % 4], 1)], "NORMAL", prefer_zones=["C"])
    sim.run(120)
    sim.command("RECONNECT", zone="C")
    sim.run_until(sim.all_orders_done, timeout=900)
    return sim


def short_pick(seed: int = 0, controller: str = "BIOHIVE", **kw) -> Simulation:
    """Exception: the rack holds 2 fewer units than recorded -> adjust, re-bind, new task, cycle count."""
    sim = Simulation(seed=seed, controller=controller, **kw)
    sim.submit_order("ORD-1024", ORD_1024, "HIGH")   # most stock first -> zones A, C, D
    sim.step()                                        # coordinator plans and binds locations
    loc = sim.db.scalar("SELECT location_id FROM tasks WHERE order_id = 'ORD-1024' AND sku = 'SKU-310'")
    sim.command("SHORT_STOCK", sku="SKU-310", location=loc, missing=2)
    sim.run_until(sim.all_orders_done, timeout=600)
    sim.run(60)
    return sim


def cancellation(seed: int = 0, controller: str = "BIOHIVE", **kw) -> Simulation:
    """Exception: an order is cancelled after some lines are picked -> RETURN_TO_STOCK tasks."""
    sim = Simulation(seed=seed, controller=controller, **kw)
    sim.submit_order("ORD-1024", ORD_1024, "HIGH")   # most stock first -> zones A, C, D
    sim.run_until(lambda: sim.db.scalar("SELECT COUNT(*) FROM tasks WHERE order_id='ORD-1024' AND state='COMPLETED'") >= 1,
                  timeout=200)
    sim.returns = sim.cancel_order("ORD-1024")
    sim.run_until(lambda: not sim.db.one("SELECT 1 AS x FROM tasks WHERE task_type='RETURN_TO_STOCK' AND state NOT IN "
                                         "('COMPLETED','CANCELLED','FAILED')"), timeout=600)
    return sim


def database_down(seed: int = 0, controller: str = "BIOHIVE", **kw) -> Simulation:
    """Ledger unreachable mid-pick: zones DEGRADED, resources queue FACTS, replay on recovery (rule 12)."""
    sim = Simulation(seed=seed, controller=controller, **kw)
    sim.submit_order("ORD-1024", ORD_1024, "HIGH")   # most stock first -> zones A, C, D
    sim.run_until(lambda: sum(s in ("ACCEPTED", "IN_PROGRESS") for s in sim.task_states().values()) >= 2, timeout=60)
    sim.command("DATABASE_DOWN")
    sim.run(40)
    sim.command("DATABASE_UP")
    sim.run_until(sim.all_orders_done, timeout=600)
    return sim


def message_loss(seed: int = 0, controller: str = "BIOHIVE", loss: float = 0.2, n: int = 10, **kw) -> Simulation:
    """Scenario 8 (simplified): 20 % of all messages are lost. Leases and reconciliation recover."""
    sim = Simulation(seed=seed, controller=controller, bus_loss=loss, **kw)
    for i in range(n):
        sim.random_order()
        sim.run(5)
    sim.run_until(sim.all_orders_done, timeout=1500)
    return sim


def random_load(seed: int = 0, controller: str = "BIOHIVE", orders: int = 30, gap_s: float = 6.0, **kw) -> Simulation:
    """Evaluation load: Poisson-like arrivals with a priority mix."""
    sim = Simulation(seed=seed, controller=controller, **kw)
    for _ in range(orders):
        sim.random_order()
        sim.run(max(1, round(sim.rng.expovariate(1 / gap_s))))
    sim.run_until(sim.all_orders_done, timeout=1500)
    return sim


SCENARIOS: dict[str, Callable[..., Simulation]] = {
    "happy": happy,
    "workload-spike": workload_spike,
    "congestion": congestion,
    "worker-failure": worker_failure,
    "lease-expiry": lease_expiry,
    "stock-conflict": stock_conflict,
    "coordinator-failure": coordinator_failure,
    "zone-failure": zone_failure,
    "short-pick": short_pick,
    "cancellation": cancellation,
    "database-down": database_down,
    "message-loss": message_loss,
    "random-load": random_load,
}
