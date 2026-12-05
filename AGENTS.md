# Instructions for AI agents

BioHive is an agentic logistics orchestration system for a four-zone demo warehouse. This repo
currently holds the shared data contract, a SQLite schema and a toy simulator.

## Read first

| Need | File |
| --- | --- |
| How the system fits together | `docs/architecture.md` |
| What is and is not part of the project | `docs/scope.md` |
| Why it is built this way | `docs/decisions.md` |
| What to work on | `docs/tasks.md` |
| The unmerged v2.0 contract | `docs/v2-direction.md` |

## Commands

Run from `contracts_data_models/`:

```bash
pip install -r requirements.txt       # use a virtual environment
python -m pytest -q                   # must pass; also rewrites fixtures/ and schemas/
python export.py                      # after any contract change
python run_demo.py --scenario happy   # also worker-failure, lease-expiry, stock-conflict
```

## Rules

1. Import names, message shapes and topics from `biohive_contracts`. Never retype them.
2. Components do not call each other. They exchange messages and use the database.
3. The database is the authority for stock and task ownership.
4. Change a task only through a legal transition, with a `version` compare-and-set, and record it in
   `task_history` (see `toy_simulator/taskdb.py`).
5. Handlers must be idempotent. Drop expired and duplicate messages.
6. Safety rules are hard constraints, never score weights.
7. Do not edit `fixtures/` or `schemas/` by hand; they are generated.
8. Do not change a contract without telling the team. Bump `SCHEMA_VERSION` for breaking changes.

## Git

- Branch from `dev` and merge back by pull request.
- The repository is public. Never commit secrets or private documents.
- `updated_data_models_and_contracts` is unfinished work. Do not merge or change it without asking
  its author.

## Skills

Step-by-step guides live in `.claude/skills/`. Tools that do not load skills automatically should
read the relevant `SKILL.md` before starting.

| Skill | Use it when |
| --- | --- |
| `biohive-orientation` | Starting work in this repo |
| `biohive-contract-change` | Adding or changing events, payloads, topics, task states or tables |
| `biohive-simulator-agent` | Adding or changing a simulated agent or scenario |
