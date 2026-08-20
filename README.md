# SmartDialer

SmartDialer is a small Python prototype for coordinating outbound calls across a pool of agents. It demonstrates agent and call state management, safe reservations, provider event handling, pacing recommendations, failure recovery, and concurrency testing.

The project is intentionally designed as a technical-assignment prototype. It uses SQLite and deterministic mock providers rather than introducing distributed infrastructure or connecting to a real telecom service.

## Problem Statement

An outbound dialer needs to match borrowers to available agents without assigning one agent or borrower to multiple calls. It must also cope with provider timeouts, duplicate events, events arriving out of order, worker crashes, and changing agent availability.

The difficult part is coordinating these transitions safely while keeping the behavior understandable and testable.

## Goals

- Reserve agents and borrowers atomically.
- Keep agent and call state transitions explicit.
- Make provider events idempotent and tolerant of stale ordering.
- Bound new dialing when provider health or recent failures deteriorate.
- Recover stale reservations after an interrupted worker.
- Provide a small API, simulation, and load test for the prototype.

## Architecture

The main predictive cycle is:

```text
Campaign
	|
	v
Predictive Pacing Engine --> Safety Controller
											 |
											 v
									Call Allocator
											 |
											 v
								 Mock Telecom Provider
											 |
											 v
									Event Handler
											 |
											 v
								 Call and Agent State
```

The `SmartDialerService` coordinates one cycle. The pacing engine receives plain metrics and does not receive a provider object or allocate calls. The Safety Controller independently checks the current database state before the allocator performs work.

## Main Components

- `app/models/`: dataclasses for agents, borrowers, calls, and campaigns.
- `app/state_machines/`: explicit agent and call transition maps.
- `app/database/`: SQLite schema, repositories, and reservation transactions.
- `app/dialer/`: allocation, progressive dialing, and rule-based pacing.
- `app/safety/`: per-call and batch safety gates.
- `app/providers/`: provider interface and deterministic mock providers.
- `app/events/`: event normalization, ordering, idempotency, and state updates.
- `app/services/`: orchestration and stale-work recovery.
- `app/main.py`: small FastAPI interface.
- `simulation/`: deterministic scenario runner and metrics.
- `load_test/`: lightweight SQLite allocation benchmark.

## Agent State Machine

The agent state machine supports:

```text
OFFLINE -> AVAILABLE -> RESERVED -> DIALING -> CONNECTED -> WRAP_UP -> AVAILABLE
								 |                                      
								 v                                      
							  PAUSED <------------------------------ AVAILABLE
```

The implementation uses `AgentState` and rejects transitions that are not in the explicit `ALLOWED_TRANSITIONS` map. The database-backed dialer uses the same conceptual states when reserving and releasing agents.

## Call State Machine

Calls use the following states:

```text
QUEUED -> RESERVED -> INITIATED -> RINGING -> ANSWERED -> CONNECTED -> COMPLETED
	|          |           |           |          |          |
	+----------+-----------+-----------+----------+----------+--> FAILED / CANCELLED
```

Terminal states are `COMPLETED`, `FAILED`, and `CANCELLED`. The call state machine rejects invalid transitions, while event ordering also prevents a late provider event from reopening a terminal call.

## Progressive Dialing

`ProgressiveDialer` starts at most one call for each reserved agent. It:

1. Checks provider health.
2. Selects and atomically reserves an available agent.
3. Selects and reserves an eligible borrower.
4. Creates a call record.
5. Initiates one provider attempt.
6. Releases reservations and records a failed call when setup fails.

It does not automatically retry a failed provider attempt. This keeps retries bounded and prevents duplicate outbound calls.

## Predictive Pacing

`PredictivePacingEngine` is a rule-based recommendation component. It does not place calls, access a provider, or reserve agents.

It considers available capacity, connected and ringing calls, answer rate, average talk time, setup time, provider health, recent answer behavior, and recent failure rate. The calculation starts with one call per free capacity and adds a bounded pre-dialing bonus. Provider failures reduce the recommendation.

