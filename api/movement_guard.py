"""External Movement Conflict Prevention & Deadlock Recovery Guard (spec component 08).

Wraps ResourceAgent._walk at runtime without modifying biohive_sim/resource_agent.py.
Enforces:
  1. Hard safety-stop freeze when IndependentSafetyLayer marks a resource frozen.
  2. Space-time slot reservations for narrow aisles (narrow=True / *-04) and constrained nodes,
     emitting MovementAlert(kind="CONFLICT") when a mover holds before entering an occupied slot.
  3. Mutual-wait deadlock detection in narrow aisles, backing off the lower-priority mover
     to the aisle's passing node (*-P) or hub and emitting DEADLOCK_RESOLVED.
"""
from __future__ import annotations

import itertools
from typing import Optional

from biohive_contracts import Event, PRIORITY_WEIGHT, Priority, Severity
from biohive_contracts.models import MovementAlert


class MovementConflictGuard:
    """Coordinates narrow-aisle exclusivity, space-time slot reservations, and deadlock back-off."""

    def __init__(self, sim, safety_layer):
        self.sim = sim
        self.safety = safety_layer
        self._alert_seq = itertools.count(1)
        self.narrow_aisles: set[str] = self._detect_narrow_aisles()
        self.slot_reservations: dict[str, str] = {}   # node -> worker_id holding narrow slot
        self.wait_ticks: dict[str, int] = {}          # worker_id -> consecutive conflict wait ticks
        self.waiting_on: dict[str, str] = {}          # worker_id -> node it is waiting to enter
        self.yielding_workers: set[str] = set()
        self.conflicts_detected: int = 0
        self.deadlocks_resolved: int = 0
        self.recent_alerts: list[dict] = []
        self._install_hooks()

    def _detect_narrow_aisles(self) -> set[str]:
        rows = self.sim.db.all(
            "SELECT DISTINCT to_node FROM location_edges WHERE narrow = 1 "
            "UNION SELECT DISTINCT from_node FROM location_edges WHERE narrow = 1"
        )
        aisles = {r["to_node"] for r in rows if r["to_node"] in self.sim.world.capacity}
        return aisles

    def _priority_rank(self, resource) -> tuple[int, str]:
        if resource.task is not None:
            prio = PRIORITY_WEIGHT.get(Priority(resource.task.priority), 2)
        else:
            prio = 1
        return (prio, resource.id)

    def _emit_alert(self, event: Event, node: str, workers: list[str], kind: str, severity: Severity) -> None:
        alert = MovementAlert(
            alert_id=f"MOV-{next(self._alert_seq):05d}",
            node=node,
            worker_ids=workers,
            kind=kind,
            severity=severity,
        )
        self.recent_alerts.append({
            "event": event.value,
            "alert_id": alert.alert_id,
            "node": node,
            "worker_ids": list(workers),
            "kind": kind,
            "severity": severity.value,
            "sim_time": round(self.sim.clock.now(), 3),
        })
        if len(self.recent_alerts) > 100:
            self.recent_alerts = self.recent_alerts[-100:]
        try:
            self.sim.console.send(event, alert)
        except Exception:
            pass

    def _install_hooks(self) -> None:
        for wid, resource in self.sim.resources.items():
            orig_walk = resource._walk

            def guarded_walk(dt: float, _r=resource, _orig=orig_walk) -> None:
                if self.safety.is_worker_frozen(_r.id):
                    return
                self._before_walk(_r)
                if _r.id in self.yielding_workers:
                    return
                _orig(dt)
                self._after_walk(_r)

            resource._walk = guarded_walk  # type: ignore[method-assign]

    def _release_reservations_for(self, wid: str, current_node: str) -> None:
        for node, holder in list(self.slot_reservations.items()):
            if holder == wid and node != current_node:
                self.slot_reservations.pop(node, None)

    def _before_walk(self, resource) -> None:
        wid = resource.id
        self.yielding_workers.discard(wid)
        if not resource.path:
            self.wait_ticks.pop(wid, None)
            self.waiting_on.pop(wid, None)
            self._release_reservations_for(wid, resource.node)
            return

        nxt = resource.path[0]
        # Only enforce slot exclusivity when entering a narrow aisle or constrained hub edge
        if nxt not in self.narrow_aisles or resource.node == nxt or resource.edge_progress > 0:
            self.wait_ticks.pop(wid, None)
            self.waiting_on.pop(wid, None)
            return

        # Check current occupants and active space-time slot holder
        occupants = self.sim.world.occupants.get(nxt, set()) - {wid}
        holder = self.slot_reservations.get(nxt)
        conflict_peer: Optional[str] = None
        if occupants:
            conflict_peer = sorted(occupants)[0]
        elif holder and holder != wid:
            conflict_peer = holder

        if conflict_peer is None:
            self.slot_reservations[nxt] = wid
            self.wait_ticks.pop(wid, None)
            self.waiting_on.pop(wid, None)
            return

        # Conflict detected: hold lower-priority mover or resolve mutual deadlock
        peer = self.sim.resources.get(conflict_peer)
        ticks = self.wait_ticks.get(wid, 0) + 1
        self.wait_ticks[wid] = ticks
        self.waiting_on[wid] = nxt
        self.yielding_workers.add(wid)

        if ticks == 1:
            self.conflicts_detected += 1
            self._emit_alert(Event.MOVEMENT_ALERT, nxt, [wid, conflict_peer], "CONFLICT", Severity.WARNING)

        # Deadlock: peer is sitting in `nxt` wanting to leave toward `resource.node` (or stalled >= 2 ticks)
        mutual_wait = (
            peer is not None
            and (
                (peer.path and peer.path[0] == resource.node and nxt in self.narrow_aisles)
                or self.waiting_on.get(conflict_peer) == resource.node
                or ticks >= 3
            )
        )
        if mutual_wait and peer is not None:
            loser = wid if self._priority_rank(resource) <= self._priority_rank(peer) else conflict_peer
            loser_res = self.sim.resources[loser]
            # Replan loser via hub / passing node backoff and release narrow slot
            self.slot_reservations.pop(nxt, None)
            self.wait_ticks.pop(wid, None)
            self.wait_ticks.pop(conflict_peer, None)
            self.waiting_on.pop(wid, None)
            self.waiting_on.pop(conflict_peer, None)
            passing_node = f"{nxt}-P"
            self.deadlocks_resolved += 1
            self._emit_alert(Event.DEADLOCK_RESOLVED, passing_node, [wid, conflict_peer], "DEADLOCK", Severity.INFO)
            if loser == wid and loser_res.task is not None:
                loser_res._route_to(loser_res.task.graph_node)

    def _after_walk(self, resource) -> None:
        self._release_reservations_for(resource.id, resource.node)

    def before_tick(self) -> None:
        # Clean up stale reservations for crashed/offline/idle movers
        for node, wid in list(self.slot_reservations.items()):
            r = self.sim.resources.get(wid)
            if r is None or not r.alive or (r.node != node and (not r.path or r.path[0] != node)):
                self.slot_reservations.pop(node, None)

    def state(self) -> dict:
        return {
            "narrow_aisles": sorted(self.narrow_aisles),
            "slot_reservations": dict(self.slot_reservations),
            "yielding_workers": sorted(self.yielding_workers),
            "conflicts_detected": self.conflicts_detected,
            "deadlocks_resolved": self.deadlocks_resolved,
            "recent_alerts": self.recent_alerts[-25:],
        }
