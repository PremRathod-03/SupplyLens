# ADR 009 — Immutable baseline replay with mutable operational projections

## Decision

The generator checksum remains the immutable Phase 1 manifest checksum. Current operational validation compares generated and stored rows only for immutable canonical tables; operationally mutable tables (shipments, receipts, ledger, snapshots, reservations, demand, supplier status, business events and synchronization metadata) are checked by SQL integrity rules and operational versioning.

## Rationale

Committed events must be allowed to change ETA, status, receipts and projections without making the original fixture appear corrupt. The independent generator checksum and immutable-table replay still detect accidental edits to master data and transaction definitions.

## Consequences

The manifest checksum never changes. Operational state is represented by `operational_state`, `phase2_events`, `phase2_outbox`, and projection synchronization metadata. Re-seeding is idempotent and does not overwrite existing state.
