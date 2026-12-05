.PHONY: dev-up dev-down api web test ci
dev-up: ; docker compose -f infra/compose/compose.dev.yml up -d && cd apps/api && uv run alembic upgrade head
dev-down: ; docker compose -f infra/compose/compose.dev.yml down
api: ; cd apps/api && uv run uvicorn acf.main:app --reload --host 127.0.0.1 --port 8000
web: ; cd apps/web && npm run dev
test: ; cd apps/api && uv run pytest -q -p no:logging && cd ../web && npm test
ci:
	cd apps/api && uv run ruff check src tests && uv run ruff format --check src tests && uv run pytest -q -p no:logging
	cd apps/web && npm run lint && npm run typecheck && npm test && npm run build
