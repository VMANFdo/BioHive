# Architecture review

Review of `dev` at `72f4476`, 5 December 2026. The critical findings have since been fixed in the
toy simulator and contract; each has a regression test in
`contracts_data_models/tests/test_recovery.py`.

## Verdict at review time

The contract was sound: one vocabulary, strict validation, database constraints and compare-and-set.
Recovery was weak. Tasks only moved forward when a message arrived, and some state lived only in
memory, so a lost, late or wrong message, or a restart, could stop work or count it twice.

## Critical findings (fixed)

| No. | Finding | Fix |
| --- | --- | --- |
| C1 | Zone agents learned about tasks only from `TASK_CREATED`; a missed message left a task `AVAILABLE` forever | Agents read waiting tasks from the database and repeat `TASK_CREATED` before `TASK_RESERVED` |
| C2 | A worker that died after accepting kept its task forever | Accepted tasks have a 30 s lease (`active_lease_s`), renewed by `WORKER_STATUS` with `active_task_id`. A worker naming a task it no longer holds is told to drop it. When every capable worker has failed a task, they are retried until the limit |
| C3 | Any sender could complete any task | Only the worker holding the live assignment, reporting the task's SKU and quantity, can complete it. The backend acts on the task table, not on the message |
| C4 | Failed tasks never released stock and the order hung | The backend reconciles from the database: stock is released, the order becomes `FAILED`. `cancel_order()` added. Nothing new is allocated for a closing order |
| C5 | Completion messages expired after 30 s | Fact messages live 7 days and safety messages 10 years; workers repeat `TASK_COMPLETED` until the zone agent answers with `TASK_STATUS` |
| C6 | A reservation was written in separate steps | `taskdb.atomic()` wraps state, lease, bid and history |
| C7 | `SAFETY_STOP` was ignored and not retained | Retained per `biohive/safety/<scope>-<target>`; workers halt; zone agents hold leases and allocate nothing there |
| C8 | Found while fixing: picked stock stayed available and could be sold again | A pick now lowers `physical` |

## Limits of these fixes

- They are shown with the in-memory bus. No real MQTT broker has been tested.
- A forged message that names the right worker is still accepted (H4).
- If a task is reassigned while its worker is only unreachable, that worker's late completion is
  rejected. Goods already in its hands are not tracked; this needs an exception or tote recovery flow.
- A short or wrong pick is rejected; there is no short-pick flow. The task is then reassigned.
- A failed or cancelled order stops tasks not yet being picked. Picks under way finish and are
  recorded, and the picked goods need a return-to-stock flow that does not exist.
- If a worker has just started picking and the zone agent has not heard, a cancel can still release
  the stock.
- A stop that names no target stops everything.
- There is no `ORDER_FAILED` event, and no `ON_HOLD` task state: during a stop the task keeps its
  state and the worker reports `PAUSED`.
- A safety stop halts simulated workers when they hear it. A real system also needs a stop that does
  not depend on the broker.

## High findings (open)

| No. | Finding | Suggested fix |
| --- | --- | --- |
| H1 | `DuplicateFilter` is in memory and lost on restart (the double-pick path is now closed) | Keep every handler a guarded database update |
| H2 | Database write and message send are not atomic | Outbox table. Recovery now covers tasks, but order events can still be lost |
| H3 | Order intake crashes on a repeated order id or repeated SKU | Merge lines, treat a known id as a repeat, reject cleanly |
| H4 | No authentication or topic permissions on the bus | Broker credentials and ACLs; disable `SIM_COMMAND` outside simulation |
| H5 | Nothing watches agent heartbeats | Monitor that hands an offline zone's tasks to a neighbour |
| H6 | Score is effectively distance only and not comparable across zones | Cost in an absolute unit, scored by the task owner |

## Medium findings (open)

| No. | Finding |
| --- | --- |
| M1 | Unknown fields are rejected and `schema_version` is not checked, so there are no rolling upgrades |
| M2 | Expiry and staleness depend on synchronised clocks |
| M3 | `TASK_RESERVED` carries no task details (worked around under C1) |
| M4 | Planning takes each line from one rack and ignores zone load and deadlines |
| M5 | `messages`, `audit_logs`, `incidents` and `kpi_runs` are never written; correlation ids are mixed |
| M6 | No CI, no concurrency tests, scenarios assert nothing, tests rewrite tracked files |
| M7 | SQLite-specific code; plan PostgreSQL before load testing |

## Missing entirely

Global coordinator as its own component, cross-zone advertising and bidding, signal producers,
congestion-aware movement and conflict handling, real MQTT client, REST API, dashboard, packing and
consolidation, baseline comparison, replenishment.

## v2.0 branch

Its documents describe renewed leases, `ON_HOLD`, a retained stop, idempotent Ledger commands,
custody of a failed zone and a cost in seconds. That code does not run yet. It should be checked
against C1, C3, C4, C5 and C8 before it replaces v1.
