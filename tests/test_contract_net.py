"""Contract net with holds (07 C): holds, BID_LOST, late bids, DECLINE -> runner-up, no bids -> hops ->
escalation -> arbitration (Z2), self-protection (Z1), fairness counters (A5)."""
import math
from types import SimpleNamespace

from biohive_contracts import Event, ZoneId
from biohive_contracts.models import CostComponents, Decline, TaskBid
from biohive_sim.scenarios import SCENARIOS
from biohive_sim.sim import Simulation

ENV = SimpleNamespace(message_id="MSG-test")


def c_tasks(sim, n, seed_skus=("SKU-340", "SKU-310", "SKU-230")):
    """n AVAILABLE tasks owned by zone C, with every C worker excluded from them."""
    za = sim.zones["C"]
    za.allocate = False
    for i in range(n):
        sim.submit_order(f"ORD-CN{i}", [(seed_skus[i % len(seed_skus)], 1)], "NORMAL", prefer_zones=["C"])
    sim.run(2)
    ts = sim.db.all("SELECT * FROM tasks WHERE order_id LIKE 'ORD-CN%' ORDER BY task_id")
    for t in ts:
        for w in sim.db.all("SELECT worker_id FROM workers WHERE home_zone = 'C'"):
            za.exclude_worker(t["task_id"], w["worker_id"], math.inf)
    za.allocate = True
    return za, ts


def bid(task_id, zone, worker, travel):
    return TaskBid(bid_id=f"BID-{zone}-{worker}", task_id=task_id, bidder_zone=ZoneId(zone), worker_id=worker,
                   components=CostComponents(t_travel=travel, t_queue=0, t_cong=0, t_handle=20, load=0.1),
                   bidder_cost_s=0.0, hold_until_sim=99.0)


def test_one_hold_per_worker_across_two_simultaneous_advertisements_and_bid_lost_releases_it():
    sim = Simulation(seed=21)
    za, ts = c_tasks(sim, 2)
    for t in ts:
        assert za.cnet.advertise(t, sim.clock.now() + 200, "TEST")
    sim.step()                                                   # neighbours bid
    holds = sim.db.all("SELECT worker_id, task_id FROM bid_holds WHERE released = 0")
    assert holds and len({h["worker_id"] for h in holds}) == len(holds)
    sim.run(4)                                                   # windows close, losers get BID_LOST
    assert sim.bus.count(Event.BID_LOST) >= 1
    lost = {(e.env.payload["worker_id"], e.env.payload["task_id"]) for e in sim.bus.events(Event.BID_LOST)}
    still = {(h["worker_id"], h["task_id"]) for h in sim.db.all("SELECT worker_id, task_id FROM bid_holds WHERE released = 0")}
    assert not (lost & still)
    assert sim.monitor.violations == []


def test_late_bid_is_ignored():
    sim = Simulation(seed=22)
    za, (t,) = c_tasks(sim, 1)
    za.cnet.advertise(t, sim.clock.now() + 200, "TEST")
    sim.clock.advance(sim.cfg["bid_window_s"] + 1)
    za.cnet.on_bid(ENV, bid(t["task_id"], "A", "W1", 30))
    assert za.stats["late_bid"] == 1
    assert sim.db.scalar("SELECT COUNT(*) FROM task_bids WHERE task_id = ?", (t["task_id"],)) == 0


