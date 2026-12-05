# Design decisions

Recorded from the code and READMEs on `dev`. "Reason" states what those sources give or what follows
directly from the code. Add new decisions at the end; mark replaced ones instead of deleting them.

| No. | Decision | Reason | Consequence |
| --- | --- | --- | --- |
| D1 | One shared contract package | Nobody retypes a state, topic or field name | Contract changes affect everyone |
| D2 | Components communicate only by messages and the database | Parts can be built and replaced independently | Both interfaces must stay stable |
| D3 | The database is the authority for stock and task ownership | Messages and caches are copies and can be stale | Agents re-read after losing a write |
| D4 | Compare-and-set on a `version` column | Decentralised agents avoid conflicts without a central lock | Callers must handle "0 rows changed" |
| D5 | Safety-critical invariants live in database constraints | A bug in one agent cannot break them | Enum changes may need schema changes |
| D6 | Pydantic models reject unknown fields | Typos fail at once | Adding a field is a coordinated change |
| D7 | Messages carry ids and expiry | Stale or repeated messages are ignored | Handlers must be idempotent |
| D8 | Worker and signal topics end in a key (v1.1) | MQTT retains one message per topic | Publishers use `route()` or pass a key |
| D9 | `FAILED` is reachable from every non-final state (v1.1) | A task whose leases kept expiring could never fail | |
| D10 | Rack ids are `<aisle>-R<nn>`; the aisle is the routing node | The plan used two schemes | One id format everywhere |
| D11 | SQLite now, PostgreSQL later | Runs without a server | Keep SQL portable |
| D12 | Simulated clock and in-memory bus | Runs are fast and repeatable without a broker | A real MQTT client must replace the bus |
| D13 | Safety rules are hard constraints, not score weights | Tuning must not trade away safety | |
| D14 | Weights and thresholds live in the `config` table | They are starting values to tune by experiment | |

## Template

**D<n>: title.** Date, who decided. Context. Decision. Alternatives considered. Consequences.
