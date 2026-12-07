# BIO-HIVE -- 3D Digital Twin Warehouse Simulation & Operations Dashboard

## Role

Act as a senior full-stack engineer, simulation engineer, and 3D
visualization developer. Your task is to extend the existing
**BIO-HIVE** repository into a working, interactive 3D digital-twin
warehouse prototype with an operations dashboard.

Do not treat this as a greenfield project. The repository already
contains a substantial Python simulation and agent-based warehouse
system. Your first responsibility is to understand and preserve that
implementation, then build the visualization and integration layers
around it.

## 1. Main objective

Build a browser-based 3D digital twin of the BIO-HIVE warehouse that
reflects the state of the actual Python simulation.

A reviewer should be able to:

-   View the warehouse as an interactive 3D environment.
-   See the existing warehouse zones, racks, aisles, stations, workers,
    and robots.
-   Start, pause, resume, reset, and control the speed of the
    simulation.
-   Submit or generate demo orders and observe agents carrying out
    tasks.
-   Watch workers and robots move through the warehouse based on
    simulation state.
-   Observe congestion, movement conflicts, blocked aisles, and safety
    incidents.
-   See warehouse KPIs and operational events update as the simulation
    runs.
-   Understand how BIO-HIVE's decentralized, nature-inspired agents
    cooperate.

The 3D scene must be a visualization of the real simulation state---not
a separate frontend-only animation.

## 2. Mandatory repository assessment

Before changing code, inspect the repository and understand its existing
architecture.

The repository already includes, among other things:

-   `biohive_contracts/` -- shared contracts, events, payload models,
    envelopes, topics, state machine, configuration, and scoring.
-   `biohive_core/` -- database wrapper and Ledger API.
-   `biohive_sim/` -- simulation, clock, world model, agent runtime,
    zone agents, resource agents, coordinator, core services, baselines,
    invariant monitoring, KPIs, and scenarios.
-   `schema.sql` and `seed.py` -- database schema and seeded warehouse
    data.
-   `run_demo.py`, `run_eval.py`, `tune.py`, and `export.py` -- existing
    execution and evaluation entry points.
-   Tests covering contracts, ledger, runtime, scenarios, MQTT,
    signaling, allocation, recovery, and learning.

Important existing implementation details:

-   `biohive_sim/sim.py` contains the authoritative `Simulation` class.
-   `biohive_sim/clock.py` provides the deterministic simulation clock.
    Simulation time must remain the source of truth for the digital
    twin.
-   `biohive_sim/world.py` builds the warehouse navigation graph from
    the existing location data. It includes coordinates, aisle
    capacities, zone mappings, occupants, congestion, blocked aisles,
    and route/position helpers.
-   `biohive_sim/resource_agent.py` already contains resource movement
    and task-execution behavior.
-   `biohive_sim/scenarios.py` contains scenarios and fault-injection
    support.
-   `Simulation.command()` already supports several operational and
    fault-injection commands, including resource availability changes,
    coordinator/zone disconnections, congestion, aisle blocking,
    partitions, message loss/delay, database availability, and stock
    shortages.
-   Existing baseline controllers and KPI functions should be reused
    where applicable.

### Repository source-of-truth rules

1.  Read the root `README.md`, `AGENTS.md`, current contracts, source
    code, and tests before implementing.
2.  Treat the executable code, current contracts, tests, and root README
    as the primary source of truth.
3.  Some documentation may describe an older architecture or earlier
    project version. Do not blindly follow stale documentation if it
    conflicts with the current code.
4.  Do not assume that a component is missing until you have inspected
    the repository and tested whether it already exists.
5.  Do not create a second simulation engine, duplicate agent system, or
    parallel source of truth.
6.  Record any architectural mismatch you discover and explain how you
    handled it.

## 3. Preserve the existing architecture

The existing Python simulation is the authoritative backend.

-   Extend the existing `Simulation`, `World`, `ResourceAgent`,
    scenario, and KPI functionality where necessary.
-   Do not replace the existing agents with frontend JavaScript agents.
-   Do not implement a second warehouse movement engine in the frontend.
-   Do not generate random frontend positions to imitate live activity.
-   Do not bypass the existing Ledger or task state machine.
-   Reuse the existing contracts and event definitions. Do not retype or
    independently redefine them in the API layer.
-   Keep database authority for inventory and task ownership.
-   Use the Ledger for legal task transitions and preserve its
    concurrency and history behavior.
