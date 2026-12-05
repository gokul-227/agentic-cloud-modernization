"""Multi-cloud options: deterministic service mapping and AI output validation (gateway mocked)."""

import pytest

from acf.config import get_settings
from acf.domains.review import ai, cloud_map
from acf.domains.review.analyzers.base import load_zip
from acf.domains.review.analyzers.inventory import profile
from acf.domains.review.gateway import NoModelAvailable
from tests.test_review_analyzers import make_zip


def _option(name: str, level: str = "similar") -> dict:
    return {
        "overview": f"{name} overview.",
        "components": [{"name": "API", "service": f"{name} containers", "why": "managed"}, {"name": "bad"}],
        "migration_steps": ["Containerise", "Move data"],
        "strengths": ["Mature managed PostgreSQL"],
        "trade_offs": ["Learning curve"],
        "relative_cost": {"level": level, "reasoning": "Comparable managed services. It costs $120 per month."},
    }


GOOD = {
    "cloud_options": {"aws": _option("AWS", "lower"), "azure": _option("Azure"), "gcp": _option("GCP", "bogus")},
    "recommended_cloud": "gcp",
    "recommendation_reason": "Cloud Run fits a single container. Saves 30% overall.",
}


def test_mapping_from_detected_stack():
    snap = load_zip(
        make_zip(
            {
                "package.json": '{"dependencies": {"next": "15", "react": "19", '
                '"pg": "8", "ioredis": "5", "bullmq": "5"}}',
                "Dockerfile": "FROM node:22\n",
                ".github/workflows/ci.yml": "on: push\n",
            }
        )
    )
    rows = cloud_map.service_mapping(profile(snap), snap)
    by = {r["key"]: r for r in rows}
    assert by["PostgreSQL"]["aws"].startswith("Amazon RDS for PostgreSQL")
    assert by["PostgreSQL"]["azure"] == "Azure Database for PostgreSQL Flexible Server"
    assert by["PostgreSQL"]["gcp"].startswith("Cloud SQL for PostgreSQL")
    assert by["Redis"]["basis"] == "detected" and by["queue"]["basis"] == "detected"
    assert by["containers"]["gcp"] == "Cloud Run" and by["containers"]["basis"] == "detected"
    assert by["cdn"]["basis"] == "detected" and by["ci"]["basis"] == "detected"
    assert "kubernetes" not in by and "MongoDB" not in by
    assert {"object_storage", "secrets", "observability"} <= set(by)
    assert all(r["aws"] and r["azure"] and r["gcp"] for r in rows)


def test_mapping_baseline_without_code():
    rows = cloud_map.service_mapping({}, None)
    keys = [r["key"] for r in rows]
    assert keys == ["containers", "object_storage", "secrets", "observability", "ci"]
    assert all(r["basis"] == "baseline" for r in rows)
    kube = cloud_map.service_mapping({"has_kubernetes": True}, None)
    assert next(r["key"] for r in kube) == "kubernetes" and "containers" not in {r["key"] for r in kube}
    assert "AWS=Amazon S3" in cloud_map.mapping_digest(rows)


def test_validate_normalises_and_strips_prices():
    out = ai.validate_cloud_options(GOOD, "azure")
    opts = out["cloud_options"]
    assert set(opts) == {"aws", "azure", "gcp"}
    assert opts["aws"]["relative_cost"] == {"level": "lower", "reasoning": "Comparable managed services."}
    assert opts["gcp"]["relative_cost"]["level"] is None  # invalid level is not guessed
    assert len(opts["aws"]["components"]) == 1  # component without a service dropped
    assert out["recommended_cloud"] == "gcp"
    assert out["recommendation_reason"] == "Cloud Run fits a single container."
    # Backward compatibility: target_architecture is the customer's preferred cloud's option.
    assert out["target_architecture"]["cloud"] == "Azure" and out["target_architecture"]["overview"]


def test_validate_undecided_uses_recommendation_and_rejects_incomplete():
    assert ai.validate_cloud_options(GOOD, None)["target_architecture"]["cloud"] == "Google Cloud"
    missing = {**GOOD, "cloud_options": {"aws": _option("AWS"), "azure": _option("Azure")}}
    with pytest.raises(ai.InvalidCloudOptions):
        ai.validate_cloud_options(missing, "aws")
    with pytest.raises(ai.InvalidCloudOptions):
        ai.validate_cloud_options({**GOOD, "recommended_cloud": "oracle"}, None)
    assert ai.validate_cloud_options({**GOOD, "recommended_cloud": "x"}, "aws")["recommended_cloud"] == "aws"
    string_cost = {
        **GOOD,
        "cloud_options": {**GOOD["cloud_options"], "aws": {**_option("AWS"), "relative_cost": "Higher"}},
    }
    assert ai.validate_cloud_options(string_cost, None)["cloud_options"]["aws"]["relative_cost"]["level"] == "higher"


FIRST = {"summary": "A shop.", "findings": [], "feature_suggestions": [], "requirements_refined": ["R1"]}


async def test_review_two_calls(monkeypatch):
    calls = []

    async def fake(settings, system, user, *, max_tokens=6000):
        calls.append((system, user, max_tokens))
        return (FIRST if len(calls) == 1 else GOOD), "groq:test"

    monkeypatch.setattr(ai, "complete_json", fake)
    rows = cloud_map.service_mapping({"datastores": ["PostgreSQL"]}, None)
    _, extra, model = await ai.review(get_settings(), None, [("PRD", "Sell things")], {}, [], "early", None, rows)
    assert model == "groq:test" and len(calls) == 2
    assert "ALL\nTHREE clouds" in calls[1][0] and "Azure Database for PostgreSQL" in calls[1][1]
    assert "A shop." in calls[1][1]  # second call grounded on the first call's summary
    assert all(len(u) <= 6000 for _, u, _ in calls[1:]) and calls[0][2] + calls[1][2] <= 6000
    assert extra["recommended_cloud"] == "gcp" and "partial" not in extra
    assert extra["target_architecture"]["cloud"] == "Google Cloud"


async def test_review_partial_when_cloud_call_fails(monkeypatch):
    n = {"calls": 0}

    async def fake(settings, system, user, *, max_tokens=6000):
        n["calls"] += 1
        if n["calls"] == 1:
            return FIRST, "groq:test"
        raise NoModelAvailable("groq: HTTP 429 rate_limit_exceeded")

    monkeypatch.setattr(ai, "complete_json", fake)
    monkeypatch.setattr(ai, "CLOUD_RETRY_DELAY", 0)
    _, extra, _ = await ai.review(get_settings(), None, [("PRD", "x")], {}, [], "idea", "aws", [])
    assert n["calls"] == 3  # rate limited: one retry, then reported as partial
    assert extra["summary"] == "A shop." and "cloud_options" not in extra
    assert "429" in extra["partial"]

    async def garbage(settings, system, user, *, max_tokens=6000):
        return ({"cloud_options": {}} if "THREE" in system else FIRST), "groq:test"

    monkeypatch.setattr(ai, "complete_json", garbage)
    _, extra, _ = await ai.review(get_settings(), None, [("PRD", "x")], {}, [], "idea", "aws", [])
    assert extra["partial"].startswith("cloud options unavailable") and "target_architecture" not in extra
