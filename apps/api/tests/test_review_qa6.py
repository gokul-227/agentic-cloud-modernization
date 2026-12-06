"""QA round 6: cloud-neutral AI target when the recommendation is undecided, the target table as the
source of truth for narrative strategies, no cloud subsets in undecided AI text, per-stage AI models."""

from __future__ import annotations

from types import SimpleNamespace

from acf.config import get_settings
from acf.domains.review import ai
from acf.domains.review.postprocess import enforce_target_cloud, neutralise_cloud_subset
from tests.test_review_multicloud import GOOD

UNDECIDED = {"recommended": None, "undecided": True, "reason": "No strong preference.", "costs": {}, "signals": {}}
MAPPING = [
    {
        "capability": "PostgreSQL database",
        "basis": "detected",
        "aws": "Amazon RDS",
        "azure": "Azure Database",
        "gcp": "Cloud SQL",
    },
    {
        "capability": "Redis cache",
        "basis": "detected",
        "aws": "ElastiCache",
        "azure": "Azure Cache for Redis",
        "gcp": "Memorystore",
    },
]


def test_undecided_target_is_cloud_neutral():
    out = ai.validate_cloud_options(GOOD, None, UNDECIDED)
    assert out["recommended_cloud"] is None and out["undecided"]
    ta = out["target_architecture"]
    assert ta["cloud"] == "cloud-neutral" and ta["neutral"] is True
    for c in ta["components"]:
        assert set(c["per_cloud"]) == {"aws", "azure", "gcp"}
    # With the deterministic cloud_map rows: generic service categories, per-cloud services from the map.
    ta = enforce_target_cloud(out, MAPPING)["target_architecture"]
    assert [c["service"] for c in ta["components"]] == ["PostgreSQL database", "Redis cache"]
    assert ta["components"][0]["per_cloud"] == {"aws": "Amazon RDS", "azure": "Azure Database", "gcp": "Cloud SQL"}
    for word in ("AWS", "Azure", "Google"):
        assert word not in ta["overview"].replace("AWS, Azure and Google Cloud", "")


def test_decided_target_equals_recommended_cloud():
    det = {**UNDECIDED, "recommended": "aws", "undecided": False}
    out = ai.validate_cloud_options(GOOD, "azure", det)
    assert out["recommended_cloud"] == "aws" and out["target_architecture"]["cloud"] == "AWS"
    out["target_architecture"]["cloud"] = "Azure"  # a stale/AI-picked target is replaced
    assert enforce_target_cloud(out)["target_architecture"]["cloud"] == "AWS"


def test_cloud_subset_neutralised():
    assert neutralise_cloud_subset("Use Terraform for AWS/GCP resources.") == (
        "Use Terraform for your chosen cloud resources."
    )
    assert neutralise_cloud_subset("Deploy on AWS or GCP.") == "Deploy on your chosen cloud."
    assert neutralise_cloud_subset("Azure and Google Cloud both work.") == "your chosen cloud both work."
    full = "Any of AWS, Azure or GCP fits."
    assert neutralise_cloud_subset(full) == full
    assert neutralise_cloud_subset("Runs on AWS today.") == "Runs on AWS today."


async def test_undecided_review_text_and_models(monkeypatch):
    first = {
        "summary": "A shop. Host it on AWS or GCP.",
        "product_understanding": "x",
        "feature_suggestions": [{"title": "Introduce IaC (Terraform) for AWS/GCP resources", "kind": "enhance"}],
        "findings": [],
    }

    async def fake(settings, system, user, *, max_tokens=6000):
        if "THREE" in system:
            return GOOD, "cloudflare:fallback"
        return first, "groq:main"

    monkeypatch.setattr(ai, "complete_json", fake)
    prof = {"cloud_recommendation": {"undecided": True, "recommended": None}}
    found, extra, _ = await ai.review(get_settings(), None, [("PRD", "x")], prof, [], "idea", None, MAPPING)
    assert "AWS or GCP" not in extra["summary"] and "your chosen cloud" in extra["summary"]
    titles = [f.title for f in found if f.area == "features"]
    assert titles and all("AWS/GCP" not in t for t in titles)
    assert extra["models"] == {"summary": "groq:main", "cloud_options": "cloudflare:fallback"}
    assert extra["target_architecture"]["cloud"] == "cloud-neutral"
    # A preferred cloud means the subset rule does not apply.
    _, extra, _ = await ai.review(get_settings(), None, [("PRD", "x")], prof, [], "idea", "aws", MAPPING)
    assert "AWS or GCP" in extra["summary"]


ESHOP = {
    "nodes": [
        {"id": i, "name": i, "kind": k, "tech": ""}
        for i, k in (
            ("eshopwebmvc", "service"),
            ("sqlserver", "database"),
            ("azure_key_vault_secrets", "secrets"),
            ("appservice", "platform"),
        )
    ],
    "edges": [],
}
ESHOP_TABLE = {
    "clouds": {
        c: {"rows": [{"component": n["id"], "strategy": "replatform"} for n in ESHOP["nodes"]]}
        for c in ("aws", "azure", "gcp")
    }
}


async def test_narrative_follows_table_and_adds_missing(monkeypatch):
    data = {
        "phases": [
            {"name": "Data", "components": [{"id": "sqlserver", "strategy": "replatform", "why": "Managed SQL."}]},
            {
                "name": "Rest",
                "components": [
                    {"id": "eshopwebmvc", "strategy": "replatform", "why": "App Service."},
                    {"id": "azure_key_vault_secrets", "strategy": "retain", "why": "Continue using Key Vault."},
                ],
            },
        ],
        "risks": [],
        "rationale": "r",
    }

    async def fake(settings, system, user, *, max_tokens=6000):
        return data, "groq:test"

    monkeypatch.setattr(ai, "complete_json", fake)
    out = await ai.architecture_narrative(SimpleNamespace(), ESHOP, None, "migrate", ESHOP_TABLE)
    assert out["strategies"] == {n["id"]: "replatform" for n in ESHOP["nodes"]}
    kv = out["phases"][1]["components"][1]
    assert kv["why"] == ai.STRATEGY_LINE["replatform"]
    added = out["phases"][-1]["components"][-1]
    assert added["id"] == "appservice" and added["added_from_table"] and out["added_from_table"] == 1


async def test_build_plan_uses_build_in_table_and_narrative(monkeypatch):
    graph = {"nodes": [{"id": i, "name": i, "kind": "service", "tech": ""} for i in ("api", "payments")], "edges": []}
    # Older reviews stored "new" in the proposed table; it reads as "build".
    rows = [{"component": "api", "strategy": "new"}, {"component": "payments", "strategy": "build"}]
    table = {"clouds": {c: {"rows": rows} for c in ("aws", "azure", "gcp")}}
    assert ai.table_strategies(table) == {"api": "build", "payments": "build"}
    data = {"phases": [{"name": "Core", "components": [{"id": "api", "strategy": "build", "why": "Core."}]}]}

    async def fake(settings, system, user, *, max_tokens=6000):
        return data, "groq:test"

    monkeypatch.setattr(ai, "complete_json", fake)
    out = await ai.architecture_narrative(SimpleNamespace(), graph, None, "build", table)
    assert out["strategies"] == {"api": "build", "payments": "build"}
