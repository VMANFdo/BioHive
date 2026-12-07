"""Task Allocation (component 07): hard constraints, owner re-scoring, ties, look-ahead (A1), batching
and 2-opt (A2), expected gain (A3), cost explanations (A6)."""
import math

from hypothesis import given, settings, strategies as st

from biohive_contracts import COST_TERMS, Config, WorkerStatus, ZoneId, cost_seconds
from biohive_contracts.models import CostComponents, TaskBid, WorkerStatusMsg
from biohive_sim.allocation import components, eligible, form_batches, route_length, sequence
from biohive_sim.scenarios import SCENARIOS
from biohive_sim.sim import Simulation

TASK = {"task_id": "T1", "required_caps": "PICKING", "task_type": "PICKING", "graph_node": "C-04", "est_duration_s": 20.0,
        "deadline_sim": None, "priority": "NORMAL", "quantity": 1, "remaining_qty": 1}


def ws(wid, *, status="AVAILABLE", caps=("PICKING",), rtype="HUMAN", battery=None, loc="C-HUB", zone="C", active=None,
       queue_s=0.0, load=0.0):
    return WorkerStatusMsg(worker_id=wid, resource_type=rtype, home_zone=zone, zone=zone, location=loc, status=status,
                           load=load, queue_s=queue_s, capabilities=list(caps), active_task_id=active, battery=battery,
                           sim_time=0)


def test_eligible_removal_reasons():
    cfg = Config()
    workers = [ws("OK"), ws("BUSY", status="ASSIGNED", active="T0"), ws("CAP", caps=("PACKING",)),
               ws("LOWBAT", rtype="AMR", caps=("ROBOT_PICKING", "PICKING"), battery=0.1), ws("EXCL"), ws("STALE"),
               ws("OTHERZONE", zone="A")]
    seen = {w.worker_id: 100.0 for w in workers}
    seen["STALE"] = 50.0
    ok, removed = eligible(workers, TASK, 100.0, cfg, zone="C", exclude={"EXCL"}, stale_s=15.0, seen=seen)
    assert [w.worker_id for w in ok] == ["OK"]
    assert {r.option: r.constraint for r in removed} == {
        "BUSY": "STATUS_ASSIGNED", "CAP": "CAPABILITY", "LOWBAT": "BATTERY_INSUFFICIENT", "EXCL": "EXCLUDED",
        "STALE": "STALE_STATUS"}                                         # other zone: not even an option


def owner_with_task(seed=11):
    """Zone C execution-only for a moment, with one AVAILABLE task and every local worker excluded."""
    sim = Simulation(seed=seed)
    za = sim.zones["C"]
    za.allocate = False
    sim.submit_order("ORD-T", [("SKU-340", 1)], "NORMAL", prefer_zones=["C"])
    sim.run(2)
    t = sim.db.one("SELECT * FROM tasks WHERE order_id = 'ORD-T'")
    for w in sim.db.all("SELECT worker_id FROM workers WHERE home_zone = 'C'"):
        za.exclude_worker(t["task_id"], w["worker_id"], math.inf)
    za.allocate = True
    return sim, za, t


