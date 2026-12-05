# How the contract works in the system

The contract is the agreement every component follows when it stores or sends data. Components never call each other's code. They send messages and read or write the database, and the contract defines the shape of both.

```
Component A ──(validated message)──> MQTT broker ──> Component B
     │                                                    │
     └────────── database (authority for stock/tasks) ────┘
```

## What each file is for

| File | Question it answers | Used by |
| --- | --- | --- |
| `enums.py` | What are the exact names of states, statuses, signals and events? | Everyone |
| `models.py` | What fields does each message carry? | Anyone who sends or receives |
| `envelope.py` | How is every message wrapped, checked and expired? | Messaging code in every agent |
| `topics.py` | Which topic, QoS and retain setting does each event use? | Publishers and subscribers |
| `state_machine.py` | Which task state changes are legal? | Task Lifecycle (10), Zone Agents (05), Allocation (07) |
| `schema.sql` | What is stored, and which rules does the database enforce itself? | Inventory, Orders, Workers, Coordinator, Analytics |
| `seed.py` | What does a ready-to-run demo world look like? | Everyone, plus the simulator |
| `fixtures/` | What does a valid message look like? | Mocks, tests, the dashboard |
| `schemas/` | The same message shapes as JSON Schema | The React dashboard (TypeScript types) |

## 1. Enums: one spelling for everything

`TaskState.RESERVED`, `WorkerStatus.AVAILABLE` and `SignalType.CONGESTION` are used everywhere instead of typed strings. If Member 1 writes `"Reserved"` and Member 3 writes `"RESERVED"`, a filter silently fails. With enums there is only one spelling, and an editor catches typos.

`Event` is the list of all 40 message types. It is the master list: each event has exactly one payload model and one topic rule.

## 2. Models: the shape of each message

Each event has a payload model. For example, a bid from Zone A looks like this:

```python
bid = TaskBid(
    bid_id="BID-0031", task_id="TASK-501", bidder_zone=ZoneId.A, worker_id="W1",
    score=0.31, eta_s=42,
    terms=ScoreTerms(distance=0.40, workload=0.20, congestion=0.10, suitability=0.05),
)
```

- A wrong type, a missing field or a misspelled field raises an error at once. The check happens when you build the object, not three days later in the demo.
- `ScoreTerms` carries the four cost terms of the suitability score, so the dashboard can show why this worker won.

## 3. Envelope: the wrapper on every message

Every message on the broker has the same outer shape:

```json
{ "message_id": "MSG-...", "correlation_id": "TASK-501", "event": "TASK_BID",
  "sender": "zone-agent-A", "timestamp": "...", "expires_at": "...",
  "schema_version": 1, "payload": { ... } }
```

| Field | Why it exists |
| --- | --- |
| `message_id` | Lets `DuplicateFilter` drop a message delivered twice |
| `correlation_id` | Order or task ID, so you can trace one order through every message |
| `expires_at` | Stale bids and signals are ignored (the "expiry" rule from the spec) |
| `sender` | Shows who said what in the dashboard's message log |
| `schema_version` | Lets you detect old and new message formats |
| `payload` | Checked against the model for that event, so a bid can't carry a heartbeat's fields |

**Sending:**
```python
env = make_envelope(Event.TASK_BID, "zone-agent-A", bid, correlation_id="TASK-501")
topic, qos, retain = route(env)          # zone-scoped events: route(env, zone="C")
client.publish(topic, env.model_dump_json(), qos=qos, retain=retain)
```

**Receiving:**
```python
env = Envelope.model_validate_json(msg.payload)
if env.is_expired() or dedup.seen(env):
    return
bid = env.parsed()                        # a typed TaskBid
```

Every component uses these two snippets. Member 4 will wrap them in a shared client library so nobody writes them twice.

## 4. Topics: where messages go

`topic_for(Event.CONGESTION, "C", "C-04")` returns `biohive/zones/C/signals/C-04`. Worker and signal topics end in a key, so the broker can retain one message per worker or signal. The same file sets the delivery rules by message class:

| Class | Example | QoS | Retained | Expires |
| --- | --- | --- | --- | --- |
| Telemetry | `WORKER_LOCATION`, `MOVEMENT_INTENT` | 0 | No | 5 s |
| Normal | `TASK_BID`, `TASK_ADVERTISEMENT` | 1 | No | 10 to 30 s |
| Critical | `TASK_RESERVED`, `TASK_ACCEPTED` | 2 | No | 30 s |
| Facts | `TASK_COMPLETED`, `TASK_FAILED` | 2 | No | 7 days |
| Safety | `SAFETY_STOP`, `SAFETY_CLEAR` (topic `biohive/safety/<scope>-<target>`) | 2 | Yes | 10 years |
| State | `ZONE_STATUS`, `WORKER_STATUS`, `CONGESTION` | 1 | Yes | 60 s |

Retained messages mean a Zone Agent that restarts immediately sees the latest zone status and active congestion signals without waiting.

## 5. State machine: who may change a task and how

Tasks move only along the arrows in `state_machine.py`:

```
CREATED → AVAILABLE → RESERVED → ACCEPTED → IN_PROGRESS → COMPLETED
              │          ▲  │                      │
              └ADVERTISED→BIDDING                   └→ AVAILABLE (reassign) / FAILED
Any non-final state → CANCELLED
```

