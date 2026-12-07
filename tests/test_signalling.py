"""Condition Monitoring and Signalling (component 06): fields, hysteresis and dwell, second evidence
source (S1), quorum (S2), refresh before TTL (S3), LOW_STOCK (S4), relevance (S5), threshold ablation (S6)."""
from biohive_contracts import Config, Event, topics
from biohive_sim.scenarios import SCENARIOS
from biohive_sim.sim import Simulation


def aisle_signals(sim, event, aisle):
    return [e for e in sim.bus.events(event) if e.env.payload.get("aisle") == aisle]


def activations(sim, aisle):
    return {e.env.payload["signal_id"] for e in aisle_signals(sim, Event.CONGESTION, aisle)}


def test_field_rises_under_high_occupancy_and_decays_after():
    sim = Simulation(seed=1)
    eng = sim.zones["C"].signals
    sim.command("FORCE_CONGESTION", aisle="C-04", occupancy=0.95)
    for t in range(60):
        sim.step()
        if eng.phi["C-04"] >= 0.85:
            break
    assert eng.phi["C-04"] >= 0.85 and t < 60
    sim.command("CLEAR_CONGESTION", aisle="C-04")
    sim.run(30)
    assert eng.phi["C-04"] < 0.60


def test_no_flapping_when_occupancy_alternates_around_the_threshold():
    sim = Simulation(seed=2)
    for t in range(300):
        sim.world.forced["C-04"] = 0.84 if t % 2 else 0.86
        sim.step()
    assert len(activations(sim, "C-04")) <= 1
    assert len(aisle_signals(sim, Event.CONGESTION_CLEARED, "C-04")) == 0


def test_dwell_time_is_respected_before_clearing():
    sim = Simulation(seed=3)
    sim.command("FORCE_CONGESTION", aisle="C-04", occupancy=0.95)
    sim.run_until(lambda: "C-04" in sim.zones["C"].signals.active_aisles, timeout=90)
    sim.command("CLEAR_CONGESTION", aisle="C-04")
    sim.run(40)
    on = aisle_signals(sim, Event.CONGESTION, "C-04")[0]
    off = aisle_signals(sim, Event.CONGESTION_CLEARED, "C-04")[0]
    assert off.t - on.t >= sim.cfg["min_signal_dwell_s"]
    assert off.env.payload["clears_signal_id"] == on.env.payload["signal_id"]


def zone_critical(sim, zone="C"):
    return [e for e in sim.bus.events(Event.CONGESTION)
            if e.env.payload["zone"] == zone and e.env.payload.get("aisle") is None]


def test_quorum_one_aisle_alone_never_raises_zone_critical():
    sim = Simulation(seed=4)
    sim.command("FORCE_CONGESTION", aisle="C-04", occupancy=0.95)
    sim.run(120)
    assert "C-04" in sim.zones["C"].signals.active_aisles
    assert zone_critical(sim) == []


def test_quorum_one_aisle_plus_a_workload_spike_raises_zone_critical():
    sim = Simulation(seed=4)
    sim.command("FORCE_CONGESTION", aisle="C-04", occupancy=0.95)
    sim.run(60)
    for i in range(15):
        sim.submit_order(f"ORD-Q{i}", [("SKU-310", 1)], "NORMAL", prefer_zones=["C"])
    sim.run_until(lambda: zone_critical(sim), timeout=60)
    crit = zone_critical(sim)
    assert crit and crit[0].env.payload["severity"] == "CRITICAL" and crit[0].env.payload["sources"] >= 2
    assert sim.bus.count(Event.WORKLOAD_SPIKE) >= 1


def test_quorum_two_aisles_raise_zone_critical():
    sim = Simulation(seed=4)
    sim.command("FORCE_CONGESTION", aisle="C-04", occupancy=0.95)
    sim.command("FORCE_CONGESTION", aisle="C-02", occupancy=0.95)
    sim.run(90)
    assert zone_critical(sim) and zone_critical(sim)[0].env.payload["sources"] == 2


def test_refresh_keeps_a_retained_copy_for_a_late_subscriber():
    sim = Simulation(seed=5)
    sim.command("FORCE_CONGESTION", aisle="C-04", occupancy=0.95)
    sim.run(240)                                        # minute 4, ttl is 60 s
    got = []
    sim.bus.subscribe(topics.zone_signals("C", "C-04"), lambda topic, wire: got.append(wire), owner="late")
    sim.bus.pump()
    assert got and '"CONGESTION"' in got[0]
    first = activations(sim, "C-04")
    assert len(first) == 1                              # refreshes reuse the same signal_id
    assert len(aisle_signals(sim, Event.CONGESTION, "C-04")) >= 5
    assert sim.zones["C"].stats["signal_refresh"] >= 4


def test_low_stock_hysteresis():
    sim = Simulation(seed=6)
    rmin = sim.db.scalar("SELECT reorder_min FROM products WHERE sku = 'SKU-205'")          # 8, only at C-02-R03 in C
    set_stock = lambda q: sim.db.execute("UPDATE inventory SET on_hand = ? WHERE sku = 'SKU-205' AND location_id = 'C-02-R03'", (q,))
    low = lambda: [e for e in sim.bus.events(Event.LOW_STOCK) if e.env.payload["sku"] == "SKU-205"]
    set_stock(rmin - 3)
    sim.run(10)
    assert [e.env.payload["signal"] for e in low()] == ["LOW_STOCK"]
    set_stock(rmin + 2)                                   # above reorder_min, below 1.5 x reorder_min
    sim.run(30)
    assert [e.env.payload["signal"] for e in low()].count("RECOVERY") == 0
    set_stock(int(rmin * 1.5) + 1)
    sim.run(20)
    rec = [e for e in low() if e.env.payload["signal"] == "RECOVERY"]
    assert len(rec) == 1 and rec[0].env.payload["clears_signal_id"] == low()[0].env.payload["signal_id"]


def test_relevance_zero_is_ignored_and_relevant_signals_are_used():
    sim = Simulation(seed=7)
    sim.zones["B"].planned_routes = lambda: [("B-HUB", "C-04")]          # B plans a route through C-04
    sim.command("FORCE_CONGESTION", aisle="C-04", occupancy=0.95)
    sim.run(60)
    a, b = sim.zones["A"], sim.zones["B"]
    ign = [r for r in a.decisions if r.type.value == "SIGNAL" and r.subject == "C-04"]
    used = [r for r in b.decisions if r.type.value == "SIGNAL" and r.subject == "C-04"]
    assert ign and ign[0].reason == "ignored: relevance 0" and "C-04" not in a.congested()
    assert used and used[0].chosen == "AVOID" and "C-04" in b.congested()
    assert "C-04" in a.congested(for_bid=True)               # pricing a bid for C's task still sees it


def test_second_source_shows_in_the_signal():
    sim = SCENARIOS["congestion"](seed=1)
    srcs = [e.env.payload["sources"] for e in aisle_signals(sim, Event.CONGESTION, "C-04")]
    assert max(srcs) >= 2                                   # occupancy + yields (or delays) agree
    assert sum(r.stats["yields"] for r in sim.resources.values()) >= 1


def test_threshold_mode_flaps_more_than_field_mode():
    field = SCENARIOS["noisy-congestion"](seed=1, duration_s=300)
    thr = SCENARIOS["noisy-congestion"](seed=1, duration_s=300, config=Config(overrides={"signals_mode": "threshold"}))
    f, t = len(activations(field, "C-04")), len(activations(thr, "C-04"))
    assert f <= 2 and t >= 5 * max(1, f)
    assert field.monitor.violations == [] and thr.monitor.violations == []
