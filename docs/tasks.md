# Tasks

Proposed from gaps in the code; the team has not agreed priorities. Owners follow the table in
`contracts_data_models/biohive_contracts/README.md`.

## First

- [ ] Decide on `updated_data_models_and_contracts`. Its tests, export and demo fail on import. Ask
      its author for the missing files before porting anything (all)
- [ ] Merge `docs/main-readme` into `main` (any)
- [ ] Add CI that runs the tests and checks that `fixtures/` and `schemas/` are current (any)
- [ ] Answer the open questions in [scope.md](scope.md) (all)

## Agents and allocation (Member 1)

- [ ] Advertise overloaded tasks to neighbour zones and handle bids
- [ ] Fill the congestion and suitability score terms
- [ ] Emit and clear workload signals
- [ ] Write the reservation and its task change in one transaction (the stub does two writes)
- [ ] Stop one worker holding two live assignments at database level
- [ ] Run without the coordinator, with a scenario and test

## Movement, simulation and safety (Member 2)

- [ ] Congestion-aware route cost and replanning
- [ ] Conflict detection and `MOVEMENT_ALERT`
- [ ] Handle `SAFETY_STOP` and `SAFETY_CLEAR`
- [ ] Implement the remaining `SIM_COMMAND` values

## Backend (Member 3)

- [ ] Split `backend_stub.py` into order, inventory and fulfilment services
- [ ] Persist completed-task tracking (the stub keeps it in memory)
- [ ] REST API returning the contract models

## Messaging and dashboard (Member 4)

- [ ] MQTT client with the same methods as `InMemoryBus`, tested against Mosquitto
- [ ] Generate TypeScript types from `schemas/` and build the React dashboard

## Contract questions

- [ ] `TASK_RESERVED` has no location, so a worker that missed `TASK_CREATED` cannot act (all)
- [ ] Stop the test run from rewriting tracked files (Member 4)
