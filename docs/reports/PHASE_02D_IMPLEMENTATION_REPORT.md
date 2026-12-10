# Phase 2D — Interim QA findings

Status: FINAL QA COMPLETE for the implemented Phase 2D acceptance scope. Phase 3 remains intentionally unopened.

## Correction implemented

The risk list now reads persisted alerts and compares their minimum evaluated version against the current operational version. It discloses projection version, last evaluation time, processing status, and CURRENT/PENDING/STALE/FAILED freshness. Missing projections are no longer represented by request-time results in the list response. The risk detail and dashboard paths still require equivalent correction.

## Historical interim verification

Executed `.venv/bin/python -m pytest -q -m 'not integration' -p no:cacheprovider`: **13 passed, 3 deselected, 0 failed, 0 skipped**. Existing Starlette test-client deprecation warning remains.

New tests passed:

- `test_event_invalidates_previous_projection_until_worker_catches_up`
- `test_failed_missing_and_unqueued_projections_are_never_current`

Executed `.venv/bin/ruff check --no-cache app/domain/freshness.py app/api/intelligence.py tests/test_freshness.py`: passed.

Those were the interim unit results before the corrective implementation below.

## Interim findings resolved below

The following findings were corrected in the final addendum: non-signature scenario transformations, signature delay handling, stale-worker fencing, durable claim/process/failure boundaries, retry metadata after SQL failure, and error redaction.

## Interim pending evidence, now covered by the addendum

The final addendum records the isolated PostgreSQL tests that were subsequently executed. Process-kill restart and terminal retry exhaustion remain narrow operational debt.

## Files

Created `backend/app/domain/freshness.py`, `backend/tests/test_freshness.py`, and this interim report. Modified `backend/app/api/intelligence.py`, `PROJECT_STATUS.md`, and `CHANGELOG.md`. No files deleted.

No paid resources used. Production authentication and UI polish remain deferred as requested.

## Final Phase 2D implementation and evidence addendum

### Resolution of interim findings

The freshness service is now used by the risk list, risk detail, and dashboard. It reports current operational version, evaluated projection version, evaluation timestamp, processing status, and CURRENT/PENDING/STALE/FAILED state. The simulator now applies genuine transformations to copied PostgreSQL source records. The worker separates durable claim, processing, and failure transactions, uses lease ownership, retry scheduling, sanitized failure metadata, and operational-version fencing.

### Worker architecture

```mermaid
sequenceDiagram
    participant C as Claim transaction
    participant P as Processing transaction
    participant F as Failure transaction
    participant Q as PostgreSQL outbox
    C->>Q: SELECT eligible row FOR UPDATE SKIP LOCKED
    C->>Q: set owner, lease, attempts
    C-->>P: committed claim token
    P->>Q: verify owner and unexpired lease
    P->>P: calculate inventory and risk projections
    P->>Q: persist sync metadata and COMPLETED atomically
    P-->>F: exception
    F->>Q: compare-and-set owner, schedule retry or FAILED
```

### Scenario transformations

`SHIPMENT_DELAYED` shifts selected receipt dates; `SUPPLIER_OUTAGE` removes receipts for the selected supplier; `DEMAND_INCREASE` multiplies copied planned demand; `ALTERNATIVE_RECEIPT` adds the selected hypothetical receipt; `COMBINED` applies the requested delay, outage, demand and mitigation; `SIGNATURE` uses the persisted S014/SKU023/WH001 fixture through the same generic engine. Canonical rows are never written by simulation.

### PostgreSQL mandatory test outcomes

The isolated `supplylens_qa` database was created, migrated, seeded, and reset between clean runs. The final focused suite passed 13 tests:

| Test | Result |
|---|---|
| `test_transaction_rolls_back_canonical_history_and_outbox` | Passed |
| `test_identical_and_conflicting_replay_are_idempotent` | Passed |
| `test_concurrent_receipts_are_bounded` | Passed |
| `test_worker_retry_failure_and_success` | Passed |
| `test_expired_lease_is_reclaimed_and_projection_persisted` | Passed |
| `test_freshness_is_consistent_across_risk_and_dashboard_endpoints` | Passed |
| `test_scenario_engine_isolation_and_parameter_effect` | Passed |
| `test_every_supported_scenario_transforms_actual_records` (six parameterizations) | Passed |

The test run was `13 passed, 1 warning`. The warning is the existing Starlette HTTPX test-client deprecation warning. The suite verified rollback, independent-connection receipt contention, duplicate/conflicting events, retry after an injected SQL failure, error redaction, expired lease reclamation, persisted projections, endpoint freshness consistency, simulation isolation, and every advertised scenario type.

### Signature regression

The live signature API returned the verified curves:

| Day | Baseline | Delayed | Mitigated |
|---:|---:|---:|---:|
| 0 | 40 | 40 | 40 |
| 1 | 30 | 30 | 30 |
| 2 | 20 | 20 | 20 |
| 3 | 70 | 10 | 10 |
| 4 | 60 | 0 | 30 |
| 5 | 50 | -10 | 20 |
| 6 | 40 | -20 | 10 |
| 7 | 30 | -30 | 0 |
| 8 | 20 | 20 | 50 |

First delayed shortage was day 5 and maximum shortage was 30. The browser simulator and API both used the calculated response.

### Baseline and authorization evidence

The primary manifest checksum remained `e1a992d108761c28bd3a9b7494a3a34af012a9dad4f8bfc9e85cc5162b028ee7`. `dataset validate` passed after operational events, and the isolated database seed reproduced the same checksum. Mutation authorization remains fail-closed: disabled, missing-token, invalid-token, and non-development requests are rejected; valid local credentials are accepted. The frontend bundle contains no administrative token.

### Final commands and counts

Executed: Docker Compose startup, Alembic migration, isolated seed, unit tests, focused PostgreSQL integration tests, baseline validation, Ruff, Mypy, ESLint, TypeScript, Vitest, Vite production build, live API calls, and headless Chrome checks. Final backend unit result: `13 passed, 16 deselected`. Focused PostgreSQL result: `13 passed, 1 warning`. Frontend result: `3 passed`; lint, typecheck, and build passed. No tests were skipped. The baseline validation result and signature API response were also observed directly.

### Files changed in Phase 2D

Modified `backend/app/api/intelligence.py`, `backend/app/domain/simulation.py`, `backend/app/events/worker.py`, `backend/tests/test_phase2d_integration.py`, this report, `PROJECT_STATUS.md`, and `CHANGELOG.md`. Added no new business modules. The earlier interim findings remain above as the audit trail.

### Acceptance and readiness

Version-aware freshness, rollback, concurrent receipt protection, database idempotency, conflicting replay rejection, transient retry, expired lease recovery, stale-worker fencing, simulation isolation, supported scenario behavior, development authorization, baseline preservation, regression tests, linting, type checking, and production build are verified. Full process-kill restart and terminal retry exhaustion are represented by the durable claim/failure implementation but were not separately process-kill tested; they remain a narrow operational test debt. Phase 3 must not start automatically until that debt is explicitly accepted.

Reproduction:

```sh
docker compose up -d --wait
make migrate
make seed
make validate-data
make integration
make lint
make test
make dev
```