def test_decline_goes_to_the_runner_up_without_re_advertising():
    sim = Simulation(seed=23)
    za, (t,) = c_tasks(sim, 1)
    a = sim.db.scalar("SELECT worker_id FROM workers WHERE home_zone = 'A' AND resource_type = 'HUMAN' ORDER BY worker_id")
    d = sim.db.scalar("SELECT worker_id FROM workers WHERE home_zone = 'D' AND resource_type = 'HUMAN' ORDER BY worker_id")
    za.cnet.advertise(t, sim.clock.now() + 200, "TEST")
    za.cnet.on_bid(ENV, bid(t["task_id"], "A", a, 30))
    za.cnet.on_bid(ENV, bid(t["task_id"], "D", d, 60))
    sim.clock.advance(sim.cfg["bid_window_s"] + 0.5)
    za.cnet.close_windows()
    row = sim.ledger.task(t["task_id"])
    assert row["assigned_worker"] == a
    ads = sim.bus.count(Event.TASK_ADVERTISEMENT)
    za._on_decline(ENV, Decline(task_id=t["task_id"], reservation_id=row["reservation_id"], worker_id=a, reason="BUSY"))
    assert sim.ledger.task(t["task_id"])["assigned_worker"] == d
    assert sim.bus.count(Event.TASK_ADVERTISEMENT) == ads
    assert [r for r in za.decisions if r.type.value == "AWARD"][-1].reason.startswith("runner-up")
    assert a in za.excluded(t["task_id"])                       # declined: excluded for exclude_decline_s
    sim.clock.advance(sim.cfg["exclude_decline_s"] + 1)
    assert a not in za.excluded(t["task_id"])                   # A7: a DECLINE is not forever


def test_no_bids_raise_hops_then_escalate_then_arbitration_re_advertises():
    sim = Simulation(seed=24)
    za, (t,) = c_tasks(sim, 1)
    for z in "ABD":
        sim.zones[z].cooperation = False                        # every neighbour is busy: nobody bids
    sim.run_until(lambda: sim.bus.count(Event.ARBITRATION_DECISION) >= 1, timeout=60)
    hops = [r["hops"] for r in sim.db.all("SELECT hops FROM tasks WHERE task_id = ?", (t["task_id"],))]
    assert hops == [sim.cfg["max_hops"]]
    assert sim.bus.count(Event.ESCALATED) == 1
    ranking = sim.bus.events(Event.ARBITRATION_DECISION)[0].env.payload["ranking"]
    assert ranking[0] != "C"                                     # C is the loaded zone
    sim.step()
    re_ad = [r for r in za.decisions if r.type.value == "ADVERTISE" and r.reason.startswith("ARBITRATION")]
    assert re_ad and re_ad[0].chosen.split(",") == [z for z in ranking if z != "C"]
    ad = [e for e in sim.bus.events(Event.TASK_ADVERTISEMENT) if e.env.payload["radius"] == 3]
    assert ad and ad[0].topic.endswith(f"/{ranking[0]}/advertisements")   # top-ranked zone first


def test_overloaded_bidder_stays_silent():
    sim = Simulation(seed=25)
    za, (t,) = c_tasks(sim, 1)
    a = sim.zones["A"]
    a.load_60 = 2.0                                              # Z1: forecast says A is overloaded
    a.step = lambda dt: None                                     # keep the forecast fixed for this tick
    za.cnet.advertise(t, sim.clock.now() + 200, "TEST")
    sim.step()
    assert not [e for e in sim.bus.events(Event.TASK_BID) if e.env.payload["bidder_zone"] == "A"]
    silent = [r for r in a.decisions if r.type.value == "BID" and r.chosen is None]
    assert silent and silent[0].reason.startswith("silent: load_60")


def test_spiking_zone_never_wins_a_neighbours_task_and_fairness_is_counted():
    sim = SCENARIOS["workload-spike"](seed=3)
    won_by_c = [e for e in sim.bus.events(Event.AWARD) if e.env.payload["worker_zone"] == "C" and e.env.payload["owner_zone"] != "C"]
    assert won_by_c == []
    given = sum(z.cnet.help_given for z in sim.zones.values())
    assert given == sim.zones["C"].cnet.help_received > 0
    status = [e.env.payload for e in sim.bus.events(Event.ZONE_STATUS) if e.env.payload["zone"] == "C"][-1]
    assert status["help_received"] == sim.zones["C"].cnet.help_received
