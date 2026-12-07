"""Tests for the additive BIO-HIVE Digital Twin API, safety wrapper, and movement guard."""
from __future__ import annotations

import json

import pytest

from biohive_contracts import Event, SafetyScope
from api.sim_runtime import TwinSimulationRuntime


def test_layout_and_snapshot_are_json_safe():
    rt = TwinSimulationRuntime(seed=7, controller="BIOHIVE", layout="star")
    layout = rt.layout_payload()
    assert len(layout["zones"]) == 4
    assert len(layout["locations"]) >= 70
    assert len(layout["products"]) == 8
    assert "happy" in layout["scenarios"]

    snap = rt.snapshot()
    # Must serialize cleanly without NaN (strict JSON)
    encoded = json.dumps(snap, allow_nan=False)
    decoded = json.loads(encoded)
    assert decoded["sim_time"] == 0.0
    assert len(decoded["resources"]) == 16
    assert len(decoded["aisles"]) == 16


def test_order_submission_and_step_progress():
    rt = TwinSimulationRuntime(seed=7)
    res = rt.submit_order("ORD-TEST-1", [("SKU-101", 2), ("SKU-205", 1)], priority="HIGH")
    assert res["ok"] is True
    for _ in range(15):
        snap = rt.step(1.0)
    assert snap["sim_time"] == 15.0
    assert any(o["order_id"] == "ORD-TEST-1" for o in snap["orders"])
    assert snap["kpis"]["orders"] >= 1


def test_safety_stop_freezes_workers_and_holds_tasks_even_when_bus_down():
    rt = TwinSimulationRuntime(seed=7)
    rt.submit_order("ORD-1024", [("SKU-101", 2), ("SKU-205", 1), ("SKU-310", 3)], priority="HIGH")
    for _ in range(8):
        rt.step(1.0)

    # Take the message bus completely down before triggering safety stop
    rt.sim.bus.down = True
    pos_before = {r["worker_id"]: (r["x"], r["y"]) for r in rt.snapshot()["resources"]}
    stop_res = rt.command("SAFETY_STOP", {"scope": SafetyScope.ALL.value, "reason": "TEST_ESTOP"})
    assert stop_res["safety"]["active"] is True

    # Step simulation while stopped: frozen workers must not move
    for _ in range(5):
        snap = rt.step(1.0)
    pos_after = {r["worker_id"]: (r["x"], r["y"]) for r in snap["resources"]}
    assert pos_after == pos_before
    assert all(r["safety_stopped"] for r in snap["resources"])

    # Clear safety stop and confirm resumption
    rt.sim.bus.down = False
    clear_res = rt.command("SAFETY_CLEAR", {"stop_id": stop_res["safety"]["stop_id"]})
    assert len(clear_res["cleared"]) == 1
    assert clear_res["snapshot"]["safety"]["active_stops"] == []


def test_narrow_aisle_conflict_guard_records_conflicts():
    rt = TwinSimulationRuntime(seed=7)
    # Force two workers toward narrow aisle C-04
    w1 = rt.sim.resources["W7"]
    w2 = rt.sim.resources["W8"]
    w1.path = ["C-04"]
    w1.node = "C-HUB"
    w2.path = ["C-04"]
    w2.node = "C-HUB"
    # First worker reserves slot, second must yield
    rt.movement.before_tick()
    rt.movement._before_walk(w1)
    rt.movement._before_walk(w2)
    assert "W8" in rt.movement.yielding_workers
    assert rt.movement.conflicts_detected >= 1
    assert any(e.env.event == Event.MOVEMENT_ALERT for e in rt.sim.bus.log)


def test_fastapi_endpoints_and_websocket_if_installed():
    fastapi = pytest.importorskip("fastapi")
    testclient = pytest.importorskip("fastapi.testclient")
    assert fastapi is not None

    from api.server import app

    with testclient.TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        layout = client.get("/api/layout").json()
        assert len(layout["zones"]) == 4

        snap = client.post("/api/sim/reset", json={"seed": 7, "controller": "BIOHIVE", "layout": "star"}).json()
        assert snap["sim_time"] == 0.0

        with client.websocket_connect("/ws/sim") as ws:
            msg1 = ws.receive_json()
            msg2 = ws.receive_json()
            assert msg1["type"] == "layout"
            assert msg2["type"] == "snapshot"
