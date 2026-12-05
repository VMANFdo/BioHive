# BIO-HIVE Data Contract

One shared definition of **what is stored** and **what is sent**. Every team member imports this
package; nobody retypes a state name, topic or field name.

```
contracts_data_models/
  biohive_contracts/    the package
    enums.py            shared vocabulary (task states, worker statuses, signals, events, zones)
    models.py           payload model for every event (Pydantic): the shape of each message
    envelope.py         message wrapper: ids, timestamps, expiry, validation, dedup helper
    topics.py           MQTT topic tree + QoS + retain + TTL per event
    state_machine.py    legal task transitions (CREATED -> COMPLETED is illegal)
  schema.sql            database schema (SQLite; PostgreSQL later)
  seed.py               creates the demo database: 4 zones, 16 aisles, 48 racks, 14 workers, products, config
  export.py             regenerates fixtures/ and schemas/ from the models
  fixtures/             one valid example message per event (40 files) - use as mocks
  schemas/              JSON Schema per model - use to generate TypeScript for the React dashboard
  tests/                53 tests: messages, routing, state machine, database rules, recovery
```

## Quick start

Run from `contracts_data_models/`:

```bash
pip install -r requirements.txt
python seed.py biohive.db --with-sample-order   # creates the DB with ORD-1024 and TASK-501..503
python export.py                                 # regenerate fixtures and schemas
python -m pytest -q                              # all 53 tests should pass
```

## Send and receive a message (Python, any component)

```python
from biohive_contracts import *   # enums, models, make_envelope, route, DuplicateFilter

bid = TaskBid(bid_id="BID-1", task_id="TASK-501", bidder_zone=ZoneId.A, worker_id="W1", score=0.31,
              terms=ScoreTerms(distance=.4, workload=.2, congestion=.1, suitability=.05), eta_s=42)

env = make_envelope(Event.TASK_BID, sender="zone-agent-A", payload=bid, correlation_id="TASK-501")
topic, qos, retain = route(env)                      # zone-scoped events need route(env, zone="C")
client.publish(topic, env.model_dump_json(), qos=qos, retain=retain)

# subscriber side
dedup = DuplicateFilter()
def on_message(client, userdata, msg):
    env = Envelope.model_validate_json(msg.payload)  # validates envelope AND payload
    if env.is_expired() or dedup.seen(env):
        return
    bid = env.parsed()                               # typed TaskBid
```

## Rules everyone follows

1. **One event = one payload model.** Add an event to `enums.Event`, a model to `models.py`,
   a row in `PAYLOAD_MODELS`, topic rules in `topics.py`, then run `python export.py`.
2. **Unknown fields are rejected.** A typo in a field name fails at once, not in the demo.
3. **Every message has an envelope** with unique `message_id`, `correlation_id`
   (order or task id), `timestamp`, `expires_at`. Drop expired messages. Handlers must be idempotent.
4. **The database is the authority** for stock and task ownership. MQTT messages and zone caches are copies.
5. **Task ownership uses compare-and-set**: `UPDATE tasks SET state=?, version=version+1 WHERE task_id=? AND version=?`.
   If 0 rows change, someone else won: re-read and decide again.
6. **One live reservation per task** is enforced by the unique index `ux_one_active_reservation`.
7. **State changes go through `state_machine.assert_transition`** and are recorded in `task_history`.
8. **Safety rules are hard constraints**, never score weights.
9. **Do not change a contract alone.** Tell the team, bump `SCHEMA_VERSION` for a breaking message change.

## ID conventions (decided here)

| Thing | Format | Example |
| --- | --- | --- |
| Zone | A, B, C, D | C |
| Aisle (also the routing node) | `<zone>-<nn>` | C-04 |
| Rack | `<aisle>-R<nn>` | C-02-R03 |
| Zone hub / packing | `<zone>-HUB`, `PACK-01` | C-HUB |
| Task / Order | `TASK-<n>`, `ORD-<n>` | TASK-501, ORD-1024 |
| Worker / robot | `W<n>`, `R<n>` | W7, R1 |
| Message / bid / reservation | `MSG-..`, `BID-..`, `RSV-..` | |

The plan used both `C-04` (an aisle) and `C02-R03` (a rack). This contract uses one scheme:
aisle `C-02`, rack `C-02-R03`. The seed data maps your example SKUs to these ids
(SKU-101 at A-01-R01, SKU-205 at C-02-R03, SKU-310 at D-01-R02).

## Who owns which part

| Part | Owner | Reviewers |
| --- | --- | --- |
| `enums.py`, `state_machine.py`, allocation payloads | Member 1 | all |
| `topics.py`, `envelope.py` | Member 4 | Member 1 |
| `schema.sql`, `seed.py` | Member 3 | all |
| Movement, simulation and safety payloads, layout in `seed.py` | Member 2 | Member 1 |

## Dashboard types (React)

```bash
npx json-schema-to-typescript schemas/*.json -o dashboard/src/types/
```

`schemas/events.json` maps each event to its payload model, topic, QoS, retain flag and TTL.

## Default parameters (stored in the `config` table; tune by experiment)

| Key | Default |
| --- | --- |
| w_distance / w_workload / w_congestion / w_suitability | 0.35 / 0.25 / 0.25 / 0.15 |
| alpha / beta / gamma (route cost) | 1.0 / 2.0 / 5.0 |
| congestion_activate / congestion_recover | 0.85 / 0.60 |
| workload_spike / pending_task_spike | 0.80 / 10 |
| heartbeat_interval_s / missed limit | 5 / 3 |
| reservation_lease_s / active_lease_s / bid_window_s | 10 / 30 / 2.0 |
| max_reassignments / max_hops | 3 / 2 |

These are starting values, not validated figures.
