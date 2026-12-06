"""Model gateway resilience: Groq rate-limit pacing, lenient JSON, repair re-ask, provider fallback,
background retry of a failed summary call and the current-cloud hallucination guard. HTTP is mocked
with httpx.MockTransport; real-provider checks live in test_review_gateway_live.py (opt-in)."""

import asyncio
import json

import httpx
import pytest

from acf.config import get_settings
from acf.domains.review import ai, gateway
from acf.domains.review.analyzers.base import load_zip
from acf.domains.review.analyzers.inventory import profile
from acf.domains.review.gateway import NoModelAvailable
from acf.domains.review.models import AREAS
from tests.test_review_analyzers import make_zip


def settings_with(groq: bool = True, cloudflare: bool = True):
    from pydantic import SecretStr

    return get_settings().model_copy(
        update={
            "groq_api_key": SecretStr("test-only") if groq else None,
            "cloudflare_account_id": "acct" if cloudflare else None,
            "cloudflare_ai_token": SecretStr("test-only") if cloudflare else None,
            "ollama_url": None,
        }
    )


def _ok(content: str, headers: dict | None = None) -> httpx.Response:
    body = {"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}
    return httpx.Response(200, json=body, headers=headers or {})


@pytest.fixture
def transport(monkeypatch):
    """Route the gateway's AsyncClient through a handler list; records (host, model, body) per call."""
    state: dict = {"handler": None, "calls": []}
    real = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        state["calls"].append((request.url.host, body["model"], body))
        return state["handler"](request.url.host, body, len(state["calls"]))

    def factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(gateway.httpx, "AsyncClient", factory)
    gateway.reset_rate_limits()
    yield state
    gateway.reset_rate_limits()


def test_lenient_json_extraction():
    e = gateway.extract_json
    assert e('```json\n{"a": [1, 2,],}\n```') == {"a": [1, 2]}
    assert e('Sure: {"a": "line1\nline2", "b": "x" "c": 2} trailing') == {"a": "line1\nline2", "b": "x", "c": 2}
    assert e('{"t": [{"x": 1}{"x": 2}]}') == {"t": [{"x": 1}, {"x": 2}]}
    assert e('{"a": {"b": [1, 2') == {"a": {"b": [1, 2]}}  # truncated output is closed
    assert e('{"s": "he said \\"hi\\" {not a brace}"}') == {"s": 'he said "hi" {not a brace}'}
    with pytest.raises(ValueError, match="no JSON object"):
        e("no json here")


def test_parse_duration_and_bucket():
    assert gateway.parse_duration("1m26.4s") == pytest.approx(86.4)
    assert gateway.parse_duration("450ms") == pytest.approx(0.45)
    assert gateway.parse_duration("7") == 7.0 and gateway.parse_duration(None) is None
    b = gateway.TokenBucket(8000)
    assert b.wait_for(5000) == 0
    b.spend(5000)
    assert 14 < b.wait_for(5000) < 16  # 2000 missing tokens at 8000/min is about 15s
    b.observe(httpx.Headers({"x-ratelimit-limit-tokens": "8000", "x-ratelimit-remaining-tokens": "8000"}))
    assert b.wait_for(5000) == 0
    b.observe(httpx.Headers({"retry-after": "30"}))
    assert b.wait_for(10) > 25


async def test_groq_calls_are_serialized_and_json_mode_is_requested(transport):
    active = {"now": 0, "max": 0}

    def handler(host, body, n):
        return _ok(json.dumps({"ok": n}), {"x-ratelimit-limit-tokens": "8000", "x-ratelimit-remaining-tokens": "7900"})

    transport["handler"] = handler
    real_post = gateway._post

    async def tracked(*a, **k):
        active["now"] += 1
        active["max"] = max(active["max"], active["now"])
        await asyncio.sleep(0.02)
        try:
            return await real_post(*a, **k)
        finally:
            active["now"] -= 1

    gateway._post = tracked
    try:
        s = settings_with(cloudflare=False)
        results = await asyncio.gather(*(gateway.complete_json(s, "sys", "user", max_tokens=200) for _ in range(3)))
    finally:
        gateway._post = real_post
    assert active["max"] == 1  # never parallel against Groq
    assert all(m.startswith("groq:") for _, m in results)
    body = transport["calls"][0][2]
    assert body["response_format"] == {"type": "json_object"} and body["reasoning_effort"] == "low"


async def test_groq_429_short_reset_waits_inline(transport, monkeypatch):
    monkeypatch.setattr(gateway, "MAX_INLINE_WAIT", 5.0)

    def handler(host, body, n):
        if n == 1:
            return httpx.Response(429, json={"error": {"code": "rate_limit_exceeded"}}, headers={"retry-after": "0.2"})
        return _ok('{"ok": true}')

    transport["handler"] = handler
    data, model = await gateway.complete_json(settings_with(), "sys", "user", max_tokens=100)
    assert data == {"ok": True} and model.startswith("groq:")
    assert [h for h, _, _ in transport["calls"]] == ["api.groq.com", "api.groq.com"]


async def test_groq_429_long_reset_falls_through_and_repair_reask(transport):
    def handler(host, body, n):
        if host == "api.groq.com":
            return httpx.Response(
                429, json={"error": {"code": "rate_limit_exceeded"}}, headers={"x-ratelimit-reset-tokens": "1m5s"}
            )
        if len(body["messages"]) == 2:
            return _ok('{"a": "x" : broken')  # unrepairable: triggers one re-ask with the error
        assert "not valid JSON" in body["messages"][-1]["content"]
        return _ok('{"a": "fixed"}')

    transport["handler"] = handler
    data, model = await gateway.complete_json(settings_with(), "sys", "user", max_tokens=100)
    assert data == {"a": "fixed"} and model == "cloudflare:@cf/openai/gpt-oss-120b"
    # The next Groq call is skipped without a request: the bucket knows the reset is far away.
    n = len(transport["calls"])
    await gateway.complete_json(settings_with(), "sys", "user", max_tokens=100)
    assert all(h != "api.groq.com" for h, _, _ in transport["calls"][n:])


async def test_all_invalid_json_is_flagged_retryable(transport):
    transport["handler"] = lambda host, body, n: (
        httpx.Response(429, headers={"retry-after": "90"}) if host == "api.groq.com" else _ok("no json at all")
    )
    with pytest.raises(NoModelAvailable) as exc:
        await gateway.complete_json(settings_with(), "sys", "user", max_tokens=100)
    assert exc.value.rate_limited and exc.value.invalid_output and ai.retryable(exc.value)
    models = [m for h, m, _ in transport["calls"] if h != "api.groq.com"]
    assert gateway.CLOUDFLARE_FALLBACK_MODEL in models  # second, smaller Workers AI model was tried
    assert not ai.retryable(NoModelAvailable("cloudflare: HTTP 401 unauthorized"))


def test_cloud_detection_is_evidence_based():
    workflow = "steps:\n  - run: sudo apt-get -qq remove -y --fix-missing 'azure-.*' 'google-.*'\n"
    snap = load_zip(make_zip({".github/workflows/pre-commit.yml": workflow, "main.tf": 'resource "aws_vpc" "x" {}'}))
    assert profile(snap)["clouds_detected"] == ["aws"]
    snap = load_zip(make_zip({"requirements.txt": "azure-identity==1.0\nflask\n", "app.py": "x = 1\n"}))
    assert profile(snap)["clouds_detected"] == ["azure"]


def test_guard_clouds_drops_unsupported_current_use_claims():
    allowed = ai.allowed_clouds({"clouds_detected": ["aws"]})
    text = "The service runs on AWS ECS. It is also deployed on Azure App Service. Azure could be an option later."
    assert ai.guard_clouds(text, allowed) == "The service runs on AWS ECS. Azure could be an option later."
    assert "Azure" in ai.guard_clouds("It is deployed on Azure.", ai.allowed_clouds({}, "azure"))


async def test_review_output_is_guarded(monkeypatch):
    first = {
        "summary": "A VPC module deployed on Azure and AWS. It creates subnets.",
        "product_understanding": "Terraform module.",
        "findings": [
            {"area": "cloud", "severity": "low", "title": "Uses Azure Front Door", "description": "x"},
            {
                "area": "cloud",
                "severity": "low",
                "title": "Tag subnets",
                "description": "Subnets lack tags. The module is hosted on GCP too.",
            },
        ],
    }

    async def fake(settings, system, user, *, max_tokens=6000):
        if "THREE" in system:
            raise NoModelAvailable("cloudflare: invalid JSON: Expecting ',' delimiter", invalid_output=True)
        return first, "groq:test"

    monkeypatch.setattr(ai, "complete_json", fake)
    findings, extra, _ = await ai.review(
        get_settings(), None, [("PRD", "x")], {"clouds_detected": ["aws"]}, [], "idea", None
    )
    assert extra["summary"] == "It creates subnets."
    assert [f.title for f in findings] == ["Tag subnets"] and findings[0].description == "Subnets lack tags."
    assert "cloud_retry" in extra  # invalid JSON on the cloud call is retried in the background


async def test_failed_summary_call_is_retried_in_background(client, make_user, monkeypatch):
    from acf.domains.review import engine
    from tests.test_review_multicloud import GOOD
    from tests.test_reviews_api import setup_project, wait_review

    state = {"first_calls": 0}

    async def fake(settings, system, user, *, max_tokens=6000):
        if "THREE" in system:
            return GOOD, "groq:test"
        state["first_calls"] += 1
        if state["first_calls"] == 1:
            raise NoModelAvailable("groq: HTTP 429 rate_limit_exceeded", rate_limited=True)
        return {"summary": "A shop for things.", "findings": []}, "groq:test"

    monkeypatch.setattr(ai, "complete_json", fake)
    monkeypatch.setattr(engine, "providers", lambda s: ["groq"])
    monkeypatch.setattr(ai, "REVIEW_RETRY_DELAYS", (0.2, 0.2, 0.2))
    monkeypatch.setattr(ai, "CLOUD_RETRY_DELAYS", (0.2, 0.2, 0.2))
    u = await make_user("aisumretry")
    pid = await setup_project(u)
    src = await client.post(
        f"/api/v1/projects/{pid}/sources/requirements",
        headers=u.h(),
        json={"name": "Spec", "content": "Users can sign up, log in and buy products from the shop."},
    )
    assert src.status_code == 201, src.text
    rv = (await client.post(f"/api/v1/projects/{pid}/reviews", json={}, headers=u.h())).json()
    rv = await wait_review(u, rv["id"])
    cov = rv["coverage"]["ai"]
    assert rv["status"] == "completed" and rv["summary"] is None and cov["used"] is False
    assert cov["review_retry"]["pending"] is True and cov["review_retry"]["next_attempt_at"]
    assert "cloud_retry" not in cov  # the review_retry itself is found by the startup resume lookup

    for _ in range(60):
        await asyncio.sleep(0.1)
        rv = (await client.get(f"/api/v1/reviews/{rv['id']}", headers=u.h())).json()
        if not rv["coverage"]["ai"]["review_retry"]["pending"]:
            break
    cov = rv["coverage"]["ai"]
    assert cov["review_retry"]["succeeded"] is True and cov["review_retry"]["attempts"] == 1
    assert rv["summary"] == "A shop for things." and cov["used"] is True
    assert cov["cloud_retry"]["pending"] is False
    assert rv["profile"]["ai"]["recommended_cloud"] is None  # requirements without cloud signals: no single pick
    # A requirements document is real feature analysis (features scored); with no substantive AI finding on
    # architecture, that area stays "not analysed" (null, not 100).
    assert "requirements" not in rv["coverage"]["not_analysed"] and "features" not in rv["coverage"]["not_analysed"]
    assert rv["scores"]["features"] is not None and rv["scores"]["architecture"] is None
    assert rv["coverage"]["score_coverage"]["analysed"] == len(AREAS) - len(rv["coverage"]["not_analysed"])


async def test_pending_summary_retry_is_resumed_on_startup(client, make_user, monkeypatch):
    import uuid

    from acf.domains.review import engine
    from tests.test_review_multicloud import GOOD
    from tests.test_reviews_api import setup_project, wait_review

    state = {"first_calls": 0}

    async def fake(settings, system, user, *, max_tokens=6000):
        if "THREE" in system:
            return GOOD, "groq:test"
        state["first_calls"] += 1
        if state["first_calls"] == 1:
            raise NoModelAvailable("groq: HTTP 429 rate_limit_exceeded", rate_limited=True)
        return {"summary": "Resumed summary.", "findings": []}, "groq:test"

    async def no_retry(*args, **kwargs):  # the "restart" interrupts the in-process retry
        return None

    monkeypatch.setattr(ai, "complete_json", fake)
    monkeypatch.setattr(engine, "providers", lambda s: ["groq"])
    real_retry = engine.retry_ai_review
    monkeypatch.setattr(engine, "retry_ai_review", no_retry)
    u = await make_user("aisumresume")
    pid = await setup_project(u)
    src = await client.post(
        f"/api/v1/projects/{pid}/sources/requirements",
        headers=u.h(),
        json={"name": "Spec", "content": "Users can sign up, log in and buy products from the shop."},
    )
    assert src.status_code == 201, src.text
    rv = (await client.post(f"/api/v1/projects/{pid}/reviews", json={}, headers=u.h())).json()
    rv = await wait_review(u, rv["id"])
    cov = rv["coverage"]["ai"]
    assert cov["review_retry"]["pending"] is True and "cloud_retry" not in cov
    review_id, org_id = uuid.UUID(rv["id"]), uuid.UUID(u.org)
    await engine._update_retry(org_id, review_id, "review_retry", {"pending": True, "attempts": 1, "max_attempts": 3})

    monkeypatch.setattr(engine, "retry_ai_review", real_retry)
    assert await engine.resume_cloud_retries() >= 1
    for _ in range(60):
        await asyncio.sleep(0.1)
        rv = (await client.get(f"/api/v1/reviews/{rv['id']}", headers=u.h())).json()
        if not rv["coverage"]["ai"]["review_retry"]["pending"]:
            break
    cov = rv["coverage"]["ai"]
    assert cov["review_retry"]["succeeded"] is True and cov["review_retry"]["attempts"] == 2
    assert rv["summary"] == "Resumed summary." and cov["used"] is True

    # Exhausted retries are settled rather than left pending forever.
    await engine._update_retry(org_id, review_id, "review_retry", {"pending": True, "attempts": 3, "max_attempts": 3})
    await engine.resume_cloud_retries()
    rv = (await client.get(f"/api/v1/reviews/{rv['id']}", headers=u.h())).json()
    assert rv["coverage"]["ai"]["review_retry"]["pending"] is False