The result contains `recommended_calls`, the answer rate, average talk time, and a human-readable reason.

### Dataset-Backed Metrics

The optional `DatasetMetricsLoader` in `app/services/dataset_metrics.py` reads the provided CSV exports and produces the existing `CampaignMetrics` input. It uses:

- `Data sets/calls.csv` for historical and recent answer rates and answered talk time.
- `Data sets/call_attempts.csv` for recent provider failure rate.
- `Data sets/vendor_telephony.csv` for whether at least one provider is active.

Example:

```python
from app.services.dataset_metrics import DatasetMetricsLoader

metrics = DatasetMetricsLoader(
	"Data sets/calls.csv",
	"Data sets/call_attempts.csv",
	"Data sets/vendor_telephony.csv",
).load("CMP0000001")
```

The loader uses the data as historical input only. It does not train a model or copy borrower information into application state. Sensitive columns should be masked before sharing or committing datasets.

For the complete formula, current dataset metrics, representative recommendation, simulation output, and load-test results, see [docs/predictive_pacing_report.md](docs/predictive_pacing_report.md).

## Safety Controller

`SafetyController` is the hard boundary before allocation. It independently counts available and reserved agents plus initiated, ringing, answered, and connected calls. It also checks provider health, maximum batch size, recent failure rate, and sudden availability drops.

It returns one of:

- `APPROVE`: use the requested count.
- `REDUCE`: use the independently calculated safe capacity.
- `REJECT`: do not start new predictive work.
- `FALLBACK_TO_PROGRESSIVE`: permit at most one cautious call.

The pacing recommendation is never treated as authoritative. Existing calls are not cancelled merely because new calls are rejected.

## Mock Telecom Providers

`BaseProvider` defines the provider interface: call initiation, cancellation, health, and event retrieval.

- `ProviderA` is deterministic and normally healthy.
- `ProviderB` can simulate timeouts, duplicate events, and out-of-order events.

These providers do not contact a telecom service. Provider attempts are bounded by a one-attempt default retry policy. Provider health can be reset explicitly after recovery.

## Concurrency Strategy

SQLite transactions use `BEGIN IMMEDIATE` for agent and borrower reservation. The update is also conditional on the resource still being available or eligible:

```sql
UPDATE agents
SET current_state = 'reserved'
WHERE id = ? AND current_state = 'available'
```

This means competing workers serialize at the database boundary. Only one can successfully reserve a particular agent or borrower. Concurrency tests use real Python threads, barriers, and separate SQLite connections.

## Idempotency Strategy

Provider event IDs are persisted in `processed_provider_events`, which has a unique event ID index. The event handler claims an event with `INSERT OR IGNORE` in the same transaction as the call and agent updates.

If a duplicate event arrives, it is ignored. If processing fails before commit, the event claim is rolled back and can be safely retried.

## Out-of-Order Event Handling

Events carry an optional sequence number. The handler compares it with the call's stored sequence and ignores stale events. Terminal calls cannot be reopened by late `ANSWERED`, `CONNECTED`, or other non-terminal events.

Supported provider event types include `RINGING`, `ANSWERED`, `CONNECTED`, `COMPLETED`, `FAILED`, and `CANCELLED`.

Terminal events release the agent. Completed calls mark the borrower completed; failed and cancelled calls return the borrower to an eligible non-reserved state.

## Failure Recovery

`RecoveryService` detects stale agents, borrowers, and calls using reservation/update timestamps and a configurable timeout.

- Stale setup calls are marked `FAILED`.
- Stale agent reservations are returned to `AVAILABLE`.
- Stale borrower reservations are returned to `NEW`.
- Recovery runs in one SQLite transaction.

This is a simple restart/recovery pass, not a distributed lease manager.

## Simulation

The simulation uses in-memory SQLite and deterministic mock behavior. It includes:

- Scenario A: 20% answer rate, 120-second average talk time.
- Scenario B: 50% answer rate, 90-second average talk time.
- Scenario C: 70% answer rate, 180-second average talk time.
- Scenario D: changing answer rate, talk time, provider conditions, and agent availability.

