"""Regression tests for the critical findings (C1-C8) in docs/architecture-review.md."""
import sqlite3

import pytest

import seed
from biohive_contracts import Event, Priority, SafetyScope, TaskState, WorkerStatus, ZoneId, topics
from biohive_contracts.envelope import make_envelope
from biohive_contracts.models import PickedLine, SafetyCommand, TaskCompleted
from toy_simulator import BackendStub, SafetyState, Simulation, SimWorker, ZoneAgentStub

DONE = "READY_FOR_DISPATCH"


@pytest.fixture()
def make(tmp_path):
    def _make(sample=False, **kw):
        path = str(tmp_path / "s.db")
        seed.build(path, sample)
        return Simulation(path, **kw)
    return _make


def order(sim, qty=2):
    assert sim.backend.submit_order("ORD-1", [("SKU-101", qty)], Priority.HIGH)
    sim.bus.pump()


def stock(sim):
    return tuple(sim.con.execute("SELECT physical, reserved, picked FROM inventory WHERE sku='SKU-101'").fetchone())


def until_state(sim, state):
    assert sim.run_until(lambda: sim.task_states()["TASK-501"] == state)


def silence(worker):
    worker.status = WorkerStatus.OFFLINE          # stops ticking and sends nothing


def completion(sim, worker_id, qty=2):
    return TaskCompleted(task_id="TASK-501", order_id="ORD-1", worker_id=worker_id, zone=ZoneId.A,
                         picked=[PickedLine(sku="SKU-101", quantity=qty)], duration_s=1)


def inject(sim, sender, payload):
    sim.bus.publish(make_envelope(Event.TASK_COMPLETED, sender, payload, now=sim.clock.now()))
    sim.bus.pump()


# C8
def test_picked_stock_cannot_be_sold_again(make):
    sim = make()
    order(sim, qty=45)                             # everything available
    assert sim.run_until(lambda: sim.order_status("ORD-1") == DONE)
    assert stock(sim) == (5, 5, 45)
    assert not sim.backend.submit_order("ORD-2", [("SKU-101", 1)])


# C1
def test_tasks_never_announced_are_still_picked(make):
    sim = make(sample=True)
    assert sim.run_until(lambda: sim.order_status("ORD-1024") == DONE)


def test_backend_after_seeded_order_uses_new_task_ids(make):
    sim = make(sample=True)
    order(sim)
    assert "TASK-504" in sim.task_states()


# C2
def test_silent_worker_loses_its_task(make):
    sim = make()
    order(sim)
    until_state(sim, "ACCEPTED")
    first = sim.holder_of("TASK-501")
    silence(sim.workers[first])
    assert sim.run_until(lambda: sim.order_status("ORD-1") == DONE)
    row = sim.con.execute("SELECT release_reason FROM task_assignments WHERE worker_id=?", (first,)).fetchone()
    assert row[0] == "LEASE_EXPIRED"


def test_long_task_keeps_its_lease(make):
    sim = make(pick_scale=2.0)                     # 120 s of picking, far beyond one lease
    order(sim)
    assert sim.run_until(lambda: sim.order_status("ORD-1") == DONE)
    assert sim.bus.count(Event.TASK_RESERVED) == 1


# C3
@pytest.mark.parametrize("worker_id, qty", [("W9", 2), (None, 1)])
def test_completion_from_wrong_worker_or_wrong_quantity_is_rejected(make, worker_id, qty):
    sim = make()
    order(sim)
    until_state(sim, "IN_PROGRESS")
    inject(sim, "intruder", completion(sim, worker_id or sim.holder_of("TASK-501"), qty))
    sim.backend.reconcile()
    assert sim.task_states()["TASK-501"] == "IN_PROGRESS"
    assert stock(sim) == (50, 7, 0)


# C4
def test_failed_task_releases_stock_and_fails_order(make):
    sim = make(deaf_workers=("W1", "W2", "W3", "R1"))
    order(sim)
    assert sim.run_until(lambda: sim.order_status("ORD-1") == "FAILED")
    sim.run(5)
    assert sim.task_states()["TASK-501"] == "FAILED"
    assert stock(sim) == (50, 5, 0)
    assert sim.bus.count(Event.INVENTORY_RELEASED) == 1


