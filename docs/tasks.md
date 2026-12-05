# Tasks

Proposed from gaps in the code; the team has not agreed priorities. Owners follow the table in
`contracts_data_models/biohive_contracts/README.md`.

## First

- [ ] Decide on `updated_data_models_and_contracts`. Its tests, export and demo fail on import. Ask
      its author for the missing files before porting anything (all)
- [x] Merge `docs/main-readme` into `main` (PR #3)
- [ ] Add CI that runs the tests and checks that `fixtures/` and `schemas/` are current (any)
- [ ] Answer the open questions in [scope.md](scope.md) (all)

## From the architecture review

- [x] C1 to C8, the critical findings
- [ ] H2 outbox, H3 order intake, H4 bus permissions, H5 agent monitor
- [ ] Return-to-stock and short-pick flows
- [ ] Check v2.0 against C1, C3, C4, C5 and C8

## Agents and allocation (Member 1)

- [ ] Advertise overloaded tasks to neighbour zones and handle bids
- [ ] Fill the congestion and suitability score terms
- [ ] Emit and clear workload signals
- [ ] Stop one worker holding two live assignments at database level
- [ ] Run without the coordinator, with a scenario and test

## Movement, simulation and safety (Member 2)

- [ ] Congestion-aware route cost and replanning
- [ ] Conflict detection and `MOVEMENT_ALERT`
- [ ] Stop movement engine and robots on `SAFETY_STOP`, including a path independent of the broker
- [ ] Implement the remaining `SIM_COMMAND` values

## Backend (Member 3)

- [ ] Split `backend_stub.py` into order, inventory and fulfilment services
- [ ] REST API returning the contract models

## Messaging and dashboard (Member 4)

- [ ] MQTT client with the same methods as `InMemoryBus`, tested against Mosquitto
- [ ] Generate TypeScript types from `schemas/` and build the React dashboard

## Contract questions

- [ ] Put task details in `TASK_RESERVED` so zone agents need not repeat `TASK_CREATED` (all)
- [ ] Stop the test run from rewriting tracked files (Member 4)
