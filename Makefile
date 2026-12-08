.PHONY: setup up dev migrate test integration lint down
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
