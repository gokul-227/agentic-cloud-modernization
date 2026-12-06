"""Test fixtures: a dedicated `acf_test` database migrated from scratch, and an HTTP client
against the real app (RLS enforced through the non-owner `acf_app` role)."""

from __future__ import annotations

import asyncio
import os
import subprocess
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import asyncpg
import pytest
from httpx import ASGITransport, AsyncClient


def _load_dev_env() -> None:
    """Read the gitignored repo-root .env.dev written by `make dev-env` (passwords never live in git)."""
    path = Path(__file__).resolve().parents[3] / ".env.dev"
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


_load_dev_env()
_OWNER_PW = os.environ["ACF_OWNER_DB_PASSWORD"]
APP_PW = os.environ["ACF_APP_DB_PASSWORD"]
OWNER_DSN = os.environ.get("ACF_TEST_OWNER_DSN", f"postgresql://acf_owner:{_OWNER_PW}@127.0.0.1:55450")
TEST_DB = os.environ.get("ACF_TEST_DB", "acf_test")
os.environ.update(
    {
        "ACF_ENVIRONMENT": "test",
        "ACF_AUTH_MODE": "dev",
        "ACF_DATABASE_URL": f"postgresql+asyncpg://acf_app:{APP_PW}@127.0.0.1:55450/{TEST_DB}",
        "ACF_MIGRATION_DATABASE_URL": OWNER_DSN.replace("postgresql://", "postgresql+asyncpg://") + f"/{TEST_DB}",
        "ACF_RATE_LIMIT_PER_MINUTE": "100000",
        "ACF_LOG_LEVEL": "WARNING",
        "ACF_OSV_ENABLED": "false",
        "ACF_DATA_DIR": str(Path(__file__).resolve().parents[1] / "var" / "test-data"),
    }
)
API_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session", autouse=True)
async def database() -> AsyncIterator[None]:
    conn = await asyncpg.connect(f"{OWNER_DSN}/postgres")
    await conn.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
    await conn.execute(f"CREATE DATABASE {TEST_DB}")
    await conn.close()
    subprocess.run(["alembic", "upgrade", "head"], cwd=API_DIR, check=True, env=os.environ.copy(), capture_output=True)
    yield
    from acf.db import dispose_engine

    await dispose_engine()


@pytest.fixture(autouse=True)
async def _isolate_background_work(monkeypatch) -> AsyncIterator[None]:  # type: ignore[no-untyped-def]
    """Background review runs and AI retries must not outlive the test that started them, and the
    process-wide gateway rate-limit state must not leak between tests. Retries default to no delay;
    a test that needs to observe the pending state sets its own delays."""
    from acf.domains.integrations import pr_review
    from acf.domains.review import ai, engine, gateway

    for name in ("CLOUD_RETRY_DELAYS", "NARRATIVE_RETRY_DELAYS", "REVIEW_RETRY_DELAYS"):
        monkeypatch.setattr(ai, name, (0.0, 0.0, 0.0))
    gateway.reset_rate_limits()
    yield
    await engine.cancel_background_tasks()
    pending = list(pr_review._tasks)
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
    pr_review._tasks.difference_update(pending)
    gateway.reset_rate_limits()


@pytest.fixture(scope="session")
async def app():  # type: ignore[no-untyped-def]
    from acf.main import create_app

    return create_app()


@pytest.fixture
async def client(app) -> AsyncIterator[AsyncClient]:  # type: ignore[no-untyped-def]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
async def owner_db() -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(f"{OWNER_DSN}/{TEST_DB}")
    yield conn
    await conn.close()


@pytest.fixture
async def app_db() -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(f"postgresql://acf_app:{APP_PW}@127.0.0.1:55450/{TEST_DB}")
    yield conn
    await conn.close()


class User:
    def __init__(self, client: AsyncClient, email: str, token: str) -> None:
        self.client, self.email, self.token = client, email, token
        self.org: str | None = None

    def h(self, org: str | None = None, **extra: str) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {self.token}", **extra}
        if org or self.org:
            headers["X-Organization-Id"] = org or self.org  # type: ignore[assignment]
        return headers

    async def create_org(self, name: str | None = None) -> str:
        r = await self.client.post(
            "/api/v1/organizations", json={"name": name or f"Org {uuid.uuid4().hex[:6]}"}, headers=self.h()
        )
        assert r.status_code == 201, r.text
        self.org = r.json()["id"]
        return self.org


@pytest.fixture
def make_user(client: AsyncClient):  # type: ignore[no-untyped-def]
    async def _make(prefix: str = "user") -> User:
        email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"
        r = await client.post("/api/v1/auth/dev-token", json={"email": email, "name": prefix.title()})
        assert r.status_code == 200, r.text
        return User(client, email, r.json()["access_token"])

    return _make
