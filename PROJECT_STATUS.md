# Phase 0 — Engineering foundation

Implemented the backend and frontend shells, local database infrastructure, migration scaffold, environment setup, tooling, CI workflow and architecture records.

## Local verification

On Apple Silicon macOS, uv selected Python 3.12.13 alongside system Python 3.14.4. Node 24.22.1, npm 11.19.1, Git 2.54.0, Docker 29.4.1 and Compose 5.1.3 were available.

Five backend unit tests and one database integration test passed. The integration test checked readiness against PostgreSQL and Neo4j and confirmed the vector extension. Both containers passed their Compose health checks and Alembic upgraded to head. Ruff and Mypy passed. ESLint, TypeScript, the production build and one frontend rendering test passed.

Starlette reported a deprecation warning for its HTTPX test client. Revisit the test transport during the next dependency refresh. GitHub-hosted CI execution remains unverified.

## Next milestone

Define the canonical ERP schema and seeded dataset manifest. Business modules, projections, simulations, retrieval, evaluation and Azure deployment remain planned. Dataset distributions, disruption scenarios and cloud hosting require future design decisions.