It reports agent utilization, initiated calls, connected calls, failed calls, pacing recommendations, and Safety Controller decisions.

## Load Testing

The lightweight load test exercises SQLite seeding and allocation-only work for 100, 1,000, and 10,000 agents. It does not make real calls or use a telecom provider.

It reports processing time, calls processed, allocation success rate, Safety Controller decisions, failed operations, approximate throughput, and likely bottlenecks. At larger sizes, repeated SQLite scans, sorting, and per-allocation write transactions become the main costs.

## Project Structure

```text
smart-dialer/
├── app/
│   ├── database/
│   ├── dialer/
│   ├── events/
│   ├── models/
│   ├── providers/
│   ├── safety/
│   ├── services/
│   └── state_machines/
├── data/
├── docs/
├── load_test/
├── results/
├── simulation/
├── tests/
│   ├── concurrency/
│   ├── failure/
│   ├── integration/
│   └── unit/
├── .env.example
├── .gitignore
├── README.md
└── requirements.txt
```

## Installation

Python 3.11 or newer is recommended.

```powershell
cd smart-dialer
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

The default SQLite database is `smart_dialer.db` in the project root. Set `SMART_DIALER_DB_PATH` to use another path.

## How to Run

Run the following commands from the `smart-dialer` project root. The `-m` form is intentional: it keeps the `app`, `simulation`, and `load_test` packages importable on Windows and other platforms.

Start the FastAPI application with Uvicorn:

```powershell
python -m uvicorn app.main:app --reload
```

The API is then available at `http://127.0.0.1:8000`. FastAPI's generated OpenAPI page is available at `/docs`.

## How to Run Tests

Run the complete test suite:

```powershell
python -m pytest tests/unit tests/integration tests/concurrency tests/failure -q
```

The tests cover state machines, allocation, event processing, API behavior, concurrency, recovery, simulation, and provider failures.

## How to Run the Simulation

```powershell
python -m simulation.run_simulation
```

The command prints a readable summary after each scenario.

## How to Run the Load Test

```powershell
python -m load_test.run_load_test
```

The benchmark is intentionally capped and suitable for a normal developer laptop.

The expected output is a short report for 100, 1,000, and 10,000 agents. It is a local allocation benchmark, not a claim of production telecom throughput.

## Design Trade-offs

- SQLite keeps the prototype self-contained and makes transaction behavior easy to inspect.
- Explicit SQL and small repositories are easier to explain than a full ORM for this assignment.
- The pacing engine is rule-based rather than machine-learning based, so its decisions are transparent.
- Provider behavior is deterministic, which makes failure and ordering tests repeatable.
- The default retry policy favors avoiding duplicate calls over maximizing recovery speed.
- The service handles one dialing cycle at a time; it is not a background job system.

## Scalability Considerations

The load test shows that the prototype remains simple at small sizes but becomes dominated by SQLite scans and per-call transactions as the agent count grows. A larger system would need indexed candidate queries, batch reservation, connection pooling, partitioning, and likely a durable work queue.

Those changes would also require stronger lease semantics, operational monitoring, and a carefully defined ownership model for reservations.

## Limitations

- Providers are mocks; no real telephony integration exists.
- SQLite is a prototype persistence layer, not a production multi-node database.
- There is no authentication, authorization, rate limiting, or tenant isolation on the API.
- Campaign metrics are supplied as inputs rather than calculated from a complete analytics pipeline.
- Recovery is a periodic stale-record pass, not a distributed coordinator.
- The API is intentionally small and has no frontend.
- There is no durable external event queue or provider webhook server.
- The state machines and database workflow are related but not yet unified behind one domain aggregate.

## Future Improvements

- Add indexes and batch allocation paths for larger campaigns.
- Add provider-specific circuit breakers and health windows.
- Persist provider health and retry history.
- Add authentication, request validation policies, and operational metrics.
- Add a durable event-ingestion queue with replay controls.
- Improve campaign-level reporting and historical metric storage.
- Add integration tests against a provider contract implementation.
- Move from SQLite to a production relational database only when the workload requires it.