-   Keep message handlers idempotent where required.
-   Do not break existing command-line demos, evaluation scripts, or
    tests.

The frontend should receive simulation snapshots and events through an
adapter/API layer. The adapter must translate existing simulation state
into dashboard-friendly data without becoming a new source of truth.

## 4. Recommended technology stack

Use the following stack unless the repository already has a suitable
implementation that should be retained.

### Backend and integration

-   Python
-   FastAPI
-   WebSockets for live state/event streaming
-   Existing BIO-HIVE simulation and database modules

### Frontend

-   React
-   TypeScript
-   Vite
-   Three.js
-   React Three Fiber
-   Drei
-   Tailwind CSS

Use clean, modular components. Keep the frontend and backend
responsibilities clearly separated.

## 5. Backend API and live-update layer

Create a dashboard-facing API adapter around the existing simulation.

The adapter should expose functionality such as:

-   Retrieve the current warehouse layout.
-   Retrieve a complete simulation snapshot.
-   Retrieve current worker and robot states and positions.
-   Retrieve zones, stations, racks, aisles, orders, and tasks.
-   Retrieve current KPIs.
-   Retrieve recent events and alerts.
-   Start, pause, resume, and reset the simulation.
-   Change simulation speed.
-   Submit a demo order.
-   Trigger supported scenarios and fault-injection commands.
-   Subscribe to live state and event updates through WebSockets.

These are dashboard-facing capabilities, not replacements for internal
BIO-HIVE contracts or communication mechanisms.

### Integration requirements

-   Use the existing simulation clock as the time source.
-   Make the simulation state available through a clear snapshot format.
-   Publish updates when meaningful state changes occur.
-   Avoid excessive polling if event-driven updates are practical.
-   Ensure that reconnecting clients can obtain a fresh full snapshot.
-   Handle API and WebSocket errors without crashing the simulation.
-   Keep the API adapter replaceable so that other team members'
    services or live APIs can be integrated later.

If a live API or another teammate's component is not yet ready, use a
mock adapter or demo data at the integration boundary. Do not block the
prototype on unfinished external components.

## 6. 3D warehouse digital twin

Create a realistic, understandable 3D warehouse environment.

### Warehouse layout

-   Use the existing seeded warehouse layout and coordinates wherever
    available.
-   Represent the existing four-zone warehouse.
-   Render racks, storage locations, aisles, intersections, and relevant
    workstations.
-   Include the required operational areas, such as a central hub or
    packing/dispatch station, only where supported by the existing
    layout or clearly identified as prototype additions.
-   Keep the 3D coordinate system mapped consistently to the backend
    warehouse coordinates.
-   Make the layout easy to understand from an elevated/isometric camera
    view.
-   Provide camera orbit, pan, and zoom controls.

Do not invent a completely different warehouse layout if the repository
already defines one.

### Visual design

Aim for a clean, modern industrial digital-twin interface:

-   Realistic warehouse proportions and clear aisle spacing.
-   Visually distinct zones.
-   Readable labels for zones and important locations.
-   Racks and storage locations that are distinguishable.
-   Workers and robots that are easy to identify.
-   Clear visual indicators for active tasks, congestion, blocked
    aisles, and safety events.
-   A restrained, professional color palette.
-   Smooth but accurate position updates.

Use visual effects only when they help explain the system's state.

## 7. Workers, robots, and movement visualization

Visualize the actual resources represented by the simulation.

Each worker or robot should have a stable identity and a visual
representation in the 3D scene.

Display useful information such as:

-   Resource ID and resource type.
-   Current zone and location.
-   Current task or assignment.
-   Availability or operational status.
-   Current movement state.
-   Destination, when applicable.

### Movement requirements

-   Read positions and movement state from the backend.
-   Map backend coordinates to the 3D scene consistently.
-   Animate movement between authoritative simulation positions.
-   Reflect route changes and destination changes.
-   Show resources waiting or yielding when appropriate.
-   Reflect congestion and blocked aisles.
-   Avoid visual teleportation where interpolation can provide a
    smoother representation.
-   Never allow the frontend to decide the actual route or movement
    outcome.

The frontend may interpolate between backend updates for visual
smoothness, but the backend remains authoritative.

## 8. Simulation movement, congestion, and safety