def test_owner_rescoring_ignores_the_bidders_own_numbers():
    sim, za, t = owner_with_task()
    a = sim.db.scalar("SELECT worker_id FROM workers WHERE home_zone = 'A' AND resource_type = 'HUMAN' ORDER BY worker_id")
    d = sim.db.scalar("SELECT worker_id FROM workers WHERE home_zone = 'D' AND resource_type = 'HUMAN' ORDER BY worker_id")
    assert za.cnet.advertise(t, sim.clock.now() + 100, "TEST")
    cheap = CostComponents(t_travel=30, t_queue=0, t_cong=0, t_handle=20, load=0.1)
    dear = CostComponents(t_travel=90, t_queue=0, t_cong=0, t_handle=20, load=0.1)
    za.cnet.on_bid(None, TaskBid(bid_id="BID-A-1", task_id=t["task_id"], bidder_zone=ZoneId.A, worker_id=a, components=cheap,
                                 bidder_cost_s=900.0, hold_until_sim=sim.clock.now() + 5))
    za.cnet.on_bid(None, TaskBid(bid_id="BID-D-1", task_id=t["task_id"], bidder_zone=ZoneId.D, worker_id=d, components=dear,
                                 bidder_cost_s=1.0, hold_until_sim=sim.clock.now() + 5))
    sim.clock.advance(sim.cfg["bid_window_s"] + 0.5)
    za.cnet.close_windows()
    assert sim.ledger.task(t["task_id"])["assigned_worker"] == a
    award = [r for r in za.decisions if r.type.value == "AWARD"][-1]
    assert award.chosen == a and [o.option for o in award.options] == [f"{a}@A", f"{d}@D"]
    assert all(set(o.terms) == set(COST_TERMS) for o in award.options)          # A6
    assert {r.constraint for r in award.removed} == {"EXCLUDED"}                # every removed local worker listed


def test_ties_break_by_load_then_worker_id():
    sim = Simulation(seed=12, config=Config(overrides={"lambda_load": 0.0}))
    za = sim.zones["C"]
    now = sim.clock.now()
    za.workers = {w.worker_id: w for w in (ws("W9", loc="C-HUB"), ws("W8", loc="C-HUB"), ws("W7", loc="C-HUB"))}
    za.seen = {w: now for w in za.workers}
    cands, _ = za._candidates(TASK, set())
    assert [c[2] for c in cands] == ["W7", "W8", "W9"] and len({c[0] for c in cands}) == 1


def test_lookahead_candidate_beats_a_far_idle_worker():
    sim = Simulation(seed=13)
    cfg = sim.cfg
    busy = ws("NEAR", status="IN_PROGRESS", loc="C-04", active="T0", queue_s=8.0)
    far = ws("FAR", loc="A-HUB", zone="C")
    c_busy = components(busy, TASK, sim.world, sim.est, cfg, from_node="C-04", t_queue=8.0, load=(8 + 40) / 300)
    c_far = components(far, TASK, sim.world, sim.est, cfg, load=40 / 300)
    assert cost_seconds(c_busy, cfg, 0, None)[0] < cost_seconds(c_far, cfg, 0, None)[0]


def test_lookahead_puts_queue_and_load_terms_into_decisions():
    sim = SCENARIOS["random-load"](seed=1)
    queued = [r for r in sim.log.records if r.type.value == "ASSIGN" and "look-ahead" in r.reason]
    assert queued
    top = queued[0].options[0]
    assert top.terms["queue"] > 0 and top.terms["load"] > 0
    off = SCENARIOS["random-load"](seed=1, config=Config(overrides={"lambda_load": 0.0})).kpis()
    assert off != sim.kpis()                                    # the no_load_spreading ablation now matters


def test_assign_records_have_all_eight_terms_and_removed_candidates():
    sim = SCENARIOS["workload-spike"](seed=2)
    recs = [r for r in sim.log.records if r.type.value in ("ASSIGN", "AWARD") and r.chosen]
    assert recs
    for r in recs:
        assert r.options, r
        for o in r.options[:5]:
            assert set(o.terms) == set(COST_TERMS)
    assert any(r.removed for r in recs)


def batch_task(i, node, qty=1, deadline=None, prio="NORMAL"):
    return {"task_id": f"T{i}", "graph_node": node, "quantity": qty, "remaining_qty": qty, "deadline_sim": deadline,
            "priority": prio, "required_caps": "PICKING", "task_type": "PICKING", "est_duration_s": 20.0}


