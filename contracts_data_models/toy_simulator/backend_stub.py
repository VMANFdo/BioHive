"""BackendStub: a stand-in for components 03 Order Manager, 02 Inventory, 09 Coordinator,
10 Task Lifecycle and 11 Fulfilment, until your teammates build the real ones.

Two jobs:
  submit_order()      validate, reserve stock atomically, create tasks, announce the plan
  cancel_order()      cancel an order and the tasks not yet being picked
  every tick          reconcile() from the database: record picks of COMPLETED tasks, release the
                      stock of FAILED and CANCELLED ones, and update the order

reconcile() trusts the task table, which only zone agents advance, not workers' messages. It can
run any number of times, and after a restart, without counting anything twice.

Study submit_order(): it is a database TRANSACTION. Either every line of the order reserves
stock and every task is created, or nothing changes (ROLLBACK).
"""
from __future__ import annotations

from biohive_contracts import Capability, Event, InventoryTxnType, Priority, TaskState, ZoneId
from biohive_contracts.models import (
    FulfilmentProgress, InventoryEvent, OrderLine, OrderPayload, OrderPlan, PlannedTask,
    TaskCancelled, TaskCreated,
)

from .agent_base import BaseAgent
from .taskdb import atomic, connect, get_task, transition

CLOSED_ORDERS = ("READY_FOR_DISPATCH", "DISPATCHED", "CANCELLED", "FAILED", "REJECTED")
# A failed or cancelled order stops every task not yet being picked. Picks under way finish and are
# recorded, because the goods may already be off the rack.
STOPPABLE = ("CREATED", "AVAILABLE", "ADVERTISED", "BIDDING", "RESERVED", "ACCEPTED")


class StockError(Exception):
    pass


