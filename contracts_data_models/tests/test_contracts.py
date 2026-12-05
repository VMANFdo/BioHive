"""Contract tests. Run: pytest -q   (from the biohive_contracts folder)"""
import json
import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest

import seed
from biohive_contracts import topics
from biohive_contracts.enums import Event, TaskState, ZoneId
from biohive_contracts.envelope import DuplicateFilter, Envelope, make_envelope, route, utcnow
from biohive_contracts.models import PAYLOAD_MODELS, ScoreTerms, TaskBid
from biohive_contracts.state_machine import (
    FINAL_STATES, IllegalTransition, assert_transition, can_transition,
)

HERE = Path(__file__).parent.parent


# ---------------------------------------------------------------- events
def test_every_event_has_payload_model_and_topic():
    for e in Event:
        assert e in PAYLOAD_MODELS, e
        assert topics.topic_for(e, "C", "key").startswith("biohive/")


def test_fixtures_exist_and_validate():
    export_script = HERE / "export.py"
    assert export_script.exists()
    import export  # noqa: F401
    export.main()
    for e in Event:
        env = Envelope.model_validate_json((HERE / "fixtures" / f"{e.value}.json").read_text())
        assert env.event == e
        assert env.parsed() is not None


def test_envelope_rejects_wrong_payload():
    with pytest.raises(Exception):
        Envelope(event=Event.TASK_BID, sender="x", expires_at=utcnow() + timedelta(seconds=5), payload={"task_id": "T1"})


def test_make_envelope_rejects_wrong_model_type():
    from biohive_contracts.models import TaskStatus
    with pytest.raises(TypeError):
        make_envelope(Event.TASK_BID, "x", TaskStatus(task_id="T1", state=TaskState.CREATED))


def test_unknown_field_is_rejected():
    with pytest.raises(Exception):
        TaskBid(bid_id="B", task_id="T", bidder_zone="A", worker_id="W1", score=0.1, eta_s=1,
                terms=ScoreTerms(distance=0, workload=0, congestion=0, suitability=0), typo_field=1)


def test_expiry_and_dedup():
    from biohive_contracts.models import AgentHeartbeat
    env = make_envelope(Event.AGENT_HEARTBEAT, "a", AgentHeartbeat(agent_id="a", timestamp=utcnow()))
    assert not env.is_expired()
    assert env.is_expired(env.expires_at + timedelta(seconds=1))
    f = DuplicateFilter()
    assert not f.seen(env)
    assert f.seen(env)


def test_routing_rules():
    assert topics.topic_for(Event.CONGESTION, "C", "C-04") == "biohive/zones/C/signals/C-04"
    assert topics.topic_for(Event.WORKER_STATUS, key="W7") == "biohive/workers/W7/status"
    assert topics.topic_for(Event.TASK_BID) == "biohive/tasks/bids"
    with pytest.raises(ValueError):
        topics.topic_for(Event.CONGESTION, key="C-04")   # zone required
    with pytest.raises(ValueError):
        topics.topic_for(Event.CONGESTION, "C")          # key required
    assert topics.qos_for(Event.WORKER_LOCATION) == 0
    assert topics.qos_for(Event.TASK_RESERVED) == 2
    assert topics.retain_for(Event.ZONE_STATUS)
    assert not topics.retain_for(Event.TASK_BID)


def test_invalid_message_is_recorded_not_raised():
    from toy_simulator import BaseAgent, InMemoryBus, SimClock
    clock = SimClock()
    bus = InMemoryBus(clock)
    BaseAgent("x", bus, clock).listen("#")
    bus.publish_raw("biohive/sim", "{}")
    bus.pump()
    assert len(bus.errors) == 1


# ---------------------------------------------------------- state machine
def test_created_cannot_jump_to_completed():
    assert not can_transition(TaskState.CREATED, TaskState.COMPLETED)
    with pytest.raises(IllegalTransition):
        assert_transition(TaskState.CREATED, TaskState.COMPLETED)


def test_happy_path():
    path = [TaskState.CREATED, TaskState.AVAILABLE, TaskState.RESERVED, TaskState.ACCEPTED,
            TaskState.IN_PROGRESS, TaskState.COMPLETED]
    for a, b in zip(path, path[1:]):
        assert_transition(a, b)