Inspect the existing movement implementation before extending it. The
repository already contains basic route planning, resource movement,
congestion information, and aisle-blocking support. Extend those
capabilities rather than replacing them.

The movement and safety work should address the following areas where
they are not already implemented.

### Congestion-aware routing

-   Include congestion in route cost.
-   Allow resources to replan when their current route becomes blocked
    or unsuitable.
-   Reflect route changes in the 3D view.
-   Ensure that congestion handling does not violate movement or safety
    constraints.

### Movement conflict detection

-   Detect when multiple movers are attempting to occupy the same
    constrained location or movement slot.
-   Prevent unsafe overlapping occupancy.
-   Implement movement intent or reservation logic where needed.
-   Consider space-time reservations for narrow aisles and shared
    locations.
-   Add deadlock detection and recovery behavior where needed.
-   Use the existing warehouse graph and occupancy information.

### Safety layer

Implement safety as a hard constraint, not merely a visual alert.

-   A safety stop must prevent affected workers and robots from
    continuing movement.
-   The stop mechanism must not depend solely on the normal message
    broker.
-   Ensure that the safety mechanism can act when normal communication
    is degraded.
-   Publish or expose safety events, including `SAFETY_STOP`, using the
    project's existing contracts where available.
-   Support safe recovery or resumption after the hazard is cleared.
-   Ensure blocked aisles and safety conditions cause appropriate
    stopping or rerouting.
-   Record relevant incidents so that the dashboard can display them.

Do not invent new contract names or payload formats without checking the
existing contracts and coordinating changes with the team.

## 9. Nature-inspired multi-agent behavior

BIO-HIVE should communicate its nature-inspired coordination model
through observable system behavior.

The visualization should help reviewers understand:

-   How zone agents coordinate local work.
-   How resources receive and execute assignments.
-   How the coordinator supports system-wide coordination.
-   How agents respond to local changes and disruptions.
-   How decentralized decisions contribute to warehouse-wide
    performance.

Use actual agent decisions, events, assignments, and state transitions
to drive the visualization.

Do not add decorative bee animations or visual effects that imply
behavior the backend does not actually perform. If a visual metaphor is
used, make sure it accurately represents the underlying simulation.

## 10. Operations dashboard

Build a dashboard around the 3D warehouse view.

Include the following sections where supported by the backend.

### Main KPI cards

Reuse the existing KPI calculations in `biohive_sim/kpis.py` where
possible.

Potential indicators include:

-   Orders completed.
-   Orders pending or in progress.
-   Tasks completed.
-   Resource utilization.
-   Average task or order completion time.
-   Throughput.
-   Congestion indicators.
-   Safety incidents.
-   Active workers and robots.

Do not fabricate KPI values. Clearly distinguish unavailable metrics
from zero values.

### Zone overview

For each zone, show useful operational information such as:

-   Zone status.
-   Active resources.
-   Pending work.
-   Current workload.
-   Congestion or alerts.

### Resource panel

Show a list of workers and robots with their current state, assignment,
and location. Selecting a resource should highlight it in the 3D
warehouse and show its details.

### Orders and tasks

Show current orders and task progress using the existing simulation and
Ledger state.

### Event and alert timeline

Show important events as they occur, such as:

-   New orders.
-   Task assignments and completions.
-   Resource status changes.
-   Zone coordination events.
-   Congestion.
-   Aisle blockages.
-   Safety stops and recoveries.
-   Communication or infrastructure faults.

Use actual backend events wherever possible.

## 11. Simulation controls and scenarios

Provide a clear control panel for operating the simulation.

At minimum, support:

-   Start.
-   Pause.
-   Resume.
-   Reset.
-   Simulation speed control.
-   Submit a demo order.
-   Run a supported scenario.
-   Trigger supported fault-injection commands.
-   Clear or recover from a fault where the backend supports it.

Connect controls to the existing `Simulation` methods,
`Simulation.command()`, and scenario support.

Do not implement frontend-only controls that change the appearance
without changing the backend simulation.

When a requested operation is unsupported, show a clear message rather
than pretending it succeeded.

## 12. Demo data and future integration

The prototype must be usable before every team component or live API is
complete.

-   Start with the repository's seeded database and existing simulation
    data.
-   Use mock data only for components or fields that are genuinely
    unavailable.
-   Keep mock/demo data behind a clearly defined adapter or interface.
-   Keep the same data shape where practical so that mock data can later
    be replaced by live API responses.