Before changing a task, call `assert_transition(old, new)`. Then write the change to the database with a version check (see below). This enforces "CREATED cannot jump to COMPLETED". Reassignments are capped at 3, after which the task becomes FAILED.

## 6. Database schema: stored data and built-in safety

Three rules live in the database itself, so a bug in one agent cannot break them:

| Rule | How it is enforced |
| --- | --- |
| Stock cannot be over-reserved | `CHECK (reserved <= physical)` on `inventory` |
| Two workers cannot own one task | Unique index on `task_assignments(task_id)` where `released_at IS NULL` |
| Two agents cannot change a task at once | `version` column, compare-and-set |

The compare-and-set pattern is the most important one for the team:

```sql
UPDATE tasks SET state='RESERVED', version=version+1
WHERE task_id='TASK-501' AND version=1;
-- 1 row changed: you won.  0 rows changed: someone else got there first, re-read and decide again.
```

This is how decentralized agents avoid conflicts without a central boss. Messages are copies; the database decides.

## 7. Seed, fixtures and schemas

- **`seed.py`** builds the demo warehouse: 4 zones, 16 aisles (capacity 10), 48 racks, 14 workers, 8 products, the routing graph and the default weights. With `--with-sample-order` it also adds ORD-1024 and TASK-501 to TASK-503.
- **`fixtures/`** holds one valid example message per event. Use them to test your component before others exist: feed `TASK_ADVERTISEMENT.json` to your bidding code, or have the dashboard render `ZONE_STATUS.json`.
- **`schemas/`** is the same models as JSON Schema. Generate TypeScript types from it for the React dashboard so the frontend can't drift from the backend.

## How ORD-1024 uses the contract, step by step

| Step | Component | What happens | Contract pieces |
| --- | --- | --- | --- |
| 1 | Order Manager (03) | Order arrives; validates SKUs; saves to `orders` and `order_items`; publishes `ORDER_RECEIVED` | `OrderPayload`, `orders` tables |
| 2 | Inventory (02) | Reserves stock with a version check; writes an `inventory_transactions` row; publishes `INVENTORY_RESERVED` | `InventoryEvent`, `CHECK (reserved <= physical)` |
| 3 | Global Coordinator (09) | Builds the plan with 3 tasks (zones A, C, D); publishes `ORDER_PLAN` and `TASK_CREATED` | `OrderPlan`, `PlannedTask`, `TaskCreated` |
| 4 | Task Lifecycle (10) | Inserts tasks as CREATED then AVAILABLE; logs to `task_history` | `TaskState`, state machine |
| 5 | Zone Agent C (05) | Reads its workers from `worker_status` and its signals; scores workers | `config` weights, `WorkerStatusMsg` |
| 6 | Zone Agent C (05) | If overloaded, publishes `TASK_ADVERTISEMENT` (task becomes ADVERTISED) | `TaskAdvertisement` |
| 7 | Zone Agent A (07) | Replies with `TASK_BID` including the four cost terms | `TaskBid`, `ScoreTerms` |
| 8 | Zone Agent C (07) | Picks the lowest score; compare-and-set to RESERVED; inserts a `task_assignments` lease; publishes `TASK_RESERVED` | version check, unique reservation index, QoS 2 |
| 9 | Worker via simulator | Accepts within 10 s; `TASK_ACCEPTED`; state ACCEPTED then IN_PROGRESS | `TaskAccepted`, `TaskStatus` |
| 10 | Movement (08) | Plans the route; publishes `ROUTE_UPDATE`; raises costs on a congested aisle | `RouteUpdate`, `CONGESTION` signal |
| 11 | Zone Agent C (06) | Aisle C-04 reaches 90%; publishes `CONGESTION`; clears below 60% | `Signal` with thresholds |
| 12 | Zone Agent | Pick done; `TASK_COMPLETED`; Inventory records the pick | `TaskCompleted`, `INVENTORY_PICKED` |
| 13 | Fulfilment (11) | When 3 of 3 tasks are complete, publishes `FULFILMENT_COMPLETE`; order moves to packing | `FulfilmentProgress`, `OrderStatus` |
| 14 | Dashboard (15) | Listens to everything over WebSocket; shows bids, scores and progress | JSON schemas, fixtures |

If the Global Coordinator goes down, steps 5 to 12 keep running, because they use only Zone Agents, the broker and the database. That is the decentralization claim, and the contract is what makes it possible.

## What each team member does with it

| Member | Uses it for |
| --- | --- |
| 1 (agents) | Allocation and signal models, state machine, `config` weights; writes the decision loop |
| 2 (simulator, movement) | `WorkerLocation`, `RouteUpdate`, `SIM_COMMAND`, layout tables; the simulator publishes worker messages using these |
| 3 (backend) | `schema.sql`, order and inventory models; the REST API returns these same models |
| 4 (messaging, dashboard) | `topics.py`, `envelope.py` into a shared client; JSON schemas into TypeScript |

## How to change it later

To add something new, for example a `ROBOT_BATTERY_LOW` signal:
1. Add the name to `Event` in `enums.py`.
2. Add a model in `models.py` and a row in `PAYLOAD_MODELS`.
3. Add a topic rule in `topics.py`.
4. Add an example in `export.py` and run `python export.py`.
5. Run the tests, then tell the team.

The tests fail if any event is missing a model, topic or example, so you can't forget a step.
