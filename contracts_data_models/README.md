# contracts_data_models

The shared data contract, the demo database and a simulator that exercises both.
Run all commands from this folder.

## Layout

| Path | Contents |
| --- | --- |
| `biohive_contracts/` | The contract package: enums, payload models, envelope, topics, task state machine |
| `schema.sql` | SQLite database schema |
| `seed.py` | Builds the demo database: 4 zones, 16 aisles, 48 racks, 14 workers (12 human, 2 robot), 8 products |
| `export.py` | Regenerates `fixtures/` and `schemas/` from the models |
| `fixtures/` | One example message for each of the 40 events |
| `schemas/` | JSON Schema for each payload model, the envelope, and the `events.json` catalogue |
| `toy_simulator/` | In-memory broker, simulated workers and stub agents |
| `run_demo.py` | Runs a simulator scenario and prints the message timeline |
| `tests/` | 21 contract, state machine and database tests |

## Commands

```bash
pip install -r requirements.txt
python seed.py biohive.db --with-sample-order   # ORD-1024 with TASK-501..503; overwrites the file
python export.py                                # rewrite fixtures/ and schemas/
python -m pytest -q                             # note: one test runs export.py, so it rewrites those folders too
python run_demo.py --scenario happy             # also: worker-failure, lease-expiry, stock-conflict
python run_demo.py --verbose                    # include telemetry
```

Tests currently show 19 passed, 2 failed (outdated topic expectations).
