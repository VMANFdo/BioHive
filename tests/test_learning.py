"""Learning and Tuning (component 27): estimators (L1, L2), forecasts (L3), the advertise-margin bandit
(A4), the online-change registry (L5)."""
import random
import statistics

import pytest

import seed
from biohive_contracts import Config
from biohive_sim.learning import ArrivalForecast, ChangeRegistry, EpsilonGreedy, EstimatorStore, Ewma, queue_forecast
from biohive_sim.scenarios import SCENARIOS


def test_welford_mean_and_variance_match_statistics():
    xs = [random.Random(1).uniform(5, 50) for _ in range(200)]
    est = EstimatorStore()
    for x in xs:
        est.update("handle:W1:PICKING", x)
    s = est.stat("handle:W1:PICKING")
    assert s.n == 200 and s.mean == pytest.approx(statistics.mean(xs)) and s.std == pytest.approx(statistics.stdev(xs))
    assert est.predict("handle:W1:PICKING", 99.0) == pytest.approx(statistics.mean(xs))
    assert est.predict("missing", 99.0) == 99.0 and est.predict("handle:W1:PICKING", 1.0, min_n=500) == 1.0


def test_ewma_bucket_math():
    e = Ewma(alpha=0.5)
    for _ in range(4):
        e.add_event()
    assert e.close_bucket() == 4                 # first bucket starts the average
    for _ in range(2):
        e.add_event()
    assert e.close_bucket() == pytest.approx(0.5 * 2 + 0.5 * 4)
    assert e.close_bucket() == pytest.approx(0.5 * 0 + 0.5 * 3)


def test_bandit_converges_to_the_best_arm():
    rng = random.Random(7)
    b = EpsilonGreedy([15.0, 30.0, 60.0], 0.1, rng)
    true = {15.0: 0.2, 30.0: 0.8, 60.0: 0.5}
    picks = []
    for _ in range(400):
        arm = b.choose()
        b.reward(arm, true[arm] + rng.gauss(0, 0.1))
        picks.append(arm)
    assert all(b.counts.get(a, 0) > 0 for a in true)          # every arm tried (optimistic start)
    assert max(b.arms, key=b.value) == 30.0
    assert picks[-100:].count(30.0) >= 80


def test_estimators_persist_and_warm_start(tmp_path):
    db = seed.build(":memory:")
    est = EstimatorStore(db)
    est.update("edge:C-HUB:C-04", 20.0)
    est.update("edge:C-HUB:C-04", 22.0)
    assert est.flush() == 1 and est.flush() == 1             # idempotent upsert
    path = str(tmp_path / "est.db")
    est.save(path)
    again = EstimatorStore()
    assert again.load(path) == 1 and again.predict("edge:C-HUB:C-04", 0) == pytest.approx(21.0)
    assert EstimatorStore().load(str(tmp_path / "missing.db")) == 0


def test_warm_start_lowers_eta_error(tmp_path):
    path = str(tmp_path / "est.db")
    cold = SCENARIOS["random-load"](seed=3, est_path=path)
    cold.finish()
    warm = SCENARIOS["random-load"](seed=3, est_path=path, config=Config(overrides={"est_warm_start": True}))
    assert warm.est_loaded > 10
    assert warm.kpis()["eta_mae_first5_s"] < cold.kpis()["eta_mae_first5_s"]


def test_travel_times_are_learned_per_edge_and_zone():
    sim = SCENARIOS["random-load"](seed=2)
    edges = sim.est.keys("edge:")
    assert edges and all(k.split(":")[1] != k.split(":")[2] for k in edges)
    assert sim.est.stat("travel:A").n >= sim.cfg["est_min_n"]
    assert sim.zones["A"].travel_mean() == pytest.approx(sim.est.predict("travel:A", 0))


def test_seasonal_forecast_finds_the_period():
    f = ArrivalForecast(bin_s=10, max_period_s=600, min_corr=0.5, alpha=0.3)
    for t in range(1500):                         # 20 arrivals every 300 s, nothing in between
        if t % 300 == 0:
            f.add_event(20)
        f.advance(1.0)
    assert f.seasonal and f.period_bins == 30
    t_next = 1500 % 300                           # 0 s into a period: the wave is in the next bin(s)
    ahead = f.predict(300)
    assert sum(ahead) == pytest.approx(20, abs=1) and t_next == 0
    flat = ArrivalForecast(bin_s=10, max_period_s=600, min_corr=0.5, alpha=0.3)
    rng = random.Random(3)
    for t in range(1500):                         # random (Poisson-like) arrivals: no period to find
        if rng.random() < 1 / 7:
            flat.add_event()
        flat.advance(1.0)
    assert not flat.seasonal


def test_queue_forecast_drains_at_the_service_rate():
    backlog, norm = queue_forecast(600.0, [0.0] * 6, 40.0, 3, 10.0, 60.0)
    assert backlog == [570, 540, 510, 480, 450, 420] and norm == 180.0
    backlog, _ = queue_forecast(0.0, [2.0, 0, 0], 40.0, 2, 10.0, 30.0)
    assert backlog == [60.0, 40.0, 20.0]


def test_queue_forecast_beats_the_linear_formula():
    for sc in ("random-load", "predictable-wave"):
        kw = {"waves": 3} if sc == "predictable-wave" else {}
        k = SCENARIOS[sc](seed=1, **kw).kpis()
        assert k["forecast_mae_60"] < k["forecast_mae_60_linear"], sc


def test_change_registry_writes_audit_rows_and_reset_profile():
    sim = SCENARIOS["random-load"](seed=4, config=Config(overrides={"bandit_period_s": 60}))
    rows = sim.db.all("SELECT * FROM audit_logs WHERE entity = 'advertise_margin_s' ORDER BY audit_id")
    assert rows and {r["action"] for r in rows} == {"BANDIT"}
    assert [r for r in sim.log.records if r.type.value == "ADAPT"]
    za = sim.zones["C"]
    za.reset_profile()
    assert za.margin == sim.cfg["advertise_margin_s"] and not za.bandit.counts
    last = sim.db.one("SELECT * FROM audit_logs WHERE actor = 'zone-agent-C' ORDER BY audit_id DESC LIMIT 1")
    assert last["action"] == "RESET" and float(last["new_value"]) == sim.cfg["advertise_margin_s"]
    assert sim.db.scalar("SELECT COUNT(*) FROM audit_logs WHERE action = 'THRESHOLD'") > 0


def test_bandit_can_be_turned_off():
    sim = SCENARIOS["random-load"](seed=4, config=Config(overrides={"bandit_enabled": False, "bandit_period_s": 60}))
    assert not sim.registry.changes("advertise_margin_s")
    assert all(z.margin == sim.cfg["advertise_margin_s"] for z in sim.zones.values())


def test_registry_ids_are_unique():
    reg = ChangeRegistry()
    a = reg.record("x", "k", 1, 2, 0.0)
    b = reg.record("y", "k", 2, 3, 1.0)
    assert a["audit_id"] != b["audit_id"] and len(reg.changes("k")) == 2