def test_advertised_path():
    for a, b in [(TaskState.AVAILABLE, TaskState.ADVERTISED), (TaskState.ADVERTISED, TaskState.BIDDING),
                 (TaskState.BIDDING, TaskState.RESERVED)]:
        assert_transition(a, b)


def test_final_states_are_terminal():
    for s in FINAL_STATES:
        for t in TaskState:
            assert not can_transition(s, t)


def test_cancel_from_any_non_final_state():
    for s in TaskState:
        assert can_transition(s, TaskState.CANCELLED) == (s not in FINAL_STATES)


# --------------------------------------------------------------- database
@pytest.fixture()
def db(tmp_path):
    path = tmp_path / "t.db"
    seed.build(str(path), with_sample_order=True)
    con = sqlite3.connect(path)
    con.execute("PRAGMA foreign_keys = ON")
    yield con
    con.close()


def test_seed_counts(db):
    q = lambda sql: db.execute(sql).fetchone()[0]
    assert q("SELECT COUNT(*) FROM zones") == 4
    assert q("SELECT COUNT(*) FROM locations WHERE type='AISLE'") == 16
    assert q("SELECT COUNT(*) FROM locations WHERE type='RACK'") == 48
    assert q("SELECT COUNT(*) FROM workers") == 14
    assert q("SELECT COUNT(*) FROM tasks") == 3
    assert q("SELECT capacity FROM locations WHERE location_id='C-04'") == 10


def test_every_graph_edge_endpoint_is_a_location(db):
    bad = db.execute("""SELECT from_node FROM location_edges WHERE from_node NOT IN (SELECT location_id FROM locations)
                        UNION SELECT to_node FROM location_edges WHERE to_node NOT IN (SELECT location_id FROM locations)""").fetchall()
    assert bad == []


def test_graph_is_connected(db):
    import networkx as nx
    g = nx.Graph()
    g.add_weighted_edges_from(db.execute("SELECT from_node, to_node, distance_m FROM location_edges"))
    assert nx.is_connected(g)
    assert nx.shortest_path_length(g, "A-HUB", "D-04", weight="weight") > 0


def test_cannot_reserve_more_than_physical(db):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE inventory SET reserved = physical + 1 WHERE sku='SKU-101'")


def test_available_to_promise_view(db):
    row = db.execute("SELECT available FROM v_available_stock WHERE sku='SKU-101'").fetchone()
    assert row[0] == 50 - 5 - 2   # seed reservation + ORD-1024 line


def test_invalid_task_state_rejected(db):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE tasks SET state='DONE' WHERE task_id='TASK-501'")


def test_only_one_active_reservation_per_task(db):
    t = "2026-12-01T00:00:00+00:00"
    db.execute("INSERT INTO task_assignments VALUES ('RSV-1','TASK-501','W1','A',?,NULL,NULL,NULL)", (t,))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO task_assignments VALUES ('RSV-2','TASK-501','W2','A',?,NULL,NULL,NULL)", (t,))
    db.execute("UPDATE task_assignments SET released_at=?, release_reason='LEASE_EXPIRED' WHERE reservation_id='RSV-1'", (t,))
    db.execute("INSERT INTO task_assignments VALUES ('RSV-3','TASK-501','W2','A',?,NULL,NULL,NULL)", (t,))


def test_compare_and_set_blocks_second_writer(db):
    cur = db.execute("UPDATE tasks SET state='RESERVED', version=version+1 WHERE task_id='TASK-501' AND version=1")
    assert cur.rowcount == 1
    cur = db.execute("UPDATE tasks SET state='RESERVED', version=version+1 WHERE task_id='TASK-501' AND version=1")
    assert cur.rowcount == 0      # stale version: second writer loses


def test_config_has_all_weights(db):
    keys = {r[0] for r in db.execute("SELECT key FROM config")}
    assert {"w_distance", "w_workload", "w_congestion", "w_suitability",
            "alpha", "beta", "gamma", "congestion_activate", "congestion_recover"} <= keys
    weights = sum(float(db.execute("SELECT value FROM config WHERE key=?", (k,)).fetchone()[0])
                  for k in ("w_distance", "w_workload", "w_congestion", "w_suitability"))
    assert abs(weights - 1.0) < 1e-9
