"""Independent Safety Layer (spec component 16) wrapping Simulation externally.

Operates independently of the message bus (InMemoryBus / MqttBus) so safety stops
still freeze affected workers/AMRs and hold tasks in the Ledger even when the bus
is partitioned, lossy, or completely down.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Optional

from biohive_contracts import Event, SafetyScope
from biohive_contracts.models import SafetyCommand
from biohive_core.ledger import Conflict, LedgerError, Rejected


@dataclass
class SafetyStopRecord:
    stop_id: str
    scope: SafetyScope
    target: Optional[str]
    reason: str
    sim_time: float
    held_tasks: list[str] = field(default_factory=list)
    frozen_workers: list[str] = field(default_factory=list)
    active: bool = True
    cleared_sim: Optional[float] = None

    def to_dict(self) -> dict:
        return {
            "stop_id": self.stop_id,
            "scope": self.scope.value,
            "target": self.target,
            "reason": self.reason,
            "sim_time": round(self.sim_time, 3),
            "held_tasks": list(self.held_tasks),
            "frozen_workers": list(self.frozen_workers),
            "active": self.active,
            "cleared_sim": round(self.cleared_sim, 3) if self.cleared_sim is not None else None,
        }


class IndependentSafetyLayer:
    """Hard-constraint safety stop & recovery controller operating outside the broker."""

    def __init__(self, sim):
        self.sim = sim
        self._seq = itertools.count(1)
        self.stops: dict[str, SafetyStopRecord] = {}
        self.incidents: list[dict] = []
        self._frozen_by_stop: dict[str, set[str]] = {}
        self._held_by_stop: dict[str, list[str]] = {}
        self._stopped_aisles: dict[str, set[str]] = {}

    def _affected_workers(self, scope: SafetyScope, target: Optional[str]) -> list[str]:
        out: list[str] = []
        for wid, r in sorted(self.sim.resources.items()):
            if scope == SafetyScope.ALL:
                out.append(wid)
            elif scope == SafetyScope.ZONE and target and r.zone.value == str(target):
                out.append(wid)
            elif scope == SafetyScope.AISLE and target:
                in_aisle = r.node == target or (r.path and r.path[0] == target) or wid in self.sim.world.occupants.get(target, set())
                if in_aisle:
                    out.append(wid)
            elif scope == SafetyScope.RESOURCE and target and wid == str(target):
                out.append(wid)
        return out

    def trigger_stop(self, scope: SafetyScope | str, target: Optional[str] = None, reason: str = "OPERATOR_SAFETY_STOP") -> dict:
        sc = SafetyScope(scope)
        tgt = str(target) if target else None
        now = self.sim.clock.now()
        stop_id = f"STOP-{next(self._seq):04d}"

        if sc == SafetyScope.AISLE and tgt:
            self.sim.world.blocked.add(tgt)
            self.sim.world.invalidate()
            self._stopped_aisles[stop_id] = {tgt}

        workers = self._affected_workers(sc, tgt)
        held_tasks: list[str] = []

        for wid in workers:
            r = self.sim.resources[wid]
            if r.task is not None and self.sim.ledger.available:
                tid = r.task.task_id
                try:
                    self.sim.ledger.hold_for_safety(tid, now)
                    held_tasks.append(tid)
                except (Rejected, Conflict, LedgerError):
                    pass

        rec = SafetyStopRecord(
            stop_id=stop_id,
            scope=sc,
            target=tgt,
            reason=reason,
            sim_time=now,
            held_tasks=held_tasks,
            frozen_workers=workers,
            active=True,
        )
        self.stops[stop_id] = rec
        self._frozen_by_stop[stop_id] = set(workers)
        self._held_by_stop[stop_id] = list(held_tasks)
        self.incidents.append({
            "kind": "SAFETY_STOP",
            "stop_id": stop_id,
            "scope": sc.value,
            "target": tgt,
            "reason": reason,
            "held_tasks": list(held_tasks),
            "frozen_workers": list(workers),
            "sim_time": round(now, 3),
        })

        # Best-effort publish using existing contract; stop remains enforced even if bus is down.
        try:
            self.sim.console.send(Event.SAFETY_STOP, SafetyCommand(scope=sc, target=tgt, reason=reason))
            self.sim.bus.pump()
        except Exception:
            pass
        return rec.to_dict()

    def clear_stop(
        self,
        stop_id: Optional[str] = None,
        scope: Optional[SafetyScope | str] = None,
        target: Optional[str] = None,
        reason: str = "HAZARD_CLEARED",
    ) -> list[dict]:
        now = self.sim.clock.now()
        to_clear: list[SafetyStopRecord] = []
        if stop_id and stop_id in self.stops and self.stops[stop_id].active:
            to_clear.append(self.stops[stop_id])
        else:
            sc_filter = SafetyScope(scope) if scope else None
            for rec in self.stops.values():
                if not rec.active:
                    continue
                if sc_filter is not None and rec.scope != sc_filter:
                    continue
                if target is not None and rec.target != target:
                    continue
                to_clear.append(rec)

        cleared: list[dict] = []
        for rec in to_clear:
            rec.active = False
            rec.cleared_sim = now
            self._frozen_by_stop.pop(rec.stop_id, None)
            aisles = self._stopped_aisles.pop(rec.stop_id, set())
            for aisle in aisles:
                # Only unblock if no other active stop covers this aisle
                still_stopped = any(aisle in a_set for a_set in self._stopped_aisles.values())
                if not still_stopped:
                    self.sim.world.blocked.discard(aisle)
                    self.sim.world.invalidate()

            for tid in self._held_by_stop.pop(rec.stop_id, []):
                if self.sim.ledger.available:
                    try:
                        self.sim.ledger.resume_after_safety(tid, now)
                    except (Rejected, Conflict, LedgerError):
                        pass

            self.incidents.append({
                "kind": "SAFETY_CLEAR",
                "stop_id": rec.stop_id,
                "scope": rec.scope.value,
                "target": rec.target,
                "reason": reason,
                "sim_time": round(now, 3),
            })
            try:
                self.sim.console.send(Event.SAFETY_CLEAR, SafetyCommand(scope=rec.scope, target=rec.target, reason=reason))
                self.sim.bus.pump()
            except Exception:
                pass
            cleared.append(rec.to_dict())
        return cleared

    def is_worker_frozen(self, worker_id: str) -> bool:
        if any(rec.scope == SafetyScope.ALL and rec.active for rec in self.stops.values()):
            return True
        if any(worker_id in wset for wset in self._frozen_by_stop.values()):
            return True
        r = self.sim.resources.get(worker_id)
        if r is not None:
            for rec in self.stops.values():
                if not rec.active:
                    continue
                if rec.scope == SafetyScope.ZONE and rec.target == r.zone.value:
                    return True
                if rec.scope == SafetyScope.AISLE and rec.target and (r.node == rec.target or (r.path and r.path[0] == rec.target)):
                    return True
        return False

    def is_aisle_stopped(self, aisle_id: str) -> bool:
        return any(aisle_id in a_set for a_set in self._stopped_aisles.values())

    def state(self) -> dict:
        return {
            "active_stops": [r.to_dict() for r in self.stops.values() if r.active],
            "history": [r.to_dict() for r in self.stops.values()],
            "incidents": self.incidents[-50:],
        }
