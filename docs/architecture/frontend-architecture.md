# Phase 3 frontend architecture

SupplyLens AI uses a small React shell with route-level workspaces. React Query owns server state and keeps API reads cacheable and cancellable; local component state owns filters, pagination, selected records, and hypothetical simulator inputs.

```mermaid
flowchart LR
  Browser --> Shell[App shell and route navigation]
  Shell --> Workspaces[Control tower, records, procurement, invoice, inventory, risk]
  Workspaces --> Query[React Query]
  Query --> API[FastAPI /api/v1]
  API --> DB[(PostgreSQL projections and canonical data)]
  Workspaces --> Planned[Documents, Copilot, Evaluation Lab labels]
```

All business screens render explicit loading, empty, retry/error, and data states. Cross-module links preserve identifiers in route query parameters so a supplier detail can open filtered procurement records and risk can open inventory context.