def test_cancelled_order_frees_stock_and_worker(make):
    sim = make()
    order(sim)
    until_state(sim, "ACCEPTED")
    worker = sim.workers[sim.holder_of("TASK-501")]
    assert sim.backend.cancel_order("ORD-1")
    sim.bus.pump()
    assert sim.task_states()["TASK-501"] == "CANCELLED"
    assert stock(sim) == (50, 5, 0)
    assert worker.status == WorkerStatus.AVAILABLE and worker.task_id is None


def test_failed_order_keeps_finished_picks(make):
    sim = make(deaf_workers=("W7", "W8", "W9", "R2"))        # zone C cannot work
    sim.backend.submit_order("ORD-1", [("SKU-101", 2), ("SKU-205", 1)], Priority.HIGH)
    sim.run(200)
    assert sim.order_status("ORD-1") == "FAILED"
    assert sim.task_states() == {"TASK-501": "COMPLETED", "TASK-502": "FAILED"}
    assert stock(sim) == (48, 5, 2)


# C5
def test_completion_survives_a_zone_agent_outage(make):
    sim = make()
    order(sim)
    until_state(sim, "IN_PROGRESS")
    real = sim.bus.publish

    def lossy(env, zone=None):                     # every completion is lost for a while
        if env.event != Event.TASK_COMPLETED:
            real(env, zone)

    sim.bus.publish = lossy
    sim.run(90)
    assert sim.task_states()["TASK-501"] == "IN_PROGRESS"
    sim.bus.publish = real
    assert sim.run_until(lambda: sim.order_status("ORD-1") == DONE)
    assert stock(sim) == (48, 5, 2)


def test_fact_and_safety_messages_do_not_expire_quickly():
    for event in (Event.TASK_COMPLETED, Event.TASK_FAILED, Event.INVENTORY_PICKED, Event.SAFETY_STOP):
        assert topics.ttl_for(event) >= 24 * 3600


def test_pick_is_counted_once_even_after_backend_restart(make):
    sim = make()
    order(sim)
    assert sim.run_until(lambda: sim.order_status("ORD-1") == DONE)
    restarted = BackendStub(sim.db_path, sim.bus, sim.clock)
    restarted.reconcile()
    assert stock(sim) == (48, 5, 2)


# C6
def test_reservation_is_all_or_nothing(make):
    sim = make()
    sim.con.execute("CREATE TRIGGER boom BEFORE INSERT ON task_bids BEGIN SELECT RAISE(ABORT, 'boom'); END")
    with pytest.raises(sqlite3.IntegrityError):
        order(sim)
    assert sim.task_states()["TASK-501"] == "AVAILABLE"
    assert sim.holder_of("TASK-501") is None
    sim.con.execute("DROP TRIGGER boom")
    assert sim.run_until(lambda: sim.order_status("ORD-1") == DONE)


def test_restarted_zone_agent_finishes_the_work(make):
    sim = make()
    order(sim)
    until_state(sim, "ACCEPTED")
    old = sim.zones[ZoneId.A]
    sim.bus._subs = [(p, cb) for p, cb in sim.bus._subs if getattr(cb, "__self__", None) is not old]
    sim.clock.advance(120)                         # down for longer than the lease
    new = ZoneAgentStub("A", sim.db_path, sim.bus, sim.clock, sim.world)
    sim.agents[sim.agents.index(old)] = sim.zones[ZoneId.A] = new
    assert sim.run_until(lambda: sim.order_status("ORD-1") == DONE)
    assert sim.bus.count(Event.TASK_RESERVED) == 1


# C7
@pytest.mark.parametrize("scope, target", [(SafetyScope.ALL, None), (SafetyScope.ZONE, "A"),
                                           (SafetyScope.AISLE, "A-01")])
