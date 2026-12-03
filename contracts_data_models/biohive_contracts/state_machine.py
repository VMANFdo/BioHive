"""Task state machine. The single source of truth for legal task transitions.

Rule: a task can never jump from CREATED to COMPLETED, and a task in a final
state (COMPLETED, CANCELLED, FAILED) never moves again.
"""
from .enums import TaskState as S

FINAL_STATES = {S.COMPLETED, S.CANCELLED, S.FAILED}

_NON_FINAL = [s for s in S if s not in FINAL_STATES]

TRANSITIONS: dict[S, set[S]] = {
    S.CREATED: {S.AVAILABLE},
    S.AVAILABLE: {S.RESERVED, S.ADVERTISED},
    S.ADVERTISED: {S.BIDDING, S.AVAILABLE},          # no bids -> back to AVAILABLE (re-advertise)
    S.BIDDING: {S.RESERVED, S.AVAILABLE},            # best bid chosen, or none valid
    S.RESERVED: {S.ACCEPTED, S.AVAILABLE},           # lease expired / declined -> AVAILABLE
    S.ACCEPTED: {S.IN_PROGRESS, S.AVAILABLE},        # worker unavailable -> AVAILABLE
    S.IN_PROGRESS: {S.COMPLETED, S.AVAILABLE},
    S.COMPLETED: set(),
    S.CANCELLED: set(),
    S.FAILED: set(),
}
# Cancellation and failure are allowed from every non-final state. (v1.1: FAILED was only
# reachable from IN_PROGRESS, so a task whose leases kept expiring could never fail.)
for _s in _NON_FINAL:
    TRANSITIONS[_s].add(S.CANCELLED)
    TRANSITIONS[_s].add(S.FAILED)

# Transitions that count as a reassignment (increment tasks.reassign_count).
REASSIGNMENTS = {
    (S.RESERVED, S.AVAILABLE),
    (S.ACCEPTED, S.AVAILABLE),
    (S.IN_PROGRESS, S.AVAILABLE),
}

MAX_REASSIGNMENTS = 3  # after this a task goes to FAILED instead of AVAILABLE


class IllegalTransition(ValueError):
    pass


def can_transition(src: S, dst: S) -> bool:
    return dst in TRANSITIONS[S(src)]


def assert_transition(src: S, dst: S) -> None:
    if not can_transition(src, dst):
        raise IllegalTransition(f"{src} -> {dst} is not allowed")


def is_final(state: S) -> bool:
    return S(state) in FINAL_STATES