class BackendStub(BaseAgent):
    def __init__(self, db_path: str, bus, clock, first_task_number: int = 501):
        super().__init__("backend", bus, clock)
        self.con = connect(db_path)
        last_task = self.con.execute("SELECT MAX(CAST(SUBSTR(task_id, 6) AS INTEGER)) FROM tasks").fetchone()[0]
        self._task_n = max(first_task_number, (last_task or 0) + 1)
        self._txn_n = self.con.execute("SELECT MAX(CAST(SUBSTR(txn_id, 5) AS INTEGER)) FROM inventory_transactions "
                                       "WHERE txn_id GLOB 'TXN-[0-9]*'").fetchone()[0] or 0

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

    def cancel_order(self, order_id: str, reason: str = "CUSTOMER_REQUEST") -> bool:
        with atomic(self.con):
            row = self.con.execute("SELECT priority, status FROM orders WHERE order_id=?", (order_id,)).fetchone()
            if row is None or row["status"] in CLOSED_ORDERS:
                return False
            self.con.execute("UPDATE orders SET status='CANCELLED' WHERE order_id=?", (order_id,))
        self.send(Event.ORDER_CANCELLED, OrderPayload(order_id=order_id, priority=row["priority"], reason=reason),
                  correlation_id=order_id)
        self.reconcile()
        return True

    # ------------------------------------------------------------ fulfilment
    def tick(self, dt: float) -> None:
        self.reconcile()

    def reconcile(self) -> None:
        """Bring stock and orders in line with the task table."""
        self._fail_orders()
        self._cancel_tasks()
        unsettled = self.con.execute(
            "SELECT task_id, state FROM tasks t WHERE order_id IS NOT NULL AND sku IS NOT NULL "
            "AND state IN ('COMPLETED','FAILED','CANCELLED') AND NOT EXISTS (SELECT 1 FROM inventory_transactions x "
            "WHERE x.task_id = t.task_id AND x.txn_type IN ('PICK','RELEASE')) ORDER BY task_id").fetchall()
        for r in unsettled:
            self._settle(r["task_id"], picked=r["state"] == TaskState.COMPLETED.value)

    def _fail_orders(self) -> None:
        marks = ",".join("?" * len(CLOSED_ORDERS))
        for r in self.con.execute(
                f"SELECT DISTINCT o.order_id FROM orders o JOIN tasks t USING(order_id) "
                f"WHERE t.state='FAILED' AND o.status NOT IN ({marks})", CLOSED_ORDERS).fetchall():
            self.con.execute("UPDATE orders SET status='FAILED' WHERE order_id=?", (r["order_id"],))

    def _cancel_tasks(self) -> None:
        rows = self.con.execute(
            "SELECT t.task_id, t.order_id, t.state, o.status FROM tasks t JOIN orders o USING(order_id) "
            "WHERE o.status IN ('CANCELLED','FAILED') AND t.state NOT IN ('COMPLETED','CANCELLED','FAILED')").fetchall()
        for r in rows:
            if r["state"] not in STOPPABLE:
                continue
            reason, now = f"ORDER_{r['status']}", self.clock.now()
            with atomic(self.con):
                done = transition(self.con, r["task_id"], TaskState.CANCELLED, self.name, now,
                                  reason=reason, expect=TaskState(r["state"]))
                if done:
                    self.con.execute("UPDATE task_assignments SET released_at=?, release_reason=? "
                                     "WHERE task_id=? AND released_at IS NULL", (now.isoformat(), reason, r["task_id"]))
            if done:
                self.send(Event.TASK_CANCELLED, TaskCancelled(task_id=r["task_id"], reason=reason),
                          correlation_id=r["order_id"])

    def _settle(self, task_id: str, picked: bool) -> None:
        """Turn a finished task's reservation into a pick, or give the stock back. Once only."""
        kind = InventoryTxnType.PICK if picked else InventoryTxnType.RELEASE
        now = self.clock.now()
        with atomic(self.con):
            task = get_task(self.con, task_id)
            order_id, sku, qty, loc = task["order_id"], task["sku"], task["quantity"], task["location_id"]
            txn = f"TXN-{kind.value}-{task_id}"          # primary key: the same task cannot settle twice
            self.con.execute("INSERT INTO inventory_transactions VALUES (?,?,?,?,?,?,?,?,?)",
                             (txn, kind.value, sku, loc, qty, order_id, task_id, self.name, now.isoformat()))
            gone = qty if picked else 0                  # picked units have left the rack
            self.con.execute("UPDATE inventory SET reserved = reserved - ?, physical = physical - ?, picked = picked + ?, "
                             "version = version + 1, updated_at = ? WHERE sku=? AND location_id=?",
                             (qty, gone, gone, now.isoformat(), sku, loc))
            progress = None
            if picked:
                self.con.execute("UPDATE order_items SET picked_qty = picked_qty + ? WHERE order_id=? AND sku=?",
                                 (qty, order_id, sku))
                progress = self._update_order(order_id, now)
        self.send(Event.INVENTORY_PICKED if picked else Event.INVENTORY_RELEASED, InventoryEvent(
            txn_id=txn, txn_type=kind, sku=sku, location_id=loc, quantity=qty, order_id=order_id, task_id=task_id),
            correlation_id=order_id)
        if progress is not None:
            done = progress.completed_tasks == progress.total_tasks
            self.send(Event.FULFILMENT_COMPLETE if done else Event.FULFILMENT_PROGRESS, progress,
                      correlation_id=order_id)

    def _update_order(self, order_id: str, now):
        status = self.con.execute("SELECT status FROM orders WHERE order_id=?", (order_id,)).fetchone()["status"]
        if status in CLOSED_ORDERS:
            return None                                   # the pick is recorded; the order stays closed
        rows = self.con.execute(
            "SELECT t.owner_zone, t.sku, EXISTS (SELECT 1 FROM inventory_transactions x WHERE x.task_id = t.task_id "
            "AND x.txn_type='PICK') AS done FROM tasks t WHERE order_id=? AND state != 'CANCELLED'", (order_id,)).fetchall()
        finished = [r for r in rows if r["done"]]
        if len(finished) == len(rows):
            self.con.execute("UPDATE orders SET status='READY_FOR_DISPATCH', completed_at=? WHERE order_id=?",
                             (now.isoformat(), order_id))
        else:
            self.con.execute("UPDATE orders SET status='PARTIALLY_PICKED' WHERE order_id=?", (order_id,))
        return FulfilmentProgress(
            order_id=order_id, completed_tasks=len(finished), total_tasks=len(rows),
            zones_done=sorted({ZoneId(r["owner_zone"]) for r in finished}, key=str),
            missing_skus=[r["sku"] for r in rows if not r["done"]])
