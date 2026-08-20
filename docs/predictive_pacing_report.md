# SmartDialer Prediction and Simulation Report

## Purpose

This document collects the SmartDialer pacing logic, dataset-backed inputs, deterministic simulation results, and load-test observations in one place for assignment review.

The predictor is a rule-based recommendation engine. It does not place calls, reserve agents, call a telecom provider, or bypass the Safety Controller.

## Prediction Logic

The engine starts with the number of currently usable agent slots:

```text
active_calls = connected_calls + ringing_calls
capacity = available_agents - active_calls
```

It then calculates a bounded pre-dialing bonus:

```text
pacing_bonus = capacity
                * (1 - answer_rate)
                * call_setup_time
                / (average_talk_time + call_setup_time)
```

The initial recommendation is:

```text
recommended_calls = round(capacity + pacing_bonus)
```

Recent provider failure rate reduces the recommendation:

```text
recommended_calls = round(recommended_calls * (1 - recent_failure_rate))
```

The recommendation is always sent to the Safety Controller. The Safety Controller independently checks current capacity, active calls, provider health, recent failures, and availability changes before any allocation occurs.

## Dataset-Backed Inputs

The provided CSV files are read by `DatasetMetricsLoader`:

- `Data sets/calls.csv`
- `Data sets/call_attempts.csv`
- `Data sets/vendor_telephony.csv`

Current dataset profile:

| Dataset | Rows | Relevant use |
|---|---:|---|
| `agents.csv` | 30,000 | Agent population and status |
| `agent_sessions.csv` | 15,000 | Session and channel context |
| `borrowers.csv` | 30,600 | Borrower records |
| `calls.csv` | 91,350 | Historical outcomes and durations |
| `call_attempts.csv` | 120,000 | Attempt outcomes and failures |
| `campaigns.csv` | 120 | Campaign context |
| `vendor_telephony.csv` | 15 | Provider status |

Observed status distributions:

- Calls: `18,146 ANSWERED`, `18,330 BUSY`, `18,276 FAILED`, `18,363 NO_ANSWER`, `18,235 VOICEMAIL`.
- Attempts: `24,023 CONNECTED`, `23,811 FAILED`, `24,087 RINGING`, `24,042 NO_ANSWER`, `24,037 BUSY`.
- Vendors: `6 ACTIVE`, `9 INACTIVE`.

The current all-campaign metric calculation produced:

| Metric | Value |
|---|---:|
| Historical answer rate | `0.198643` |
| Recent answer rate | `0.200000` |
| Recent calls sampled | `20` |
| Recent calls answered | `4` |
| Average answered talk time | `452.93 seconds` |
| Attempt failure rate | `0.198425` |
| At least one active provider | `true` |

## Representative Recommendation

For the following current-state example:

```text
Available agents: 10
Connected calls: 2
Ringing calls: 1
Answer rate: 0.20
Average talk time: 452.93 seconds
Call setup time: 30 seconds
Recent failure rate: 0.198425
```

The pacing engine returned:

```text
recommended_calls = 6
```

Reason:

```text
7 agent slots remain after 3 active calls; answer rate is 0.20;
average talk time is 453s; call setup time is 30s;
recent campaign answer rate was used; recent campaign behavior:
4 answers from 20 calls; recent provider failure rate is 0.20
```

This is only a recommendation. The Safety Controller remains authoritative.

## Simulation Results

The simulator uses deterministic mock providers and in-memory SQLite. It does not make real calls.

| Scenario | Agent utilization | Calls initiated | Calls connected | Calls failed | Pacing recommendations | Safety decisions |
|---|---:|---:|---:|---:|---|---|
| A: 20% answer, 120s talk | `0.40` | `8` | `2` | `6` | `[5, 2, 2, 1]` | `APPROVE`, `FALLBACK_TO_PROGRESSIVE`, `FALLBACK_TO_PROGRESSIVE`, `FALLBACK_TO_PROGRESSIVE` |
| B: 50% answer, 90s talk | `1.00` | `15` | `10` | `5` | `[5, 5, 2, 3]` | `APPROVE` x4 |
| C: 70% answer, 180s talk | `1.00` | `18` | `14` | `4` | `[5, 5, 4, 4]` | `APPROVE` x4 |
| D: changing conditions | `0.50` | `7` | `2` | `5` | `[5, 2, 0, 2]` | `APPROVE`, `FALLBACK_TO_PROGRESSIVE`, `REJECT`, `FALLBACK_TO_PROGRESSIVE` |

Scenario D demonstrates the expected response to changing conditions: normal approval, cautious fallback after degradation, rejection during provider unavailability, and cautious recovery.

Run the simulation with:

```powershell
python -m simulation.run_simulation
```

## Load-Test Results

The load test performs allocation-only work against in-memory SQLite. It does not initiate real provider calls.

| Agent count | Processing time | Calls processed | Allocation success | Throughput |
|---:|---:|---:|---:|---:|
| 100 | `0.013s` | `100` | `100%` | `8,613 calls/s` |
| 1,000 | `0.038s` | `100` | `100%` | `3,112 calls/s` |
| 10,000 | `0.218s` | `100` | `100%` | `553 calls/s` |

The first scaling bottlenecks are repeated candidate scans, ordering by update time, and SQLite write-transaction serialization. The benchmark is intentionally lightweight and is not a sustained production throughput claim.

Run the load test with:

```powershell
python -m load_test.run_load_test
```

## Safety and Correctness Guarantees

- An available agent is reserved with `BEGIN IMMEDIATE` and a conditional update.
- An eligible borrower is reserved with the same database-level approach.
- Duplicate provider event IDs are persisted and ignored on retry.
- Lower-sequence and terminal-state-late events do not reopen calls.
- Terminal events release agent and borrower reservations appropriately.
- Stale reservations and interrupted setup calls are recovered by `RecoveryService`.
- Provider failures do not automatically cancel existing local calls.
- Provider retries are bounded to one attempt by default.
- Progressive and predictive call paths pass through Safety Controller checks.

## Accuracy and Limitations

The current system demonstrates explainable pacing behavior, not formally calibrated machine-learning accuracy. It does not report a validation-set error metric such as MAE or Brier score.

The dataset adapter is intentionally small and uses standard-library CSV parsing. It does not include feature versioning, a training pipeline, time-window calibration, or automated model selection. Those would be appropriate follow-up work if the system moved beyond a technical prototype.

## Reproduction

Install dependencies and run the tests:

```powershell
python -m pip install -r requirements.txt
python -m pytest tests/unit tests/integration tests/concurrency tests/failure -q
```

The latest verified suite result is:

```text
79 passed
```
