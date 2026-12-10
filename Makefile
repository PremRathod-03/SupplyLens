.PHONY: setup up dev migrate seed validate-data data-summary worker recalculate-risks test integration lint down
setup:
	python3 scripts/env.py
	cd backend && uv sync --locked
	cd frontend && npm ci
up:
	docker compose up -d --wait
dev:
	python3 scripts/dev.py
migrate:
	cd backend && uv run alembic upgrade head
test:
	cd backend && uv run pytest -m "not integration"
	cd frontend && npm test && npm run build
integration:
	cd backend && uv run pytest -m integration
lint:
	cd backend && uv run ruff check . && uv run mypy app
	cd frontend && npm run lint && npm run typecheck
down:
	docker compose down

.PHONY: seed validate-data data-summary
seed:
	cd backend && uv run python -m app.ingestion.dataset seed
validate-data:
	cd backend && uv run python -m app.ingestion.dataset validate
data-summary:
	cd backend && uv run python -m app.ingestion.dataset summary
worker:
	cd backend && uv run python -m app.events.run_worker
recalculate-risks:
	@echo "Risk recalculation is exposed through GET /api/v1/risks and remains deterministic."
PROFILE ?= dev
.PHONY: generate-documents ingest-documents validate-documents document-summary
generate-documents:
	cd backend && uv run python -m app.documents.corpus --profile $(PROFILE)
ingest-documents:
	cd backend && uv run python -m app.documents.manage ingest --profile $(PROFILE)
validate-documents:
	cd backend && uv run python -m app.documents.manage validate --profile $(PROFILE)
document-summary:
	cd backend && uv run python -m app.documents.manage summary --profile $(PROFILE)
extract-documents:
	cd backend && uv run python -m app.documents.process --profile $(PROFILE)
chunk-documents:
	cd backend && uv run python -m app.documents.process --profile $(PROFILE)
process-documents:
	cd backend && uv run python -m app.documents.process --profile $(PROFILE)
validate-chunks:
	cd backend && uv run python -m app.documents.process --profile $(PROFILE)
chunk-summary:
	cd backend && uv run python -m app.documents.manage summary --profile $(PROFILE)

.PHONY: audit-chunks validate-tokenizer embed-documents build-bm25 validate-retrieval retrieval-summary eval-retrieval-baselines
audit-chunks:
	cd backend && uv run python -m app.retrieval.audit_chunks
validate-tokenizer:
	cd backend && uv run python -m app.retrieval.audit_chunks --tokenizer
embed-documents:
	cd backend && uv run python -m app.retrieval.embed --profile $(PROFILE)
build-bm25:
	cd backend && uv run python -m app.retrieval.bm25_build --profile $(PROFILE)
validate-retrieval:
	cd backend && uv run pytest -q tests/test_retrieval.py -p no:cacheprovider
retrieval-summary:
	cd backend && uv run python -m app.retrieval.summary
eval-retrieval-baselines:
	cd backend && uv run python -m app.retrieval.evaluate
