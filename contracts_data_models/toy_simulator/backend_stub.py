"""BackendStub: a stand-in for components 03 Order Manager, 02 Inventory, 09 Coordinator,
10 Task Lifecycle and 11 Fulfilment, until your teammates build the real ones.

Two jobs:
  submit_order()      validate, reserve stock atomically, create tasks, announce the plan
  on TASK_COMPLETED   move stock reserved -> picked, track the order, announce fulfilment

Study submit_order(): it is a database TRANSACTION. Either every line of the order reserves
stock and every task is created, or nothing changes (ROLLBACK).
"""
from __future__ import annotations

from collections import defaultdict

from biohive_contracts import Capability, Event, InventoryTxnType, Priority, TaskState, ZoneId, topics
from biohive_contracts.models import (
    FulfilmentProgress, InventoryEvent, OrderLine, OrderPayload, OrderPlan, PlannedTask,
    TaskCompleted, TaskCreated,
)

from .agent_base import BaseAgent
from .taskdb import connect, get_task, transition


class StockError(Exception):
    pass


class BackendStub(BaseAgent):
    def __init__(self, db_path: str, bus, clock, first_task_number: int = 501):
        super().__init__("backend", bus, clock)
        self.con = connect(db_path)
        self._task_n = first_task_number
        self._txn_n = 0
        self.done: dict[str, set[str]] = defaultdict(set)
        self.listen(topics.TASKS_COMPLETION)
        self.on(Event.TASK_COMPLETED, self._on_task_completed)

    def _txn_id(self) -> str:
        self._txn_n += 1
        return f"TXN-{self._txn_n:05d}"

    # ------------------------------------------------------------------ orders
    def submit_order(self, order_id: str, lines: list[tuple[str, int]], priority: Priority = Priority.NORMAL) -> bool:
        now = self.clock.now()
        items = [OrderLine(sku=s, quantity=q) for s, q in lines]
        base = OrderPayload(order_id=order_id, priority=priority, items=items)
        self.send(Event.ORDER_RECEIVED, base, correlation_id=order_id)

        con = self.con
        planned: list[PlannedTask] = []
        reserved: list[InventoryEvent] = []
        con.execute("BEGIN IMMEDIATE")
        try:
            con.execute("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?)",
                        (order_id, priority.value, "VALIDATED", now.isoformat(), None, None, None, None))
            for sku, qty in lines:
                if con.execute("SELECT 1 FROM products WHERE sku=?", (sku,)).fetchone() is None:
                    raise StockError(f"UNKNOWN_SKU: {sku}")
                row = con.execute(
                    "SELECT location_id, version FROM inventory WHERE sku=? AND physical - reserved >= ? "
                    "ORDER BY physical - reserved DESC LIMIT 1", (sku, qty)).fetchone()
                if row is None:
                    raise StockError(f"INSUFFICIENT_STOCK: {sku} x{qty}")
                cur = con.execute(          # compare-and-set on the inventory row
                    "UPDATE inventory SET reserved = reserved + ?, version = version + 1, updated_at = ? "
                    "WHERE sku=? AND location_id=? AND version=?", (qty, now.isoformat(), sku, row["location_id"], row["version"]))
                if cur.rowcount != 1:
                    raise StockError(f"STOCK_CONFLICT: {sku}")
                loc = con.execute("SELECT zone_id, graph_node FROM locations WHERE location_id=?", (row["location_id"],)).fetchone()
                task_id = f"TASK-{self._task_n}"
                self._task_n += 1
                con.execute("INSERT INTO order_items VALUES (?,?,?,?)", (order_id, sku, qty, 0))
                con.execute(
                    "INSERT INTO tasks (task_id, order_id, task_type, state, priority, owner_zone, location_id, graph_node,"
                    " sku, quantity, required_caps, est_duration_s, created_at, updated_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (task_id, order_id, "PICKING", "CREATED", priority.value, loc["zone_id"], row["location_id"],
                     loc["graph_node"], sku, qty, "PICKING", 60, now.isoformat(), now.isoformat()))
                con.execute("INSERT INTO task_history VALUES (?,?,?,?,?,?)", (task_id, None, "CREATED", self.name, None, now.isoformat()))
                transition(con, task_id, TaskState.AVAILABLE, self.name, now, reason="VALIDATED")
                txn = self._txn_id()
                con.execute("INSERT INTO inventory_transactions VALUES (?,?,?,?,?,?,?,?,?)",
                            (txn, "RESERVE", sku, row["location_id"], qty, order_id, task_id, self.name, now.isoformat()))
                reserved.append(InventoryEvent(txn_id=txn, txn_type=InventoryTxnType.RESERVE, sku=sku,
                                               location_id=row["location_id"], quantity=qty, order_id=order_id, task_id=task_id))
                planned.append(PlannedTask(task_id=task_id, zone=ZoneId(loc["zone_id"]), location_id=row["location_id"],
                                           graph_node=loc["graph_node"], sku=sku, quantity=qty))
            con.execute("UPDATE orders SET status='PLANNED' WHERE order_id=?", (order_id,))
            con.execute("COMMIT")
        except StockError as exc:
            con.execute("ROLLBACK")             # nothing is reserved, no tasks exist
            con.execute("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?)",
                        (order_id, priority.value, "REJECTED", now.isoformat(), None, None, None, None))
            self._task_n -= len(planned)
            self.send(Event.ORDER_REJECTED, OrderPayload(order_id=order_id, priority=priority, items=items, reason=str(exc)),
                      correlation_id=order_id)
            return False
        except Exception:
            con.execute("ROLLBACK")
            raise

        self.send(Event.ORDER_ACCEPTED, base, correlation_id=order_id)
        for ev in reserved:
            self.send(Event.INVENTORY_RESERVED, ev, correlation_id=order_id)
        self.send(Event.ORDER_PLAN, OrderPlan(order_id=order_id, priority=priority,
                                              zones=sorted({t.zone for t in planned}, key=str), tasks=planned),
                  correlation_id=order_id)
        for t in planned:
            self.send(Event.TASK_CREATED, TaskCreated(
                task_id=t.task_id, order_id=order_id, owner_zone=t.zone, location_id=t.location_id,
                graph_node=t.graph_node, sku=t.sku, quantity=t.quantity, priority=priority,
                required_capabilities=[Capability.PICKING], estimated_duration_s=60), correlation_id=order_id)
        return True

    # ------------------------------------------------------------ fulfilment
    def _on_task_completed(self, env, p: TaskCompleted) -> None:
        task = get_task(self.con, p.task_id)
        if task is None or not task["order_id"]:
            return
        order_id = task["order_id"]
        if p.task_id in self.done[order_id]:        # idempotent: a duplicate completion changes nothing
            self.stats["duplicate_completion"] += 1
            return
        now = self.clock.now()
        for line in p.picked:
            self.con.execute("UPDATE inventory SET reserved = reserved - ?, picked = picked + ?, version = version + 1, "
                             "updated_at = ? WHERE sku=? AND location_id=?",
                             (line.quantity, line.quantity, now.isoformat(), line.sku, task["location_id"]))
            self.con.execute("UPDATE order_items SET picked_qty = picked_qty + ? WHERE order_id=? AND sku=?",
                             (line.quantity, order_id, line.sku))
            txn = self._txn_id()
            self.con.execute("INSERT INTO inventory_transactions VALUES (?,?,?,?,?,?,?,?,?)",
                             (txn, "PICK", line.sku, task["location_id"], line.quantity, order_id, p.task_id, self.name, now.isoformat()))
            self.send(Event.INVENTORY_PICKED, InventoryEvent(
                txn_id=txn, txn_type=InventoryTxnType.PICK, sku=line.sku, location_id=task["location_id"],
                quantity=line.quantity, order_id=order_id, task_id=p.task_id), correlation_id=order_id)
        self.done[order_id].add(p.task_id)

        rows = self.con.execute("SELECT task_id, owner_zone, sku, state FROM tasks WHERE order_id=? AND state != 'CANCELLED'",
                                (order_id,)).fetchall()
        total = len(rows)
        finished = [r for r in rows if r["task_id"] in self.done[order_id]]
        progress = FulfilmentProgress(
            order_id=order_id, completed_tasks=len(finished), total_tasks=total,
            zones_done=sorted({ZoneId(r["owner_zone"]) for r in finished}, key=str),
            missing_skus=[r["sku"] for r in rows if r["task_id"] not in self.done[order_id]])
        if len(finished) == total:
            self.con.execute("UPDATE orders SET status='READY_FOR_DISPATCH', completed_at=? WHERE order_id=?",
                             (now.isoformat(), order_id))
            self.send(Event.FULFILMENT_COMPLETE, progress, correlation_id=order_id)
        else:
            self.con.execute("UPDATE orders SET status='PARTIALLY_PICKED' WHERE order_id=?", (order_id,))
            self.send(Event.FULFILMENT_PROGRESS, progress, correlation_id=order_id)
