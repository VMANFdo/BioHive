"""Database helpers every component uses to change a task.

transition() is the heart of the consistency rules:
  1. the move must be legal in the state machine
  2. it is a compare-and-set on the version column: if another agent changed the task
     after you read it, 0 rows update and you get False (re-read and decide again)
  3. every change is written to task_history
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Optional

from biohive_contracts import TaskState, assert_transition
from biohive_contracts.state_machine import REASSIGNMENTS


def connect(path: str) -> sqlite3.Connection:
    con = sqlite3.connect(path, isolation_level=None)   # autocommit; use BEGIN/COMMIT explicitly
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


@contextmanager
def atomic(con: sqlite3.Connection):
    """All writes inside the block happen, or none do. May be nested."""
    nested = con.in_transaction
    con.execute("SAVEPOINT atomic" if nested else "BEGIN IMMEDIATE")
    try:
        yield con
    except BaseException:
        if nested:
            con.execute("ROLLBACK TO atomic")
            con.execute("RELEASE atomic")
        else:
            con.execute("ROLLBACK")
        raise
    try:
        con.execute("RELEASE atomic" if nested else "COMMIT")
    except BaseException:                   # e.g. database busy: do not leave the transaction open
        if not nested and con.in_transaction:
            con.execute("ROLLBACK")
        raise


def get_task(con: sqlite3.Connection, task_id: str) -> Optional[sqlite3.Row]:
    return con.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()


def transition(con: sqlite3.Connection, task_id: str, new_state: TaskState, actor: str, now: datetime,
               reason: Optional[str] = None, expect: Optional[TaskState] = None) -> bool:
    with atomic(con):
        row = con.execute("SELECT state, version FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
        if row is None:
            raise KeyError(task_id)
        old = TaskState(row["state"])
        if expect is not None and old != expect:
            return False
        assert_transition(old, new_state)                    # raises IllegalTransition
        bump = 1 if (old, new_state) in REASSIGNMENTS else 0
        cur = con.execute(
            "UPDATE tasks SET state = ?, version = version + 1, reassign_count = reassign_count + ?, updated_at = ? "
            "WHERE task_id = ? AND version = ?",
            (new_state.value, bump, now.isoformat(), task_id, row["version"]))
        if cur.rowcount != 1:                                # someone else won the race
            return False
        con.execute("INSERT INTO task_history VALUES (?,?,?,?,?,?)",
                    (task_id, old.value, new_state.value, actor, reason, now.isoformat()))
        return True
