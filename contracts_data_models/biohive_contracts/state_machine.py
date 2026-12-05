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
