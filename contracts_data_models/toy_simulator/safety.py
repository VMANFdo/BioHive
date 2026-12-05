"""SafetyState: the safety stops currently in force, as one agent has heard them.

Stops are retained on one topic per scope and target, so an agent that starts during a stop
receives it, and SAFETY_CLEAR replaces it. A stop is a hard constraint: nothing weighs it.
"""
from __future__ import annotations

from biohive_contracts import Event, SafetyScope
from biohive_contracts.models import SafetyCommand

__all__ = ["SafetyState"]


class SafetyState:
    def __init__(self):
        self._active: set[tuple[SafetyScope, str | None]] = set()

    def apply(self, event: Event, cmd: SafetyCommand) -> None:
        key = (cmd.scope, cmd.target)
        if event == Event.SAFETY_STOP:
            self._active.add(key)
        else:
            self._active.discard(key)

    def blocks(self, worker_id: str, zone: str, *nodes: str | None) -> bool:
        """True if this worker, or any of these graph nodes, is under a stop."""
        places = [n for n in nodes if n]
        zones = {str(zone), *(n.split("-")[0] for n in places)}
        for scope, target in self._active:
            if (scope == SafetyScope.ALL or target is None          # no target named: stop everything
                    or (scope == SafetyScope.RESOURCE and target == worker_id)
                    or (scope == SafetyScope.ZONE and target in zones)
                    or (scope == SafetyScope.AISLE and target in places)):
                return True
        return False
