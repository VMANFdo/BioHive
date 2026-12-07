"""Task state machine v2 (spec §12.7). The single source of truth for legal task transitions.

Rules
  * a task never leaves a final state (COMPLETED, CANCELLED, FAILED)
  * a task never moves from CREATED straight to COMPLETED
  * ON_HOLD (safety stop) pauses ACCEPTED / IN_PROGRESS and returns to the state it came from
  * every owned state has a lease (RESERVED short, ACCEPTED / IN_PROGRESS renewed)

v2 changes from v1: + ON_HOLD and its arrows. Self-selection by a Resource Agent uses the
existing AVAILABLE -> RESERVED arrow. After a DECLINE the owner moves RESERVED -> AVAILABLE and
reserves the next-best bid at once (AVAILABLE -> RESERVED); a decline does not count as a
reassignment, a lost worker or an expired lease does (the Ledger decides which).
"""
from .enums import TaskState as S

FINAL_STATES = frozenset({S.COMPLETED, S.CANCELLED, S.FAILED})
NON_FINAL = frozenset(s for s in S if s not in FINAL_STATES)

TRANSITIONS: dict[S, set[S]] = {
    S.CREATED: {S.AVAILABLE},
    S.AVAILABLE: {S.RESERVED, S.ADVERTISED},
    S.ADVERTISED: {S.BIDDING, S.AVAILABLE},          # first bid / no bids (hops + 1)
    S.BIDDING: {S.RESERVED, S.AVAILABLE},            # best bid / no valid bid
    S.RESERVED: {S.ACCEPTED, S.AVAILABLE},           # confirm / lease expired or declined
    S.ACCEPTED: {S.IN_PROGRESS, S.AVAILABLE, S.ON_HOLD},
    S.IN_PROGRESS: {S.COMPLETED, S.AVAILABLE, S.ON_HOLD},
    S.ON_HOLD: {S.ACCEPTED, S.IN_PROGRESS},          # SAFETY_CLEAR -> previous state
    S.COMPLETED: set(),
    S.CANCELLED: set(),
    S.FAILED: set(),
}
for _s in NON_FINAL:
    TRANSITIONS[_s].add(S.CANCELLED)
    TRANSITIONS[_s].add(S.FAILED)

# States in which a task is owned by a worker and must hold a valid lease.
LEASED_STATES = frozenset({S.RESERVED, S.ACCEPTED, S.IN_PROGRESS})
# Lease is paused (not expired) while ON_HOLD.
PAUSED_LEASE_STATES = frozenset({S.ON_HOLD})
# States in which a task is waiting for a worker (zone may allocate / advertise it).
WAITING_STATES = frozenset({S.AVAILABLE, S.ADVERTISED, S.BIDDING})

# Transitions that count as a reassignment (increment tasks.reassign_count).
REASSIGNMENTS = frozenset({
    (S.RESERVED, S.AVAILABLE),
    (S.ACCEPTED, S.AVAILABLE),
    (S.IN_PROGRESS, S.AVAILABLE),
})


class IllegalTransition(ValueError):
    pass


def can_transition(src: S, dst: S) -> bool:
    return S(dst) in TRANSITIONS[S(src)]


def assert_transition(src: S, dst: S) -> None:
    if not can_transition(src, dst):
        raise IllegalTransition(f"{src} -> {dst} is not allowed")


def is_final(state: S) -> bool:
    return S(state) in FINAL_STATES


# ---------------------------------------------------------------- generated documentation (SM1)
# Every legal arrow with its event / condition, in the order of spec §12.7. A test checks that this
# table and TRANSITIONS describe exactly the same arrows, so the spec table can be regenerated:
#     python -m biohive_contracts.state_machine --markdown
ARROW_DOC: dict[tuple[S, S], str] = {
    (S.CREATED, S.AVAILABLE): "Validated; zone and location bound",
    (S.AVAILABLE, S.RESERVED): "Local candidate selected (CAS); self-selected by a Resource Agent (low-priority "
                               "types); look-ahead reservation (queued behind the worker's current task); "
                               "pick batch reserved all-or-nothing",
    (S.AVAILABLE, S.ADVERTISED): "Advertise rule met (07 C)",
    (S.ADVERTISED, S.BIDDING): "First bid received",
    (S.ADVERTISED, S.AVAILABLE): "Window ends, no bids (hops + 1; at max -> ESCALATED L2)",
    (S.BIDDING, S.RESERVED): "Best bid selected (CAS)",
    (S.BIDDING, S.AVAILABLE): "Window ends, no valid bid (hops + 1)",
    (S.RESERVED, S.ACCEPTED): "Resource Agent confirms within lease (a queued task only after activation)",
    (S.RESERVED, S.AVAILABLE): "Lease expires, decline, or URGENT pre-emption (then next-best bid -> RESERVED)",
    (S.ACCEPTED, S.IN_PROGRESS): "Worker starts",
    (S.ACCEPTED, S.AVAILABLE): "Worker lost, lease expired (reassign + 1) or URGENT pre-emption (not started)",
    (S.ACCEPTED, S.ON_HOLD): "SAFETY_STOP affecting route or location (lease paused)",
    (S.IN_PROGRESS, S.COMPLETED): "All lines confirmed",
    (S.IN_PROGRESS, S.AVAILABLE): "Worker lost or lease expired, some lines done: remaining_qty (reassign + 1)",
    (S.IN_PROGRESS, S.ON_HOLD): "SAFETY_STOP affecting route or location (lease paused)",
    (S.ON_HOLD, S.ACCEPTED): "SAFETY_CLEAR -> previous state (lease resumes)",
    (S.ON_HOLD, S.IN_PROGRESS): "SAFETY_CLEAR -> previous state (lease resumes)",
}
CANCEL_DOC = "Order cancelled (picked lines -> RETURN_TO_STOCK)"
FAIL_DOC = "Unrecoverable error or reassign count > limit"


def documented_arrows() -> set[tuple[S, S]]:
    arrows = set(ARROW_DOC)
    for s in NON_FINAL:
        arrows |= {(s, S.CANCELLED), (s, S.FAILED)}
    return arrows


def markdown_table() -> str:
    """The transition table of spec §12.7, generated from the code."""
    rows = ["| From | Event / condition | To |", "| --- | --- | --- |"]
    order = list(S)
    for (src, dst), doc in sorted(ARROW_DOC.items(), key=lambda kv: (order.index(kv[0][0]), order.index(kv[0][1]))):
        rows.append(f"| {src.value} | {doc} | {dst.value} |")
    rows.append(f"| any non-final | {CANCEL_DOC} | CANCELLED |")
    rows.append(f"| any non-final | {FAIL_DOC} | FAILED |")
    legal = sum(can_transition(a, b) for a in S for b in S)
    rows.append("")
    rows.append(f"{legal} legal arrows ({len(ARROW_DOC)} listed + CANCELLED / FAILED from {len(NON_FINAL)} non-final "
                f"states). Final: {', '.join(s.value for s in S if s in FINAL_STATES)}.")
    return "\n".join(rows)


if __name__ == "__main__":  # pragma: no cover
    import sys
    if "--markdown" in sys.argv:
        print(markdown_table())
    else:
        print("usage: python -m biohive_contracts.state_machine --markdown")
