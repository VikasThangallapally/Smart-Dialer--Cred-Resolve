# Architecture Decision Record

## Context

SmartDialer is a technical-assignment prototype for coordinating outbound calls. The design prioritizes correctness, explainability, and testability over production-scale infrastructure. The decisions below describe the boundaries used by the current implementation.

## Python

**Decision:** Use Python for the application and tests.

**Why:** Python has a small amount of ceremony and good support for dataclasses, threading, SQLite, FastAPI, and pytest.

**Problem solved:** The prototype needs several cooperating components that can be demonstrated quickly and read easily during an interview.

**Makes easier:** Writing small modules, deterministic tests, simulations, and API endpoints.

**Makes harder:** CPU-heavy parallel work and some strict compile-time guarantees require additional discipline or tooling.

**Alternative considered:** Java or C# would provide stronger static typing and mature concurrency libraries, but would add more ceremony for this assignment.

## SQLite

**Decision:** Use SQLite as the persistence layer.

**Why:** It is available in the standard Python distribution, supports transactions, and is sufficient for a local prototype.

**Problem solved:** Agent, borrower, call, campaign, and processed-event state need durable storage with atomic updates.

**Makes easier:** Local setup, repeatable tests, schema inspection, and transaction demonstrations.

**Makes harder:** Horizontal scaling, high write concurrency across nodes, and operational database management.

**Alternative considered:** PostgreSQL would be a stronger production choice, but it would add an external service and setup requirements that are not needed here.

## Rule-Based Predictive Pacing

**Decision:** Use a transparent formula rather than a machine-learning model.

**Why:** The assignment needs a recommendation that can be explained, tested, and adjusted without a training pipeline.

**Problem solved:** The system needs to estimate how many additional calls might be started from answer rate, talk time, setup time, and current capacity.

**Makes easier:** Deterministic tests, debugging, interview explanation, and safe bounding of recommendations.

**Makes harder:** It cannot learn complex campaign behavior or adapt automatically to changing patterns.

**Alternative considered:** A trained predictive model could estimate answer probability more accurately, but would require data collection, training, evaluation, and model operations.

## Historical Dataset Adapter

**Decision:** Use a small standard-library CSV loader to turn historical calls, attempts, and provider status into pacing metrics.

**Why:** The supplied data can improve the rule-based recommendation without introducing a training pipeline or a data-processing dependency.

**Problem solved:** The pacing engine can use observed answer rates, talk durations, recent failures, and provider availability instead of relying only on manually supplied example values.

**Makes easier:** Replaying historical campaign conditions, testing metric calculations, and explaining exactly how raw fields influence pacing.

**Makes harder:** CSV parsing is not a complete analytics pipeline, and the loader does not provide feature versioning, validation reports, or incremental updates.

**Alternative considered:** Pandas and a dedicated feature pipeline would be more convenient for larger analysis, but would add dependency and operational complexity that is unnecessary for this prototype.

The measured inputs and reproducible scenario outputs are collected in [docs/predictive_pacing_report.md](predictive_pacing_report.md).

## Safety Controller

**Decision:** Put an independent Safety Controller between pacing and allocation.

**Why:** A recommendation is advisory and must not be trusted as the final capacity decision.

**Problem solved:** It prevents excessive new work when agents, calls, provider health, failure rates, or availability conditions are unsafe.

**Makes easier:** Centralizing hard limits, rejecting predictive requests, reducing batches, and falling back to one progressive call.

**Makes harder:** There are two capacity calculations to reason about, and the controller can intentionally reduce throughput.

**Alternative considered:** Letting the allocator enforce all limits would couple pacing policy to resource reservation and make the safety boundary less visible.

## Provider Abstraction

**Decision:** Depend on a small `BaseProvider` interface.

**Why:** Dialing and orchestration should not depend on provider-specific APIs or event formats.

**Problem solved:** Provider initiation, cancellation, health, and event retrieval need a stable boundary.

