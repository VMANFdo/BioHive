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
    assert got == [f"C-{zone}"]                            # retained state delivered on subscribe
    bus.clear_retained(f"biohive/zones/C/signals/C-{zone}")
    time.sleep(0.1)
    got.clear()
    late2 = MqttBus(clock, **conf("t3"))
    c = Agent("zone-agent-D", late2, clock, Config())
    c.on(Event.CONGESTION, lambda env, p: got.append(p.aisle))
    c.listen(f"biohive/zones/C/signals/C-{zone}")
    late2.pump()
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