-   Clearly label simulated or placeholder information.
-   Do not hardcode demo resource positions in the React application.
-   Do not make the frontend dependent on a particular teammate's
    unfinished implementation.

The goal is to let the 3D visualization and dashboard progress
independently while preserving a clean integration path.

## 13. Testing and reliability

Add or update tests for the functionality you implement.

At minimum, verify:

-   The existing simulation still runs.
-   Existing tests continue to pass.
-   The API can obtain a valid simulation snapshot.
-   WebSocket clients receive updates and can reconnect.
-   Simulation controls invoke the real backend.
-   Resource positions map correctly to the 3D warehouse.
-   Movement updates are reflected correctly.
-   Congestion and blocked aisles are represented accurately.
-   Movement conflict prevention works for the cases implemented.
-   Safety stops prevent affected movement.
-   KPI values are sourced from the backend.
-   The dashboard handles missing or unavailable data gracefully.

Do not remove or weaken existing tests to make the new implementation
pass.

## 14. Suggested implementation phases

Work incrementally. Do not attempt to build the entire system in one
unverified step.

### Phase 1 -- Repository assessment

-   Inspect the complete repository structure.
-   Read the root README and AGENTS instructions.
-   Identify the authoritative simulation entry points and data models.
-   Run the existing tests and demo if possible.
-   Document what already exists and what genuinely needs
    implementation.

### Phase 2 -- Backend adapter

-   Create the API layer around the existing simulation.
-   Implement snapshot and control endpoints.
-   Add WebSocket updates.
-   Verify that the adapter does not duplicate simulation logic.

### Phase 3 -- 3D warehouse foundation

-   Create the React application if one does not already exist.
-   Render the existing four-zone warehouse layout.
-   Add racks, aisles, stations, labels, and camera controls.
-   Verify that the frontend geometry maps to backend coordinates.

### Phase 4 -- Live resources and movement

-   Render actual workers and robots.
-   Connect resource state and positions to the backend.
-   Add smooth visual interpolation.
-   Show assignments, destinations, waiting, and route changes.

### Phase 5 -- Movement and safety

-   Complete the required congestion-aware routing and replanning.
-   Add movement conflict prevention and reservations where needed.
-   Add deadlock handling where needed.
-   Implement or complete the independent safety-stop behavior.
-   Test these behaviors through scenarios and fault injection.

### Phase 6 -- Dashboard and controls

-   Add KPI cards, zone overview, resource panel, orders/tasks, and
    event timeline.
-   Connect all controls to the real simulation.
-   Add scenario and fault-injection controls.

### Phase 7 -- Integration and validation

-   Replace temporary mock adapters with available live components.
-   Verify the end-to-end workflow.
-   Run tests and fix regressions.
-   Document setup, execution, configuration, and known limitations.

## 15. Initial milestone -- working prototype

Prioritize a small but fully working end-to-end milestone before
expanding the feature set.

The first demonstrable version should include:

1.  A 3D warehouse representing the existing four zones.
2.  Racks, aisles, and relevant stations based on the existing warehouse
    layout.
3.  Actual simulated workers and robots.
4.  Live or regularly refreshed resource positions from the Python
    simulation.
5.  Start, pause, resume, and reset controls connected to the backend.
6.  A small set of useful live KPIs.
7.  A basic event or activity panel.
8.  A reliable local run procedure.

Once this milestone works, expand movement conflict handling, safety
behavior, scenarios, and the remaining dashboard features.

## 16. Development rules

-   Inspect before editing.
-   Make small, verifiable changes.
-   Follow the repository's existing coding conventions.
-   Reuse existing contracts and services.
-   Keep simulation logic in the Python backend.
-   Keep rendering and user interaction in the frontend.
-   Keep the API adapter thin.
-   Do not silently change shared contracts.
-   Do not break existing command-line tools or tests.
-   Do not claim a feature is complete unless it is implemented and
    tested.
-   Clearly report assumptions, limitations, and any required
    coordination with other team members.

## 17. Final expected result

The final result should be a working BIO-HIVE 3D digital-twin prototype
in which a reviewer can open the application, view the warehouse, run
the existing agent-based simulation, and observe the real system state
through the 3D environment and operations dashboard.

The prototype should demonstrate actual agent coordination, task
execution, worker/robot movement, congestion response, safety behavior,
and operational KPIs---not merely a static 3D warehouse model.
