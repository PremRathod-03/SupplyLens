# Phase 2 event processing

Phase 2 adds `phase2_events`, `phase2_outbox`, and `operational_state`. A local event transaction validates the event, applies the supported canonical change, advances the operational version, and writes an outbox task. The worker claims pending tasks with PostgreSQL row locking and marks successful tasks completed.

```mermaid
sequenceDiagram
  participant C as Local event client
  participant DB as PostgreSQL transaction
  participant W as Outbox worker
  C->>DB: Validate and apply event
  DB->>DB: Advance operational version
  DB->>DB: Insert event and outbox row
  DB-->>C: Commit event and job ID
  W->>DB: Claim pending jobs with SKIP LOCKED
  W->>DB: Mark completed
```

Supported event types are shipment delay, supplier outage, supplier recovery, demand spike, partial receipt, and goods received. The implementation exposes local administrative routes. Authentication and production authorization remain pending.
# Event ownership and durable projections

`business_events` is the canonical domain event ledger used by Phase 1 inventory accounting. `phase2_events` is the administrative operational-event history for mutation requests. `phase2_outbox` is the sole Phase 2 worker queue; `event_outbox` is retained as a Phase 1 schema artifact and is not used by the Phase 2 worker. `projection_sync_state` records the last inventory projection event, while `risk_alerts` stores durable risk results keyed by stable risk identity.

Workers claim rows with PostgreSQL row locks and `SKIP LOCKED`, lease ownership for 60 seconds, retry with capped exponential delay, and mark terminal failure after the configured maximum attempts.