@pytest.mark.parametrize("state", ["ACCEPTED", "IN_PROGRESS"])
def test_safety_stop_halts_work_without_losing_the_task(make, scope, target, state):
    sim = make()
    order(sim)
    until_state(sim, state)
    worker = sim.workers[sim.holder_of("TASK-501")]
    sim.safety_stop(scope, target)
    where = (worker.node, worker.edge_progress, worker.pick_left)
    sim.run(120)                                   # longer than any lease
    assert (worker.node, worker.edge_progress, worker.pick_left) == where
    assert sim.task_states()["TASK-501"] == state
    assert sim.holder_of("TASK-501") == worker.id
    sim.safety_clear(scope, target)
    assert sim.run_until(lambda: sim.order_status("ORD-1") == DONE)


def test_nothing_is_allocated_during_a_stop_and_late_joiners_hear_it(make):
    sim = make()
    sim.safety_stop(SafetyScope.ALL)
    sim.clock.advance(3600)
    row = sim.con.execute("SELECT w.*, s.location_node, s.battery FROM workers w JOIN worker_status s "
                          "USING(worker_id) WHERE worker_id='W1'").fetchone()
    late = SimWorker(dict(row), sim.bus, sim.clock, sim.world)
    sim.bus.pump()
    assert late.halted()
    order(sim)
    sim.run(30)
    assert sim.task_states()["TASK-501"] == "AVAILABLE"
    sim.safety_clear(SafetyScope.ALL)
    assert sim.run_until(lambda: sim.order_status("ORD-1") == DONE)


# ---------------------------------------------------------- found in review of the fixes
def drop(sim, *events):
    real = sim.bus.publish
    sim.bus.publish = lambda env, zone=None: None if env.event in events else real(env, zone)


def test_lost_accept_and_progress_do_not_cause_a_second_assignment(make):
    sim = make()
    drop(sim, Event.TASK_ACCEPTED, Event.TASK_STATUS)
    sim.backend.submit_order("ORD-1", [("SKU-101", 2)])
    sim.bus.pump()
    sim.run(30)
    assert sim.bus.count(Event.TASK_RESERVED) == 1
    assert sim.task_states()["TASK-501"] == "COMPLETED"


def test_returning_worker_drops_a_reassigned_task(make):
    sim = make()
    order(sim)
    until_state(sim, "ACCEPTED")
    first = sim.workers[sim.holder_of("TASK-501")]
    was = first.status
    silence(first)
    assert sim.run_until(lambda: sim.holder_of("TASK-501") not in (None, first.id))
    first.status = was                             # network back: it still thinks it has the task
    first.publish_status()
    sim.bus.pump()
    assert first.task_id is None and first.status == WorkerStatus.AVAILABLE


def test_task_fails_when_a_zone_with_three_workers_cannot_do_it(make):
    sim = make(deaf_workers=("W4", "W5", "W6"))
    sim.backend.submit_order("ORD-1", [("SKU-120", 1)])
    sim.bus.pump()
    assert sim.run_until(lambda: sim.order_status("ORD-1") == "FAILED")


@pytest.mark.parametrize("status", ["FAILED", "CANCELLED"])
def test_nothing_is_allocated_for_a_closed_order(make, status):
    sim = make()
    sim.safety_stop(SafetyScope.ALL)
    order(sim)
    sim.con.execute("UPDATE orders SET status=? WHERE order_id='ORD-1'", (status,))
    sim.safety_clear(SafetyScope.ALL)
    sim.run(10)
    assert sim.bus.count(Event.TASK_RESERVED) == 0
    assert sim.task_states()["TASK-501"] == "CANCELLED"


def test_cancel_during_a_pick_records_the_pick(make):
    sim = make()
    order(sim)
    until_state(sim, "IN_PROGRESS")
    assert sim.backend.cancel_order("ORD-1")
    sim.run(20)
    assert sim.task_states()["TASK-501"] == "COMPLETED"
    assert sim.order_status("ORD-1") == "CANCELLED"
    assert stock(sim) == (48, 5, 2)


@pytest.mark.parametrize("scope", [SafetyScope.ZONE, SafetyScope.AISLE, SafetyScope.RESOURCE])
def test_stop_without_a_target_stops_everything(scope):
    state = SafetyState()
    state.apply(Event.SAFETY_STOP, SafetyCommand(scope=scope, reason="BAD_SENDER"))
    assert state.blocks("W1", "A", "A-HUB")
