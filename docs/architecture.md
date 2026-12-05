# Architecture

Describes the contract on `dev` (v1). For the proposed changes see [v2-direction.md](v2-direction.md).

## Overview

```mermaid
flowchart LR
    O[Order intake] --> B((Message broker))
    Z[Zone agents A-D] <--> B
    W[Workers and robots] <--> B
    C[Global coordinator] <--> B
    U[Dashboard] <--> B
    O --> D[(Database: authority)]
    Z --> D
```

Components never call each other. They publish validated messages and read or write the database.
Messages and zone caches are copies; the database decides stock and task ownership.

## Warehouse model

Four zones (A to D) in a 2x2 grid. Each has a hub and 4 aisles of 3 racks. One packing station sits
in the centre. The demo has 12 human workers and 2 robots. Routing uses a graph of hubs, aisles and
the packing station.

## Components

Numbers follow the comments in `schema.sql` and `how_it_works.md`.

| No. | Component | Responsibility | In the repo today |
| --- | --- | --- | --- |
| 01 | Layout | Zones, locations, routing graph | Schema and seed data |
| 02 | Inventory | Stock reservation and picking | Part of `backend_stub.py` |
| 03 | Order manager | Validate and store orders | Part of `backend_stub.py` |
| 04 | Workers | Worker profiles and status | Schema; `sim_worker.py` simulates them |
| 05 | Zone agent | Own a zone's tasks and workers | `zone_agent_stub.py` |
| 06 | Signals | Congestion, workload and stock signals | Message models only |
| 07 | Allocation | Score, advertise, bid, reserve | Local scoring and reserving only |
| 08 | Movement | Routes and conflicts | Shortest path only (`world.py`) |
| 09 | Global coordinator | Plan orders across zones | Planning is inside `backend_stub.py` |
| 10 | Task lifecycle | Legal task changes and history | `state_machine.py`, `taskdb.py` |
| 11 | Fulfilment | Track order completion | Part of `backend_stub.py` |
| 15 | Dashboard | Live view and simulation controls | Not built |

## Messaging

Every message is an envelope: `message_id`, `correlation_id`, `event`, `sender`, `timestamp`,
`expires_at`, `schema_version`, `payload`. The payload is validated against the model for its event.
Topics start with `biohive/`; worker and signal topics end in a key so each can be retained.

| Class | Example | QoS |
| --- | --- | --- |
| Telemetry | `WORKER_LOCATION` | 0 |
| Normal | `TASK_BID` | 1 |
| Critical | `TASK_RESERVED`, `SAFETY_STOP` | 2 |

Per-event rules, including retain and expiry, are in `topics.py` and `schemas/events.json`.
Today the broker is the in-memory `InMemoryBus`.

## Task life cycle

```mermaid
stateDiagram-v2
    [*] --> CREATED
    CREATED --> AVAILABLE
    AVAILABLE --> RESERVED
    AVAILABLE --> ADVERTISED
    ADVERTISED --> BIDDING
    ADVERTISED --> AVAILABLE
    BIDDING --> RESERVED
    BIDDING --> AVAILABLE
    RESERVED --> ACCEPTED
    RESERVED --> AVAILABLE
    ACCEPTED --> IN_PROGRESS
    ACCEPTED --> AVAILABLE
    IN_PROGRESS --> COMPLETED
    IN_PROGRESS --> AVAILABLE
```

Every non-final state can also move to `CANCELLED` or `FAILED`. Open the
[review](architecture-review.md) for known gaps.

## Order flow in the simulator

```mermaid
sequenceDiagram
    participant B as Backend stub
    participant Z as Zone agent
    participant W as Worker
    B->>B: reserve stock, create tasks (one transaction)
    B->>Z: TASK_CREATED
    B->>W: TASK_CREATED
    Z->>Z: score workers, reserve (CAS + lease)
    Z->>W: TASK_RESERVED
    W->>Z: TASK_ACCEPTED
    W->>Z: TASK_STATUS (IN_PROGRESS)
    W->>Z: TASK_COMPLETED
    Z->>W: TASK_STATUS (completion recorded)
    B->>B: read completed task, move stock, update order
```

The full planned flow, including bidding and congestion, is traced in
`contracts_data_models/biohive_contracts/how_it_works.md`.

## Allocation score

`S = wd*D + ww*W + wc*C + wp*P`, lower is better. Terms are distance, workload, congestion and
suitability, normalised to 0..1. Default weights are 0.35, 0.25, 0.25 and 0.15. The zone agent stub
sets C and P to 0.

## Consistency and failure handling

| Concern | Mechanism |
| --- | --- |
| Over-reserved stock | `CHECK (reserved <= physical)` |
| Two owners for a task | Unique index on live rows in `task_assignments` |
| Concurrent task updates | Compare-and-set on `tasks.version` |
| Worker never accepts | 10 s reservation lease expires; task returns to `AVAILABLE` |
| Worker goes offline or silent | Lease runs out (30 s once accepted); task is reassigned, excluding that worker |
| Zone agent restarts | It reads waiting tasks and live leases from the database |
| Completion message lost | Worker repeats it until the zone agent answers |
| Task fails or order is cancelled | Backend releases the stock and closes the order |
| Safety stop | Retained stop; workers halt, leases pause, nothing is allocated there |
| Repeated reassignment | After 3, the task becomes `FAILED` |
| Duplicate or stale message | `DuplicateFilter` and `expires_at` |

The design intends zone agents to keep working without the coordinator. This is not yet demonstrated
by a scenario or test.
