"""MQTT 5 tests against a real broker (component 13). Skipped unless BIOHIVE_MQTT=host:port is set.

    mosquitto -c deploy/mosquitto.conf   # or: docker compose up mosquitto
    BIOHIVE_MQTT=localhost:1883 pytest -q tests/test_mqtt.py
"""
import os
import time
import uuid

import pytest

from biohive_contracts import Event
from biohive_contracts.models import Signal

MQ = os.environ.get("BIOHIVE_MQTT")
pytestmark = pytest.mark.skipif(not MQ, reason="set BIOHIVE_MQTT=host:port to test against a broker")


def conf(cid):
    host, port = MQ.split(":")
    return {"host": host, "port": int(port), "client_id": f"{cid}-{uuid.uuid4().hex[:6]}"}


def test_round_trip_retained_and_clear():
    from biohive_sim.clock import SimClock
    from biohive_sim.mqtt_bus import MqttBus
    from biohive_sim.runtime import Agent
    from biohive_contracts import Config

    clock = SimClock()
    bus = MqttBus(clock, **conf("t1"))
    zone = f"Z{uuid.uuid4().hex[:4]}"                      # private topic for this test run
    a = Agent("zone-agent-C", bus, clock, Config())
    sig = Signal(signal_id="S1", signal="CONGESTION", zone="C", aisle=f"C-{zone}", field=0.9, activated_sim=0)
    a.send(Event.CONGESTION, sig)
    bus.pump()
    got = []
    late = MqttBus(clock, **conf("t2"))                    # a "restarted agent" joins later
    b = Agent("zone-agent-A", late, clock, Config())
    b.on(Event.CONGESTION, lambda env, p: got.append(p.aisle))
    b.listen(f"biohive/zones/C/signals/C-{zone}")
    late.pump()
    b.drain_inbox()                                        # agents handle messages in tick (M1 R1)
    assert got == [f"C-{zone}"]                            # retained state delivered on subscribe
    bus.clear_retained(f"biohive/zones/C/signals/C-{zone}")
    time.sleep(0.1)
    got.clear()
    late2 = MqttBus(clock, **conf("t3"))
    c = Agent("zone-agent-D", late2, clock, Config())
    c.on(Event.CONGESTION, lambda env, p: got.append(p.aisle))
    c.listen(f"biohive/zones/C/signals/C-{zone}")
    late2.pump()
    c.drain_inbox()
    assert got == []                                       # cleared retained state is gone
    for x in (bus, late, late2):
        x.close()


def test_happy_scenario_over_a_real_broker():
    from biohive_sim.scenarios import SCENARIOS
    sim = SCENARIOS["happy"](seed=1, mqtt=conf("sim"))
    assert sim.monitor.violations == [] and sim.bus.errors == []
    assert sim.order_status("ORD-1024") == "READY_FOR_DISPATCH"
    assert sim.bus._received > 0
    sim.bus.close()


def test_recovered_agent_gets_retained_state_published_while_it_was_down():
    """M1 R3 over a real broker: a zone re-subscribes after a crash on the SAME client, so the broker
    sends nothing new; MqttBus must deliver the retained state from its cache to that agent alone."""
    from biohive_contracts import Config
    from biohive_sim.clock import SimClock
    from biohive_sim.mqtt_bus import MqttBus
    from biohive_sim.runtime import Agent

    clock = SimClock()
    bus = MqttBus(clock, **conf("t4"))
    topic = f"biohive/zones/C/signals/C-{uuid.uuid4().hex[:4]}"
    a = Agent("zone-agent-C", bus, clock, Config())
    b = Agent("zone-agent-A", bus, clock, Config())
    other = Agent("zone-agent-D", bus, clock, Config())
    got, other_got = [], []
    b.on(Event.CONGESTION, lambda env, p: got.append(p.signal_id))
    other.on(Event.CONGESTION, lambda env, p: other_got.append(p.signal_id))
    b.listen(topic)
    other.listen(topic)
    bus.pump()
    b.crash()
    a.send(Event.CONGESTION, Signal(signal_id="S2", signal="CONGESTION", zone="C", aisle=topic.rsplit("/", 1)[1],
                                    field=0.9, activated_sim=0))
    bus.pump()
    other.drain_inbox()
    assert got == [] and b.stats["missed_while_down"] == 1 and other_got == ["S2"]
    b.recover()
    bus.unsubscribe_owner(b.name)                          # what ZoneAgent.on_recover does
    b.listen(topic)
    bus.pump()
    b.drain_inbox()
    other.drain_inbox()
    assert got == ["S2"]                                   # the state it missed while down
    assert other_got == ["S2"]                             # not re-delivered to agents that never left
    bus.clear_retained(topic)
    bus.close()


@pytest.mark.parametrize("scenario", ["workload-spike", "zone-failure"])
def test_member1_scenarios_over_a_real_broker(scenario):
    """Contract net with expected gain, batching, loans (spike) and zone crash + recovery over MQTT.
    Network timing is not deterministic, so only the invariants and the outcome are checked."""
    from biohive_sim.scenarios import SCENARIOS
    sim = SCENARIOS[scenario](seed=1, mqtt=conf(scenario))
    try:
        assert sim.monitor.violations == [] and sim.bus.errors == []
        assert sim.all_orders_done()
        if scenario == "workload-spike":
            assert sim.bus.count(Event.TASK_ADVERTISEMENT) > 0 and sim.bus.count(Event.WORKER_LOANED) > 0
    finally:
        sim.bus.close()
