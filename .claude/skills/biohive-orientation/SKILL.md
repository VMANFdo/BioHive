---
name: biohive-orientation
description: Orient in the BioHive repository before working on it. Use at the start of a task, or when asked how the project is structured, how to run it, or what is built.
---

# BioHive orientation

1. Read `AGENTS.md`, then `docs/architecture.md`.
2. Check the branch: `git status -sb`. Code lives on `dev` and branches from it.
3. Confirm a clean baseline from `contracts_data_models/`:
   `python -m pytest -q` and `python run_demo.py`. The demo should end with
   `Contract errors on the bus: none`.
4. Running tests regenerates `fixtures/` and `schemas/`. If `git status` shows changes there and you
   did not change the contract, report it.
5. Pick work from `docs/tasks.md`. Check `docs/scope.md` before adding anything new.

## Where things are (under `contracts_data_models/`)

| Looking for | File |
| --- | --- |
| Names of states, events, zones | `biohive_contracts/enums.py` |
| Message fields | `biohive_contracts/models.py` |
| Topics, QoS, retain, TTL | `biohive_contracts/topics.py` |
| Legal task moves | `biohive_contracts/state_machine.py` |
| Tables and database rules | `schema.sql` |
| Demo data and default weights | `seed.py` |
| Allocation logic so far | `toy_simulator/zone_agent_stub.py` |
