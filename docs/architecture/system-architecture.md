# System architecture

## Platform overview
The shell, health API, canonical PostgreSQL dataset and read-only business views are operational. Analytics and AI retrieval are planned.

```mermaid
flowchart LR
  UI[React shell] --> API[FastAPI modular monolith]
  API --> PG[(PostgreSQL)]
  API --> G[(Neo4j)]
  API -. planned .-> Domain[Deterministic business services]
  API -. planned .-> AI[Read-only retrieval and generation]
```

## Planned ingestion
```mermaid
flowchart LR
  ERP[Seeded ERP events] --> V[Validate and version]
  Docs[Untrusted documents] --> V
  V --> P[(Canonical PostgreSQL)]
  P --> S[Projection sync metadata]
  S --> Graph[Neo4j]
  S --> Index[Hybrid search index]
```

## Planned adaptive retrieval
```mermaid
flowchart TD
  Q[Question] --> R[Adaptive router]
  R --> O[Dependency-aware orchestrator]
  O --> SQL[Read-only SQL]
  O --> G[Graph traversal]
  O --> H[BM25 and vector retrieval]
  SQL & G & H --> F[Evidence fusion]
  F --> C{Sufficient evidence?}
  C -->|Corrective retrieval| O
  C -->|Yes| L[Provider-based generation]
  L --> N[Citation and numerical verification]
```

## Local development
```mermaid
flowchart LR
  Browser --> Vite -->|API proxy| FastAPI
  FastAPI -->|SQLAlchemy| PostgreSQL
  FastAPI -->|Bolt| Neo4j
  PostgreSQL --> PGVolume
  Neo4j --> GraphVolume
```

## Planned Azure deployment
```mermaid
flowchart LR
  User --> ACA[Azure Container Apps]
  Blob[Azure Blob Storage] --> DI[Document Intelligence]
  DI --> Search[Azure AI Search]
  ACA --> Search
  ACA --> Foundry[Microsoft Foundry]
  ACA --> Insights[Application Insights]
  ACA --> PG[(PostgreSQL)]
  ACA --> Graph[(Neo4j)]
```

Bicep provisioning and cloud hosting choices remain future work subject to budget approval.
