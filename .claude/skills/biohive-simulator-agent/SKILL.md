---
name: biohive-simulator-agent
description: Add or change a simulated agent or demo scenario in the BioHive toy simulator. Use when prototyping a component such as bidding, signals or movement.
---

# Simulator agents

All paths are under `contracts_data_models/`. Read `toy_simulator/README.md` and study
`toy_simulator/sim_worker.py` first.

## Shape of an agent

```python
from biohive_contracts import Event, topics

from .agent_base import BaseAgent


class MyAgent(BaseAgent):
    def __init__(self, bus, clock):
        super().__init__("my-agent", bus, clock)        # unique name: own messages are ignored
        self.listen(topics.TASKS_COMPLETION)             # subscribe to the topic
        self.on(Event.TASK_COMPLETED, self._on_done)     # handle the event

    def _on_done(self, env, payload):                    # payload is already typed
        ...

    def tick(self, dt):                                  # called once per simulated step
        ...
```

Publish with `self.send(event, payload, correlation_id=..., zone=...)`.
Register the agent in `Simulation.__init__` (`sim.py`) by adding it to `self.agents`.

## Rules

- Take time from `self.clock`, never `datetime.now()`.
- Change tasks with `taskdb.transition()` and check its return value; `False` means another agent won.
- Read weights and thresholds from the `config` table.
- Handlers must tolerate duplicates.

## New scenario

Add it to `choices` and `main()` in `run_demo.py`, and to the table in `toy_simulator/README.md`.

## Verify

Run `python -m pytest -q` and every scenario. Each should report `Contract errors on the bus: none`.
Add a test in `tests/` for new behaviour.
