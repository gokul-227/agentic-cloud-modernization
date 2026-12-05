.PHONY: dev-env dev-up dev-down api web test ci
# Writes a gitignored .env.dev with random local passwords (once). Nothing secret is committed.
dev-env:
	@test -f .env.dev || { o=$$(openssl rand -hex 16); a=$$(openssl rand -hex 16); printf 'ACF_OWNER_DB_PASSWORD=%s\nACF_APP_DB_PASSWORD=%s\nACF_DATABASE_URL=postgresql+asyncpg://acf_app:%s@127.0.0.1:55450/acf\nACF_MIGRATION_DATABASE_URL=postgresql+asyncpg://acf_owner:%s@127.0.0.1:55450/acf\n' $$o $$a $$a $$o > .env.dev; chmod 600 .env.dev; echo wrote .env.dev; }
dev-up: dev-env
	docker compose --env-file .env.dev -f infra/compose/compose.dev.yml up -d && cd apps/api && set -a && . ../../.env.dev && set +a && uv run alembic upgrade head
dev-down: ; docker compose --env-file .env.dev -f infra/compose/compose.dev.yml down
api: ; cd apps/api && uv run uvicorn acf.main:app --reload --host 127.0.0.1 --port 8000
web: ; cd apps/web && npm run dev
test: ; cd apps/api && uv run pytest -q -p no:logging && cd ../web && npm test
ci:
	cd apps/api && uv run ruff check src tests && uv run ruff format --check src tests && uv run pytest -q -p no:logging
	cd apps/web && npm run lint && npm run typecheck && npm test && npm run build
