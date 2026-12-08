# SupplyLens AI

SupplyLens AI is an operational supply-chain and procurement platform for the fictional Arbor Furniture Distribution Pvt. Ltd. Phase 0 provides a local application shell, health API and database infrastructure. Business modules are labelled placeholders.

## Run locally

Install Git, uv, Node.js 24 with npm, Make and Docker with Compose. On macOS, Docker Desktop supplies Compose. Start Docker before starting the databases. uv selects Python 3.12 for the backend. A Python 3 interpreter runs the setup helpers.

```sh
make setup
make up
make migrate
make dev
```

Visit http://localhost:5173 for the application and http://127.0.0.1:8000/docs for OpenAPI. Setup creates private, randomized local database passwords in .env. Keep those passwords when reusing named volumes. Change ports in .env to resolve conflicts. Vite proxies /api to the backend.

| Command | Purpose |
|---|---|
| make test | Backend unit tests, frontend rendering and production build |
| make lint | Ruff, Mypy, ESLint and TypeScript |
| make integration | Verify both running databases and pgvector |
| make down | Stop containers and retain data |

On Windows use WSL or run the commands listed in the Makefile directly, using python in place of python3. Ctrl+C stops the development servers.

## Code map

Start with backend/app/main.py for request tracing, errors and health endpoints. Connections live in backend/app/db/connections.py. The React routes live in frontend/src/App.tsx. The status panel polls both health endpoints every 30 seconds.

The local stack uses FastAPI, Pydantic, SQLAlchemy, Alembic, PostgreSQL with pgvector, Neo4j Community, React, TypeScript, Vite, Tailwind and TanStack Query. PROJECT_SPEC.md records future integrations. PROJECT_STATUS.md records verification and outstanding work.
