"""MQTT 5 bus (component 13) with the same interface as InMemoryBus, for mode B.

    bus = MqttBus(clock, host="localhost", port=1883, client_id="biohive-sim")
    sim = Simulation(seed=1, bus=bus)        # every message really goes through Mosquitto

What it does on the wire (spec §12.4, §12.5, review finding M3):
  * topic, QoS (0 or 1) and retain from biohive_contracts.route()
  * MQTT 5 message-expiry-interval = the envelope TTL, so the BROKER drops an expired retained
    signal; receivers still check expires_at_sim (the sim clock is the authority)
  * clear_retained(topic) publishes an empty retained payload
  * incoming messages are queued by the network thread and delivered in pump(), so agents run in
    one thread exactly as in mode A

Status: tested against a local Mosquitto (tests/test_mqtt.py, skipped when no broker is running).
This runs all agents in ONE process over a real broker. Running each agent as its own process
(spec §2.4 mode B) also needs the real-time clock and per-process launchers; see README.
"""
from __future__ import annotations

import queue
import threading
import time
from typing import Callable, Optional

import paho.mqtt.client as mqtt
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.properties import Properties

from biohive_contracts import Envelope, Event, route, topics

from .bus import LogEntry, topic_matches
from .clock import SimClock


class MqttBus:
    def __init__(self, clock: SimClock, host: str = "localhost", port: int = 1883, client_id: str = "biohive",
                 username: Optional[str] = None, password: Optional[str] = None, settle_s: float = 0.03):
        self.clock = clock
        self.settle_s = settle_s
        self._subs: list[tuple[str, Callable[[str, str], None], str]] = []
        self._inbox: "queue.Queue[tuple[str, str]]" = queue.Queue()
        self._lock = threading.Lock()
        self.log: list[LogEntry] = []
        self.errors: list[tuple] = []
        self.retained: dict[str, tuple[str, float]] = {}
        self.delay_s, self.loss, self.down = 0.0, 0.0, False
        self._published = 0
        self._received = 0
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id, protocol=mqtt.MQTTv5)
        if username:
            self.client.username_pw_set(username, password)
        self.client.on_message = self._on_message
        self.client.connect(host, port, keepalive=30)
        self.client.loop_start()
        self._topic_patterns: set[str] = set()

    # ------------------------------------------------------------ interface shared with InMemoryBus
    def subscribe(self, pattern: str, callback: Callable[[str, str], None], owner: str = "") -> None:
        with self._lock:
            self._subs.append((pattern, callback, owner))
            new = pattern not in self._topic_patterns
            self._topic_patterns.add(pattern)
        if new:
            self.client.subscribe(pattern, qos=1)
            time.sleep(self.settle_s)          # let the SUBACK and any retained messages arrive

    def unsubscribe_owner(self, owner: str) -> None:
        with self._lock:
            self._subs = [s for s in self._subs if s[2] != owner]

    def publish(self, env: Envelope, zone: Optional[str] = None) -> None:
        topic, qos, retain = route(env, zone)
        wire = env.model_dump_json()
        self.log.append(LogEntry(self.clock.now(), topic, qos, retain, env, self.down))
        if self.down:
            return
        props = Properties(PacketTypes.PUBLISH)
        props.MessageExpiryInterval = max(1, int(env.expires_at_sim - env.sim_time))
        if retain:
            self.retained[topic] = (wire, env.expires_at_sim)
        self.client.publish(topic, wire, qos=qos, retain=retain, properties=props)
        self._published += 1

    def clear_retained(self, topic: str) -> None:
        self.retained.pop(topic, None)
        self.client.publish(topic, b"", qos=1, retain=True)

    def pump(self, limit: int = 500_000) -> int:
        """Deliver everything that has arrived; wait briefly for in-flight messages to come back."""
        n, idle_since = 0, time.monotonic()
        while True:
            try:
                topic, wire = self._inbox.get(timeout=0.005)
            except queue.Empty:
                if time.monotonic() - idle_since >= self.settle_s:
                    return n
                continue
            idle_since = time.monotonic()
            with self._lock:
                targets = [cb for pat, cb, _ in self._subs if topic_matches(pat, topic)]
            for cb in targets:
                cb(topic, wire)
            n += 1
            if n >= limit:
                raise RuntimeError("pump() limit reached")

    def events(self, event: Event, delivered_only: bool = True) -> list[LogEntry]:
        return [e for e in self.log if e.env.event == event and not (delivered_only and e.dropped)]

    def count(self, event: Event) -> int:
        return len(self.events(event))

    def set_partition(self, a: str, b: str, on: bool = True) -> None:
        raise NotImplementedError("partitions are injected with broker ACLs or network rules in mode B")

    def close(self) -> None:
        self.client.loop_stop()
        self.client.disconnect()

    # ------------------------------------------------------------ network thread
    def _on_message(self, client, userdata, msg) -> None:
        if not msg.payload:                    # an empty retained payload = cleared state
            return
        self._received += 1
        self._inbox.put((msg.topic, msg.payload.decode()))