def test_batching_respects_tote_capacity_deadline_spread_and_urgency():
    sim = Simulation(seed=14)
    cfg = sim.cfg
    dist = sim.world.distance
    ts = [batch_task(i, n, qty=8) for i, n in enumerate(["C-01", "C-02", "C-03", "C-04"])]
    for b in form_batches(ts, cfg, "C-HUB", dist):
        assert sum(t["quantity"] for t in b) <= cfg["tote_capacity_units"]
    # star layout: aisles meet only at the hub, so only stops in the SAME aisle save travel
    assert len(form_batches([batch_task(1, "C-01"), batch_task(2, "C-02")], cfg, "C-HUB", dist)) == 2
    loops = Simulation(seed=14, config=Config(overrides={"layout": "loops"}))   # cross-aisles: neighbours batch
    ts = [batch_task(1, "C-01", deadline=100), batch_task(2, "C-02", deadline=150), batch_task(3, "C-01", deadline=400),
          batch_task(4, "C-04", prio="URGENT")]
    batches = form_batches(ts, cfg, "C-HUB", loops.world.distance)
    by = {t["task_id"]: i for i, b in enumerate(batches) for t in b}
    assert by["T1"] == by["T2"] and by["T3"] != by["T1"]
    assert [len(b) for b in batches if b[0]["priority"] == "URGENT"] == [1]


@settings(max_examples=60, deadline=None)
@given(st.lists(st.tuples(st.integers(0, 100), st.integers(0, 100)), min_size=2, max_size=8))
def test_two_opt_never_makes_the_route_longer(points):
    nodes = [f"P{i}" for i in range(len(points))]
    xy = dict(zip(nodes, points)) | {"S": (0, 0)}
    dist = lambda a, b: math.dist(xy[a], xy[b])
    nn = sequence("S", nodes, dist, max_passes=0)
    opt = sequence("S", nodes, dist, max_passes=50)
    assert sorted(opt) == list(range(len(nodes)))
    assert route_length("S", [nodes[i] for i in opt], dist) <= route_length("S", [nodes[i] for i in nn], dist) + 1e-9


def test_batch_members_share_one_worker_and_fit_the_tote():
    sim = SCENARIOS["random-load-multiline"](seed=1)
    assert sim.monitor.violations == [] and sim.bus.errors == []
    rows = sim.db.all("SELECT a.batch_id, COUNT(DISTINCT a.worker_id) AS w, SUM(t.quantity) AS q FROM task_assignments a "
                      "JOIN tasks t ON t.task_id = a.task_id WHERE a.batch_id IS NOT NULL GROUP BY a.batch_id")
    assert rows
    assert all(r["w"] == 1 and r["q"] <= sim.cfg["tote_capacity_units"] for r in rows)
    on = sim.kpis()
    off = SCENARIOS["random-load-multiline"](seed=1, config=Config(overrides={"batching": False})).kpis()
    assert on["travel_m_per_unit"] <= 0.85 * off["travel_m_per_unit"]           # >= 15 % less travel per unit
    assert on["on_time_rate"] >= off["on_time_rate"]


def test_expected_gain_suppresses_useless_advertisements():
    sim, za, t = owner_with_task(seed=15)
    targets = [ZoneId.A, ZoneId.D]
    gain, p_any, _ = za.cnet.expected_gain(t, sim.clock.now() + 300, targets)
    assert p_any == 0.75 and gain > sim.cfg["advertise_min_gain_s"]           # prior 1/2 per neighbour
    for _ in range(40):                                                        # neighbours never bid
        za.est.update("bid:A", 0.0)
        za.est.update("bid:D", 0.0)
    gain, p_any, _ = za.cnet.expected_gain(t, sim.clock.now() + 300, targets)
    assert p_any < sim.cfg["advertise_min_p_bid"]
    za.signals.spike = {"sid": "x", "since": 0, "pub": 0, "dec": "d", "severity": "CRITICAL"}
    za.exclude.clear()
    for w in list(za.workers):                       # local workers exist but are all busy: not "no capacity"
        za.workers[w] = za.workers[w].model_copy(update={"status": WorkerStatus.IN_PROGRESS, "active_task_id": "T0"})
    za._allocate(za._owned())
    rec = [r for r in za.decisions if r.type.value == "ADVERTISE"][-1]
    assert rec.chosen is None and "not advertised" in rec.reason
