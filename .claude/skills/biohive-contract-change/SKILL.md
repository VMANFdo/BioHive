---
name: biohive-contract-change
description: Change the BioHive data contract safely. Use when adding or changing an event, payload field, MQTT topic, task state, enum value or database table.
---

# Changing the contract

All paths are under `contracts_data_models/`. Every team member depends on these files, so tell the
user what will break before editing. Bump `SCHEMA_VERSION` in `biohive_contracts/envelope.py` for a
breaking message change.

## New event

1. `biohive_contracts/enums.py`: add it to `Event`.
2. `biohive_contracts/models.py`: add or reuse a payload model; add a row to `PAYLOAD_MODELS`.
3. `biohive_contracts/topics.py`: add it to `_FIXED_EVENTS`, `_ZONE_EVENTS`, `WORKER_EVENTS` or
   `SIGNAL_EVENTS`. Set `QOS`, `RETAINED` and `TTL_SECONDS` if the defaults (1, no, 30 s) are wrong.
4. `export.py`: add an example to `EXAMPLES`.

## New or changed task state

1. `TaskState` in `enums.py`.
2. `TRANSITIONS` (and `REASSIGNMENTS` if relevant) in `state_machine.py`.
3. The `CHECK` list on `tasks.state` in `schema.sql`, and any view that filters on state.

## Other enum or table changes

Several `CHECK` constraints in `schema.sql` repeat enum values. Update both together.

## Verify

```bash
python export.py
python -m pytest -q
python run_demo.py
git diff --stat        # fixtures/ and schemas/ changes belong in the same commit
```

Update `biohive_contracts/README.md` and `how_it_works.md` if counts, topics or rules changed.
Record a design decision in `docs/decisions.md`.
