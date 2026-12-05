# Scope

## Goal

Orchestrate warehouse picking with cooperating zone agents, so that allocation does not depend on a
single central controller.

## In the repository

- Data contract: 40 events, payload models, topics, task state machine
- SQLite schema and demo seed data
- Generated fixtures and JSON Schemas
- Toy simulator with four scenarios, and 53 tests

## Planned, referred to by the code, not built

- Real zone agents with cross-zone advertising and bidding
- Quorum signals such as congestion and workload spikes
- Congestion-aware movement and conflict handling
- Global coordinator, and operation without it
- Backend services with a REST API; PostgreSQL later
- MQTT broker (Mosquitto)
- React dashboard with simulation controls
- Comparison of BioHive against a baseline (`kpi_runs` table)
- Safety stop for real equipment and movement

## Open questions for the team

The repository does not answer these:

1. What is out of scope?
2. What are the deadline and milestones?
3. Which measures and targets decide that BioHive beats the baseline?
4. Is v2.0 the agreed next contract?
5. Where should the project plan and specification live? Only add them to this public repository if
   the team agrees.
