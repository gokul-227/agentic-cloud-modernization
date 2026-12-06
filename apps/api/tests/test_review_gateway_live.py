"""Opt-in checks against the real model providers (Groq, Cloudflare Workers AI). Skipped unless
ACF_LIVE_AI=1 and provider credentials are in the environment, e.g.:

    ACF_LIVE_AI=1 infisical run --projectId <id> --env prod -- uv run pytest -s tests/test_review_gateway_live.py

ACF_LIVE_REPO may point at a local checkout to review (default: a small built-in sample). The full AI
sequence (summary/findings, cloud options, narrative) runs back to back, several times, which is what
triggered Groq 429s before calls were serialized."""

import os
import time
from pathlib import Path

import pytest
from pydantic import SecretStr

from acf.config import get_settings
from acf.domains.review import ai, cloud_map, gateway
from acf.domains.review.analyzers import architecture, inventory
from acf.domains.review.analyzers.base import load_zip
from tests.test_review_analyzers import SAMPLE, make_zip

pytestmark = pytest.mark.skipif(os.environ.get("ACF_LIVE_AI") != "1", reason="live AI provider test (opt-in)")


def _env(*names: str) -> str | None:
    return next((os.environ[n] for n in names if os.environ.get(n)), None)


def live_settings(only: str | None = None):
    groq = _env("ACF_GROQ_API_KEY", "GROQ_API_KEY")
    account = _env("ACF_CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_ACCOUNT_ID")
    token = _env("ACF_CLOUDFLARE_AI_TOKEN", "CLOUDFLARE_AI_TOKEN")
    return get_settings().model_copy(
        update={
            "groq_api_key": SecretStr(groq) if groq and only in (None, "groq") else None,
            "cloudflare_account_id": account if only in (None, "cloudflare") else None,
            "cloudflare_ai_token": SecretStr(token) if token and only in (None, "cloudflare") else None,
            "ollama_url": None,
        }
    )


def _snapshot():
    root = os.environ.get("ACF_LIVE_REPO")
    if not root:
        return load_zip(make_zip(SAMPLE))
    files = {}
    for p in Path(root).rglob("*"):
        rel = p.relative_to(root).as_posix()
        if p.is_file() and "/.git/" not in f"/{rel}" and p.stat().st_size < 200_000:
            files[rel] = p.read_text(errors="replace")
    return load_zip(make_zip(files))


async def _full_review(settings) -> dict:
    snap = _snapshot()
    profile = inventory.profile(snap)
    graph = architecture.extract(snap)
    profile["current_architecture"] = graph
    mapping = cloud_map.service_mapping(profile, snap)
    t = time.monotonic()
    findings, extra, model = await ai.review(settings, snap, [], profile, [], "growth", None, mapping)
    out = {"model": model, "summary": bool(extra.get("summary")), "cloud": "cloud_options" in extra}
    out["partial"] = extra.get("partial")
    if graph.get("nodes"):
        try:
            n = await ai.architecture_narrative(settings, graph, ai.allowed_clouds(profile))
            out["narrative"] = n["model"]
        except (gateway.NoModelAvailable, ai.InvalidNarrative) as exc:
            out["narrative"] = f"failed: {str(exc)[:120]}"
    out["seconds"] = round(time.monotonic() - t, 1)
    out["clouds_detected"] = profile["clouds_detected"]
    return out


async def test_live_sequential_reviews_do_not_lose_summary():
    gateway.reset_rate_limits()
    settings = live_settings()
    results = [await _full_review(settings) for _ in range(int(os.environ.get("ACF_LIVE_RUNS", "3")))]
    for r in results:
        print("live review:", r)
    assert all(r["summary"] for r in results)


@pytest.mark.parametrize("model", [None, gateway.CLOUDFLARE_FALLBACK_MODEL])
async def test_live_cloudflare_returns_valid_json(model):
    settings = live_settings("cloudflare")
    if model:
        settings = settings.model_copy(update={"cloudflare_model": model})
    r = await _full_review(settings)
    print("cloudflare", model or settings.cloudflare_model, r)
    assert r["summary"] and r["model"].startswith("cloudflare:")