**Makes easier:** Swapping provider implementations, testing failure behavior, and keeping the dialer provider-agnostic.

**Makes harder:** The interface must represent only common capabilities, so provider-specific features are not exposed directly.

**Alternative considered:** Calling provider-specific classes from the dialer would be quicker initially but would spread integration details through the application.

## Mock Providers

**Decision:** Use deterministic mock providers instead of real telecom integrations.

**Why:** The assignment is about orchestration and correctness, not telephony credentials or network behavior.

**Problem solved:** Tests and simulations need repeatable success, timeout, duplicate-event, and out-of-order scenarios.

**Makes easier:** Offline development, failure reproduction, and fast test execution.

**Makes harder:** The prototype does not validate real provider protocols, latency distributions, authentication, or webhook behavior.

**Alternative considered:** Integrating a real telecom provider would provide realism but introduce credentials, external dependencies, cost, and nondeterministic tests.

## State Machines

**Decision:** Represent agent and call lifecycle states with enums and explicit allowed-transition maps.

**Why:** State transitions are central to correctness and should be visible in code.

**Problem solved:** Invalid lifecycle changes can otherwise leave agents or calls in contradictory states.

**Makes easier:** Reviewing legal transitions, rejecting invalid operations, and testing normal and failure paths.

**Makes harder:** Every new state or transition must be added deliberately in more than one related layer.

**Alternative considered:** Raw strings and implicit workflow rules would require less code initially but would make invalid states easier to create.

## Atomic Agent Reservation

**Decision:** Reserve an agent with a SQLite transaction and a conditional update from `available` to `reserved`.

**Why:** The reservation must be decided by the database, not by a read followed by an unprotected write.

**Problem solved:** Two workers cannot both successfully reserve the same available agent.

**Makes easier:** Reasoning about ownership and writing deterministic concurrency tests with separate connections.

**Makes harder:** SQLite write transactions serialize competing work and can become a throughput bottleneck at larger scale.

**Alternative considered:** An in-memory lock would not protect multiple processes or survive restarts. Redis or a distributed lock service would add infrastructure that is unnecessary for this prototype.

## Idempotent Event Processing

**Decision:** Persist provider event IDs with a unique constraint and claim them inside the event transaction.

**Why:** Providers can retry delivery, and workers can restart while processing an event.

**Problem solved:** Duplicate events do not cause duplicate state transitions or repeated side effects.

**Makes easier:** Safe retries, replay handling, and proving that a worker crash rolls back both the event claim and state update.

**Makes harder:** The processed-event table grows over time and requires retention or archival policy in a production system.

**Alternative considered:** Keeping event IDs only in process memory would be simpler but would fail after a restart and would not work across workers.

## Recovery Strategy

**Decision:** Run a simple timeout-based recovery pass for stale reservations and setup calls.

**Why:** A crashed worker can leave an agent or borrower reserved without a completed call.

**Problem solved:** Stale resources are returned to usable states, and interrupted setup calls are marked failed.

**Makes easier:** Restart recovery, operational diagnosis, and failure tests without introducing a coordinator service.

**Makes harder:** Recovery is time-based and can be less precise around long-running operations or clock issues.

**Alternative considered:** Distributed leases, heartbeats, and a recovery queue would provide stronger operational guarantees but are beyond the scope of this prototype.

## Simple Architecture Instead of Microservices

**Decision:** Keep the system as one Python application with clear modules and services.

**Why:** The assignment is small, and the main engineering risks are state consistency and failure behavior rather than independent service scaling.

**Problem solved:** It avoids distributed coordination, network failure modes, deployment complexity, and duplicated data contracts.

**Makes easier:** Local execution, code review, debugging, testing, and explaining the complete call lifecycle.

**Makes harder:** Components cannot be deployed or scaled independently, and a single process is not a production availability strategy.

**Alternative considered:** Separate allocator, provider, event, pacing, and recovery microservices would introduce queues, service discovery, distributed transactions, and operational overhead without improving this prototype's core learning goals.
