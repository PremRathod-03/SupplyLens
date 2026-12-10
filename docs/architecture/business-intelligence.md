# Phase 2 business intelligence

Deterministic domain services calculate projections, supplier metrics, procurement values, invoice classifications, risk contributions, and sourcing candidates from canonical PostgreSQL rows. The services use the fixed business date from configuration and return explicit missing-data flags.

```mermaid
flowchart LR
  Clock[BusinessClock] --> Inventory[Inventory projection]
  PG[(Canonical PostgreSQL)] --> Inventory
  PG --> Supplier[Supplier metrics]
  PG --> Procurement[Procurement analytics]
  PG --> Match[Invoice matching]
  Inventory --> Risk[Explainable risk scoring]
  Supplier --> Risk
  Supplier --> Rank[Alternative supplier ranking]
  Risk --> API[Read-only intelligence APIs]
  Rank --> API
  Procurement --> API
```

Risk weights are 40 for projected stockout, 20 for a safety-stock breach without stockout, 25 for delayed or overdue supply, 20 for no active alternative, and 15 for poor OTIF with at least five completed observations. The total is capped at 100 and mapped to LOW, MEDIUM, HIGH, or CRITICAL.
