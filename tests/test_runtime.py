"""Agent Runtime (component 25): beliefs, back-pressure (R1), snapshots (R3), decision records and
outcomes (R4), belief key convention (R5)."""
import json

import pytest

from biohive_contracts import Config, DecisionType, Event, ZoneId
from biohive_contracts.models import Confirm, WorkerLocation
from biohive_sim.bus import InMemoryBus
from biohive_sim.clock import SimClock
from biohive_sim.runtime import BELIEF_PREFIXES, Agent, BeliefStore
from biohive_sim.sim import Simulation


def test_belief_confidence_halves_at_the_half_life():
    clock = SimClock()
    b = BeliefStore(clock)
    b.set("worker:W1", "AVAILABLE", "test", half_life_s=10.0)
    assert b.belief("worker:W1").confidence(clock.now()) == pytest.approx(1.0)
    clock.advance(10.0)
    assert b.belief("worker:W1").confidence(clock.now()) == pytest.approx(0.5)
    clock.advance(10.0)
    assert b.belief("worker:W1").confidence(clock.now()) == pytest.approx(0.25)


def test_low_confidence_safety_belief_returns_the_safe_default():
    clock = SimClock()
    b = BeliefStore(clock)
    b.set("field:C-04", 0.1, "sensor", half_life_s=5.0)
    assert b.get_safe("field:C-04", 1.0, min_confidence=0.5) == 0.1
    clock.advance(20.0)                                    # confidence 1/16
    assert b.get_safe("field:C-04", 1.0, min_confidence=0.5) == 1.0


def test_belief_keys_must_follow_the_prefix_convention():
    b = BeliefStore(SimClock())
    for prefix in BELIEF_PREFIXES:
        b.set(prefix + "x", 1)
    with pytest.raises(ValueError):
        b.set("load", 1.0)


class Probe(Agent):
    def __init__(self, bus, clock, cfg):
        super().__init__("probe", bus, clock, cfg)
        self.order: list[str] = []
        self.listen("biohive/#")
        self.on(Event.WORKER_LOCATION, lambda e, p: self.order.append("loc"))
        self.on(Event.CONFIRM, lambda e, p: self.order.append("confirm"))


def test_backpressure_handles_confirm_in_the_same_tick_under_a_flood():
    clock, cfg = SimClock(), Config()
    bus = InMemoryBus(clock)
    probe = Probe(bus, clock, cfg)
    sender = Agent("sender", bus, clock, cfg)
    for i in range(2000):
        sender.send(Event.WORKER_LOCATION, WorkerLocation(worker_id="W1", node="A-HUB", x=0, y=float(i), sim_time=0))
    sender.send(Event.CONFIRM, Confirm(task_id="T1", reservation_id="RSV-1", worker_id="W1"), zone="C")
    bus.pump()
    assert len(probe.inbox) == 2001 and probe.order == []      # queued, not handled on arrival
    probe.tick(1.0)
    assert probe.order[0] == "confirm"                          # safety/ownership first
    assert probe.stats["dropped_backpressure"] == 2000          # telemetry (QoS 0) dropped
    assert probe.inbox == []


def test_decision_records_beliefs_with_age_and_confidence():
    clock, cfg = SimClock(), Config()
    a = Agent("zone-agent-X", InMemoryBus(clock), clock, cfg)
    a.beliefs.set("zone:load", 0.7, "forecast", half_life_s=10.0)
    clock.advance(10.0)
    rec = a.decision(DecisionType.ASSIGN, "T1", "W1", "test", beliefs=["zone:load", "worker:missing"])
    assert [b.key for b in rec.beliefs_used] == ["zone:load"]
    assert rec.beliefs_used[0].age_s == pytest.approx(10.0) and rec.beliefs_used[0].confidence == pytest.approx(0.5)


def test_outcomes_are_written_to_the_decision_record():
    sim = Simulation(seed=3)
    za = sim.zones["C"]
    rec = za.decision(DecisionType.ADVERTISE, "T-X", "A,D", "test")
    za.outcome(rec.decision_id, bids=2, bidders=["A", "D"])
    row = sim.db.one("SELECT outcome FROM decision_records WHERE decision_id = ?", (rec.decision_id,))
    assert json.loads(row["outcome"]) == {"bids": 2, "bidders": ["A", "D"]}


def test_snapshot_round_trip_restores_fields_after_a_crash():
    sim = Simulation(seed=5)
    za = sim.zones["C"]
    sim.command("FORCE_CONGESTION", aisle="C-04", occupancy=0.95)
    sim.run(60)
    za.save_snapshot()
    phi = za.signals.phi["C-04"]
    assert phi > 0.85 and "C-04" in za.signals.active_aisles
    sim.command("DISCONNECT_ZONE", zone="C")
    assert za.signals.phi["C-04"] == 0.0 and not za.signals.active_aisles    # volatile state lost
    sim.command("RECONNECT", zone="C")
    assert za.signals.phi["C-04"] == pytest.approx(phi)                       # from the snapshot, not 0
    assert "C-04" in za.signals.active_aisles and za.stats["snapshot_restored"] == 1
    sim.run(5)
    assert sim.monitor.violations == []
