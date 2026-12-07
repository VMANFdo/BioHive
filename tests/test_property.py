"""Property-based tests (spec §17.2): random sequences of ledger commands, in random order and with
duplicates, must never break a runtime invariant. Commands may be refused; state may never be wrong."""
import os

from hypothesis import HealthCheck, given, settings, strategies as st

import seed
from biohive_contracts import Config
from biohive_core.ledger import Conflict, Ledger, LedgerError, Rejected
from biohive_sim.invariants import InvariantMonitor

WORKERS = ["W1", "W2", "W4", "W7", "R1", "R3"]
ZONES = ["A", "B", "C", "D"]
SKUS = ["SKU-101", "SKU-205", "SKU-310"]

op = st.one_of(
    st.tuples(st.just("order"), st.sampled_from(SKUS), st.integers(1, 40)),
    st.tuples(st.just("reserve"), st.integers(0, 9), st.sampled_from(WORKERS), st.sampled_from(ZONES)),
    st.tuples(st.just("accept"), st.integers(0, 9)),
    st.tuples(st.just("start"), st.integers(0, 9)),
    st.tuples(st.just("confirm"), st.integers(0, 9), st.integers(1, 3), st.integers(0, 2)),
    st.tuples(st.just("complete"), st.integers(0, 9)),
    st.tuples(st.just("advertise"), st.integers(0, 9)),
    st.tuples(st.just("nobids"), st.integers(0, 9)),
    st.tuples(st.just("hold"), st.integers(0, 9), st.sampled_from(WORKERS)),
    st.tuples(st.just("short"), st.integers(0, 9), st.integers(1, 2)),
    st.tuples(st.just("tick"), st.integers(1, 40)),
    st.tuples(st.just("cancel"), st.integers(0, 5)),
    st.tuples(st.just("safety"), st.integers(0, 9)),
    # Member 1 commands: look-ahead, batches, pre-emption, pre-emptive loans, release
    st.tuples(st.just("next"), st.integers(0, 9), st.sampled_from(WORKERS), st.sampled_from(ZONES)),
    st.tuples(st.just("batch"), st.integers(0, 9), st.integers(1, 3), st.sampled_from(WORKERS)),
    st.tuples(st.just("preempt"), st.integers(0, 9)),
    st.tuples(st.just("release"), st.integers(0, 9)),
    st.tuples(st.just("loan"), st.integers(0, 9), st.sampled_from(WORKERS), st.sampled_from(ZONES)),
    st.tuples(st.just("endloan"), st.integers(0, 9)),
)

# BIOHIVE_PROPERTY_EXAMPLES=1500 for the full run required when ledger use changes (M1 guide 8.2)
EXAMPLES = int(os.environ.get("BIOHIVE_PROPERTY_EXAMPLES", "60"))


@settings(max_examples=EXAMPLES, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.lists(op, min_size=5, max_size=60))
def test_random_command_sequences_keep_every_invariant(ops):
    db = seed.build(":memory:")
    L = Ledger(db, Config())
    mon = InvariantMonitor(db)
    now, n_orders = 0.0, 0

    def task(i):
        rows = db.all("SELECT * FROM tasks ORDER BY task_id")
        return rows[i % len(rows)] if rows else None

    for o in ops:
        kind = o[0]
        t = task(o[1]) if kind not in ("order", "tick") and len(o) > 1 else None
        try:
            if kind == "order":
                n_orders += 1
                if L.accept_order(f"O{n_orders}", [(o[1], o[2])], "NORMAL", now)[0]:
                    L.plan_order(f"O{n_orders}", now)
            elif kind == "tick":
                now += o[1]
                L.expire_holds(now)
                L.expire_leases(now)
            elif kind == "cancel":
                L.cancel_order(f"O{o[1] + 1}", now)
            elif t is None:
                continue
            elif kind == "reserve":
                L.reserve_task(t["task_id"], o[2], o[3], t["version"], now)
            elif kind == "accept":
                L.accept(t["task_id"], t["reservation_id"], t["assigned_worker"], t["owner_zone"], now)
            elif kind == "start":
                L.start(t["task_id"], t["assigned_worker"], t["owner_zone"], now)
            elif kind == "confirm":
                L.confirm_line(t["task_id"], t["assigned_worker"] or "W1", o[2], now, key=f"{t['task_id']}-{o[3]}")
            elif kind == "complete":
                L.complete(t["task_id"], t["owner_zone"], now)
            elif kind == "advertise":
                L.advertise(t["task_id"], t["owner_zone"], now)
            elif kind == "nobids":
                L.no_bids(t["task_id"], t["owner_zone"], now)
            elif kind == "hold":
                L.place_hold(o[2], t["task_id"], "B", now + 3, now)
            elif kind == "next":
                L.reserve_next(t["task_id"], o[2], o[3], t["version"], now)
            elif kind == "batch":
                rows = db.all("SELECT * FROM tasks ORDER BY task_id")
                members = [rows[(o[1] + k) % len(rows)] for k in range(o[2] + 1)]
                members = list({m["task_id"]: m for m in members}.values())
                L.reserve_batch([m["task_id"] for m in members], o[3], members[0]["owner_zone"],
                                [m["version"] for m in members], now)
            elif kind == "preempt":
                L.preempt(t["task_id"], t["owner_zone"], now)
            elif kind == "release":
                L.release(t["task_id"], t["owner_zone"], now, "WORKER_OFFLINE", reassign=True)
            elif kind == "loan":
                w = L.worker(o[2])
                L.start_loan(o[2], w["home_zone"], o[3], now)
            elif kind == "endloan":
                loans = L.active_loans()
                if loans:
                    L.end_loan(loans[o[1] % len(loans)]["loan_id"], now)
            elif kind == "short":
                L.report_short(t["task_id"], t["assigned_worker"] or "W1", o[2], now, key=f"s-{t['task_id']}")
            elif kind == "safety":
                if t["state"] in ("ACCEPTED", "IN_PROGRESS"):
                    L.hold_for_safety(t["task_id"], now)
                elif t["state"] == "ON_HOLD":
                    L.resume_after_safety(t["task_id"], now)
        except (Rejected, Conflict, LedgerError):
            pass
        found = mon.check(now)
        assert not found, f"after {o}: {found}"
