# BioHive

An intelligent, agentic logistics orchestration system. The demo world is a warehouse split into
four zones, each run by its own agent. Agents coordinate through MQTT-style messages, and a shared
database is the authority for stock and task ownership.

> The code currently lives on the `dev` branch. If you don't see `contracts_data_models/`, run
> `git switch dev`.

## Status

| Part | State |
| --- | --- |
| Data contract (messages, topics, task states, database schema) | Implemented |
| Toy simulator (in-memory broker, simulated workers, stub agents) | Implemented |
| Real components (zone agents, backend services, movement engine) | Not built yet; stubs stand in |
| MQTT broker integration, REST API, React dashboard | Not built yet |
| Tests | All 53 pass on `dev` |

## Architecture

```
Component A ──(validated message)──> broker ──> Component B
     │                                              │
     └──── database (authority for stock/tasks) ────┘
```

- **Decentralized allocation.** Zone agents own the tasks in their zone. A task is claimed with a
  compare-and-set on its `version` column, so two agents cannot both change it.
- **One contract.** Every component imports `biohive_contracts` for names, message shapes and topics.
- **Safety in the database.** Constraints prevent over-reserving stock and double-assigning a task.

## Quick start

```bash
git switch dev
cd contracts_data_models
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python run_demo.py                 # one order picked across three zones
```

No MQTT broker or database server is needed: the demo uses an in-memory bus and a temporary SQLite file.

## Documentation

| Document | Contents |
| --- | --- |
| [docs/](docs/README.md) | Architecture, scope, decisions, tasks and the v2.0 direction |
| `AGENTS.md` | Instructions and skills for AI coding agents |
| `contracts_data_models/README.md` | Folder layout and commands |
| `contracts_data_models/biohive_contracts/README.md` | Contract rules, ID conventions, ownership, default parameters |
| `contracts_data_models/biohive_contracts/how_it_works.md` | Each contract file explained, with one order traced end to end |
| `contracts_data_models/toy_simulator/README.md` | Simulator design, scenarios and limits |

## Branches

| Branch | Purpose |
| --- | --- |
| `main` | Default branch |
| `dev` | Integration branch; feature branches are merged here by pull request |
| `data_models` | Data contract work, merged into `dev` (PR #1) |
| `toy_agent_simulation` | Simulator work, merged into `dev` (PR #2) |
| `updated_data_models_and_contracts` | Contract rework in progress, not merged. Its tests, export and demo do not run yet |
