# toy_simulator

Simulated workers plus stand-ins for components that are not built yet, so the data contract can be
exercised end to end without an MQTT broker.

## Files

| File | Role |
| --- | --- |
| `sim.py` | `Simulation`: builds everything and steps time forward |
| `clock.py` | `SimClock`: simulated time, so runs are fast and repeatable |
| `bus.py` | `InMemoryBus`: MQTT-like wildcards and retained messages; keeps a log of messages |
| `agent_base.py` | `BaseAgent`: send, subscribe, validate, drop expired, duplicate and own messages |
| `world.py` | Warehouse routing graph (NetworkX) loaded from the database |
| `sim_worker.py` | `SimWorker`: one human or robot; accepts, walks, picks, reports |
| `zone_agent_stub.py` | Minimal zone agent: scores workers, reserves with a lease, reassigns on failure |
| `backend_stub.py` | Stands in for orders, inventory, planning and fulfilment |
| `taskdb.py` | `transition()`: legal-move check, compare-and-set and history; `atomic()` |
| `safety.py` | `SafetyState`: which stops are in force |

## Usage

From `contracts_data_models/`:

```python
import seed
from biohive_contracts import Priority
from toy_simulator import Simulation

seed.build("biohive.db")
sim = Simulation("biohive.db")
sim.backend.submit_order("ORD-1024", [("SKU-101", 2), ("SKU-205", 1), ("SKU-310", 3)], Priority.HIGH)
sim.run_until(lambda: sim.order_status("ORD-1024") == "READY_FOR_DISPATCH")
```

## Scenarios (`python run_demo.py --scenario ...`)

| Scenario | What happens |
| --- | --- |
| `happy` | ORD-1024 is picked in zones A, C and D |
| `worker-failure` | The worker holding TASK-501 goes offline; the task is reassigned |
| `lease-expiry` | Robot R1 never accepts; the lease expires and the task is reassigned |
| `stock-conflict` | Two orders each ask for 40 of SKU-101 (45 available); one is rejected |

## Not implemented yet

- Advertising to neighbour zones and bidding
- Congestion signals and the congestion and suitability score terms (both are 0)
- Route costs with congestion or risk; routing is plain shortest path
- Autonomous mode
- `SIM_COMMAND` values other than `MAKE_UNAVAILABLE` and `RESTORE`

## Limits to know

- `TASK_RESERVED` carries no task details, so the zone agent repeats `TASK_CREATED` before it.
- A message that fails validation is recorded in `bus.errors` and dropped.
- The backend settles stock from the task table, so orders update one tick after completion.
- Short picks are rejected; there is no return-to-stock flow.
