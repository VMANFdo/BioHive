# How the contract works in the system (v2.0)

Components never call each other's code. They send messages on the bus, and they change shared state only through the **Ledger**. The contract defines the shape of both.

```
Resource Agent ──CONFIRM / PROGRESS──▶ owner Zone Agent ──Ledger command (CAS)──▶ database
      ▲                                     │  ▲                                    (authority)
      └──────────── AWARD ──────────────────┘  └── ADVERTISE / BID / BID_LOST ──▶ neighbour zones
```

## ORD-1024 step by step

| Step | Who | What happens | Contract pieces |
| --- | --- | --- | --- |
| 1 | Order Management (03) | Validates the order and soft-reserves stock at SKU level (`v_atp`) | `OrderPayload`, `sku_reservations` |
| 2 | Global Coordinator (09) | Binds each line to a rack in the zone with the lowest forecast load, then creates 3 tasks (A, C, D) | `ORDER_PLAN`, `TASK_CREATED`, `INVENTORY_BOUND` |
| 3 | Zone Agent A (05/07) | Removes ineligible workers (status, capability, battery, holds), costs the rest in seconds, and reserves the cheapest through the Ledger | `cost_seconds`, `reserve_task` (CAS on task **and** worker) |
| 4 | Zone Agent A | Sends `AWARD` with the full task to `resources/R1/commands` | `Award` |
| 5 | Resource R1 (26) | Sends `CONFIRM` to `zones/A/bids`; the owner moves the task RESERVED → ACCEPTED and the 30 s lease starts | `Confirm`, `accept` |
| 6 | Resource R1 | Arrives and sends `TASK_PROGRESS(STARTED)`; the owner moves the task ACCEPTED → IN_PROGRESS | rule 11 |
| 7 | Resource R1 | Renews the lease every 10 s, picks, then calls `confirm_line`: stock moves rack → `TOTE-R1` | `renew_lease`, `confirm_line` (idempotent) |
| 8 | Zone Agent A | Sees remaining = 0, completes the task (tote → `STAGING-01`) and sends `TASK_COMPLETED` | `complete` |
| 9 | Fulfilment (11) | When every pick for the order is complete: `FULFILMENT_COMPLETE`, order `READY_FOR_DISPATCH` | `order_ready` |
| 10 | Every agent | Writes a `DECISION_RECORD` for each choice, with options, removed candidates and the reason | `DecisionRecord` |

### When zone C is overloaded (contract net)

1. C predicts that a task will finish late, so it advertises it (`ADVERTISED`). The advertisement goes to `zones/A/advertisements` and `zones/D/advertisements`.
2. A places a hold on W2 (`place_hold`) and sends `TASK_BID` with the raw cost components to `zones/C/bids`. The task moves to `BIDDING`.
3. When the bid window closes, C scores every bid **with its own formula** and reserves the winner. It sends `AWARD` and `BID_LOST` to the others.
4. W2 sends CONFIRM, and the Ledger records a **loan** (A → C). The loan ends when the task completes.

## What the database enforces by itself

| Rule | How |
| --- | --- |
| No over-reservation, no negative stock | `CHECK (on_hand >= 0 AND reserved >= 0 AND reserved <= on_hand)` |
| One live reservation per task | partial unique index on `task_assignments(task_id)` |
| One live task per worker | partial unique index on `task_assignments(worker_id)` |
| One open bid per worker | partial unique index on `bid_holds(worker_id)` |
| One active loan per worker | partial unique index on `worker_loans(worker_id)` |
| A command applied once | primary key on `ledger_commands(idempotency_key)` |

## When things fail

| Failure | What keeps it consistent |
| --- | --- |
| Worker disappears | Its lease is not renewed, so it expires. The task returns with only the remaining quantity; units already in the tote get a TOTE_RECOVERY task. |
| Award lost or never answered | The RESERVED lease expires after 10 s; the silent worker is excluded for that task. |
| Coordinator down | Zones switch to AUTONOMOUS and keep doing owned work and bidding. New orders wait as RESERVED. |
| Zone agent down | After 30 s, a neighbour takes CUSTODY of its waiting tasks and hands them back on recovery. |
| Ledger down | Zones switch to DEGRADED. Resources queue picks as **facts** and replay them once (idempotency key). Leases get a grace period on recovery. |
| Messages lost | Leases plus the owner's reconciliation loop finish every task. |
