"""Zone recovery matrix (Z6, R3): crash zone C for 20 s at awkward moments, recover from its snapshot,
reconcile with the ledger. No invariant may break and every order must finish."""
from biohive_sim.sim import Simulation

C_SKUS = ["SKU-205", "SKU-310", "SKU-340", "SKU-230"]


def finish(sim, down_s=20.0):
    sim.command("DISCONNECT_ZONE", zone="C")
    sim.run(down_s)
    sim.command("RECONNECT", zone="C")
    assert sim.run_until(sim.all_orders_done, timeout=900)
    sim.run(5)
    assert sim.monitor.violations == [], sim.monitor.violations[:3]
    assert sim.bus.errors == []
    owners = sim.db.all("SELECT task_id, COUNT(DISTINCT owner_zone) AS n FROM tasks GROUP BY task_id HAVING n > 1")
    assert owners == []
    return sim


def spike(sim, zone, n, prefix):
    skus = C_SKUS if zone == "C" else ["SKU-310", "SKU-205"]
    for i in range(n):
        sim.submit_order(f"ORD-{prefix}{i}", [(skus[i % len(skus)], 1)], "NORMAL", prefer_zones=[zone], due_in_s=120)


def test_crash_during_an_open_advertisement():
    sim = Simulation(seed=31)
    spike(sim, "C", 15, "ADV")
    assert sim.run_until(lambda: bool(sim.zones["C"].cnet.open_ads), timeout=60)
    finish(sim)


def test_crash_while_holding_a_neighbours_worker():
    sim = Simulation(seed=32)
    spike(sim, "D", 15, "HOLD")
    assert sim.run_until(lambda: bool(sim.zones["C"].cnet.my_holds), timeout=90)
    finish(sim)


def test_crash_while_in_custody():
    sim = Simulation(seed=33)
    sim.command("DISCONNECT_ZONE", zone="B")                    # B and D silent: C is D's custodian
    sim.command("DISCONNECT_ZONE", zone="D")
    for i in range(3):
        sim.submit_order(f"ORD-CUS{i}", [("SKU-310", 1)], "NORMAL", prefer_zones=["D"])
    assert sim.run_until(lambda: bool(sim.zones["C"].custody), timeout=120)
    za = sim.zones["C"]
    za.save_snapshot()
    sim.command("DISCONNECT_ZONE", zone="C")
    sim.run(20)
    sim.command("RECONNECT", zone="C")
    assert za.custody                                            # custody restored from the snapshot
    sim.command("RECONNECT", zone="B")
    sim.command("RECONNECT", zone="D")
    assert sim.run_until(sim.all_orders_done, timeout=900)
    sim.run(40)
    assert sim.monitor.violations == [] and sim.bus.errors == []
    assert not za.custody                                        # handed back once D was alive again


def test_crash_while_a_confirm_is_in_flight():
    sim = Simulation(seed=34)
    spike(sim, "C", 4, "CNF")

    def awarded_not_accepted():
        return bool(sim.db.one("SELECT 1 AS x FROM tasks WHERE owner_zone = 'C' AND state = 'RESERVED'"))

    assert sim.run_until(awarded_not_accepted, timeout=60)
    sim = finish(sim)
    assert sim.zones["C"].stats["missed_while_down"] > 0          # the CONFIRM really was lost
    resent = sum(r.stats["confirm_resent"] for r in sim.resources.values())
    expired = sim.db.scalar("SELECT COUNT(*) FROM task_history WHERE reason = 'LEASE_EXPIRED'")
    assert resent + expired > 0                                   # recovered by a resend or by the lease
