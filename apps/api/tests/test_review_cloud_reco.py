"""Deterministic cloud recommendation, relative cost levels, mapping fixes (SQL Server, Next.js SSR,
existing services), target_architectures shape and requirements-only target architectures."""

from acf.domains.review import ai, cloud_map, cloud_reco
from acf.domains.review.analyzers import cost
from acf.domains.review.analyzers.base import load_zip
from tests.test_review_analyzers import make_zip
from tests.test_review_multicloud import GOOD, _option

DOTNET_GRAPH = {
    "nodes": [
        {"id": "web", "kind": "service", "name": "web", "tech": "ASP.NET Core", "origin": "compose",
         "language": ".NET (C#)"},
        {"id": "sqlserver", "kind": "service", "name": "sqlserver", "tech": "mcr.microsoft.com/azure-sql-edge",
         "image": "mcr.microsoft.com/azure-sql-edge", "origin": "compose", "iac": "bicep", "provider": "azure",
         "equivalence": "sql", "resource_type": "Microsoft.Sql/servers"},
        {"id": "kv", "kind": "secrets", "name": "kv", "tech": "Azure Key Vault", "origin": "bicep", "iac": "bicep",
         "provider": "azure", "equivalence": "secrets", "resource_type": "Microsoft.KeyVault/vaults"},
    ],
    "edges": [],
}  # fmt: skip


def _rows(t: dict, cloud: str) -> dict:
    return {r["component"]: r for r in t["clouds"][cloud]["rows"]}


def test_dotnet_sqlserver_on_azure_recommends_azure_with_cost_drivers():
    profile = {"languages": {"C#": 9000}, "has_docker": True, "clouds_detected": []}
    reco = cloud_reco.recommend(profile, DOTNET_GRAPH, None, [], None)
    assert reco["recommended"] == "azure" and reco["invested"] == ["azure"]
    ids = {s["id"] for s in reco["ranked"][0]["signals"]}
    assert {"invest.iac_azure", "stack.dotnet", "stack.sqlserver"} <= ids
    t = cloud_map.target_architectures(DOTNET_GRAPH, profile)
    costs = cost.relative_costs(t, profile, reco["invested"], "", "growth")
    assert costs["azure"]["level"] == "lower" and costs["aws"]["level"] == "higher"
    assert "Hybrid Benefit" in costs["azure"]["reasoning"]
    assert not any(ch in costs["aws"]["reasoning"] for ch in "$%")


def test_investment_wins_over_stack_affinity_and_preference_counts():
    graph = {
        "nodes": [
            {"id": f"r{i}", "kind": "database", "name": f"r{i}", "tech": "Amazon RDS", "iac": "terraform",
             "provider": "aws", "equivalence": "sql"}
            for i in range(3)
        ]
    }  # fmt: skip
    reco = cloud_reco.recommend({"languages": {"C#": 10}}, graph, None, [], None)
    assert reco["recommended"] == "aws" and "already invests" in reco["reason"]
    # No investment: the customer's preference decides between otherwise equal clouds.
    assert cloud_reco.recommend({}, {}, None, [], "azure")["recommended"] == "azure"


def test_recommendations_differ_by_stack_not_always_aws():
    compose = {"nodes": [{"id": "api", "kind": "service", "name": "api", "tech": "Python", "origin": "compose"}]}
    shape_only = cloud_reco.recommend({"has_docker": True}, compose, None, [], None)
    assert shape_only["recommended"] is None and shape_only["undecided"] and shape_only["confidence"] == "low"
    funcs = {"nodes": [{"id": "f", "kind": "function", "name": "f", "tech": "Lambda"}]}
    snap = load_zip(make_zip({"package.json": '{"dependencies": {"@aws-sdk/client-dynamodb": "3"}}'}))
    assert cloud_reco.recommend({}, funcs, snap, [], None)["recommended"] == "aws"
    reqs = [("r", "Our team has deep Azure experience and uses Microsoft 365 and Teams.")]
    reco = cloud_reco.recommend({}, {}, None, reqs, None)
    assert reco["recommended"] == "azure"
    assert {"skills.azure", "req.microsoft365"} <= {s["id"] for s in reco["ranked"][0]["signals"]}
    negated = cloud_reco.recommend({}, {}, None, [("r", "no GCP experience")], None)
    assert not any(s["id"] == "skills.gcp" for r in negated["ranked"] for s in r["signals"])


def test_ci_and_sdk_investment_signals():
    snap = load_zip(
        make_zip(
            {
                ".github/workflows/deploy.yml": "steps:\n  - uses: google-github-actions/auth@v2\n",
                "requirements.txt": "google-cloud-storage==2\n",
            }
        )
    )
    reco = cloud_reco.recommend({}, {}, snap, [], "aws")
    assert reco["recommended"] == "gcp" and "gcp" in reco["invested"]


def _det(reco: dict) -> dict:
    reco = {**reco, "relative_cost": {c: {"level": lv, "reasoning": f"{c} driver."} for c, lv in
                                      (("aws", "higher"), ("azure", "lower"), ("gcp", "similar"))}}  # fmt: skip
    det = ai.det_payload(reco)
    assert det is not None
    digest = ai.cloud_digest({"cloud_recommendation": reco}, [], [], None, [], "growth", None)
    assert ai.parse_det(digest) == det and "[" + next(iter(det["signals"])) + "]" in digest
    return det


def test_ai_pick_without_cited_signal_is_replaced_and_costs_are_deterministic():
    reco = cloud_reco.recommend({"languages": {"C#": 1}}, DOTNET_GRAPH, None, [], None)
    det = _det(reco)
    out = ai.validate_cloud_options(GOOD, None, det)  # GOOD picks gcp with no justification
    assert out["recommended_cloud"] == "azure" and out["recommendation_source"] == "deterministic"
    assert "without citing" in out["override_rejected"]
    assert {c: o["relative_cost"]["level"] for c, o in out["cloud_options"].items()} == {
        "aws": "higher",
        "azure": "lower",
        "gcp": "similar",
    }
    assert out["target_architecture"]["cloud"] == "Azure"


def test_justified_override_accepted_only_without_investment_conflict():
    profile = {"has_docker": True}
    compose = {"nodes": [{"id": "api", "kind": "service", "name": "api", "tech": "Python", "origin": "compose"}]}
    reqs = [("r", "The team has AWS experience.")]
    reco = cloud_reco.recommend(profile, compose, None, reqs, None)
    assert reco["recommended"] == "aws"  # skills (+3) beat the Cloud Run workload signal (+1)
    det = _det(reco)
    data = {**GOOD, "override_justification": "[workload.containers_gcp] traffic is very spiky; Cloud Run fits."}
    out = ai.validate_cloud_options(data, None, det)
    assert out["recommended_cloud"] == "gcp" and out["recommendation_source"] == "ai_override"
    # Invested in Azure: a cited signal still cannot move the pick away from the existing cloud.
    det_inv = _det(cloud_reco.recommend({"languages": {"C#": 1}}, DOTNET_GRAPH, None, [], None))
    data = {**GOOD, "recommended_cloud": "aws", "override_justification": "[pref.aws] preferred"}
    assert ai.validate_cloud_options(data, None, det_inv)["recommended_cloud"] == "azure"


def test_sqlserver_mapping_and_existing_service_names():
    t = cloud_map.target_architectures(DOTNET_GRAPH, {"has_docker": True})
    assert _rows(t, "aws")["sqlserver"]["service"] == "Amazon RDS for SQL Server"
    assert _rows(t, "gcp")["sqlserver"]["service"] == "Cloud SQL for SQL Server"
    az = _rows(t, "azure")
    assert az["sqlserver"]["service"] == "Azure SQL Database" and az["sqlserver"]["existing"] is True
    assert az["sqlserver"]["current"] == "Azure SQL Database"  # never the image path
    assert az["kv"]["service"] == "Azure Key Vault" and az["kv"]["existing"] is True
    assert _rows(t, "aws")["kv"]["service"] == "AWS Secrets Manager" and "existing" not in _rows(t, "aws")["kv"]
    assert not any(r["service"].startswith("current:") for c in t["clouds"].values() for r in c["rows"])
    plain = {"nodes": [{"id": "db", "kind": "database", "name": "db", "tech": "mcr.microsoft.com/mssql/server:2022"}]}
    t2 = cloud_map.target_architectures(plain, {})
    assert _rows(t2, "aws")["db"]["service"] == "Amazon RDS for SQL Server"
    assert _rows(t2, "azure")["db"]["service"].startswith("Azure SQL Database")
    snap = load_zip(
        make_zip({"src/App.csproj": '<PackageReference Include="Microsoft.EntityFrameworkCore.SqlServer" />'})
    )
    rows = {r["key"]: r for r in cloud_map.service_mapping({}, snap)}
    assert rows["SQL Server"]["aws"] == "Amazon RDS for SQL Server" and "Aurora" not in rows["SQL Server"]["aws"]


def test_nextjs_ssr_versus_static_export():
    graph = {"nodes": [{"id": "app", "kind": "frontend", "name": "app", "tech": "Next.js", "origin": "manifest"}]}
    ssr = load_zip(
        make_zip(
            {
                "package.json": '{"dependencies": {"next": "15", "next-auth": "4", "@prisma/client": "5"}}',
                "middleware.ts": "export function middleware() {}\n",
                "app/api/posts/route.ts": "export async function GET() {}\n",
            }
        )
    )
    t = cloud_map.target_architectures(graph, {}, ssr)
    assert _rows(t, "gcp")["app"]["service"].startswith("Cloud Run")
    assert "App Runner" in _rows(t, "aws")["app"]["service"] and "CloudFront" not in _rows(t, "aws")["app"]["service"]
    assert "Container Apps" in _rows(t, "azure")["app"]["service"]
    assert "middleware" in _rows(t, "aws")["app"]["note"]
    rows = {r["key"] for r in cloud_map.service_mapping({"frameworks": ["Next.js", "React"]}, ssr)}
    assert "ssr" in rows and "cdn" not in rows
    export = load_zip(make_zip({"next.config.js": "module.exports = { output: 'export' }\n"}))
    t2 = cloud_map.target_architectures(graph, {}, export)
    assert "CloudFront" in _rows(t2, "aws")["app"]["service"]
    # Without sources Next.js is still treated as server-rendered, never as a pure static site.
    assert _rows(cloud_map.target_architectures(graph, {}), "gcp")["app"]["service"].startswith("Cloud Run")


def test_target_shape_and_backward_compatible_reader():
    t = cloud_map.target_architectures(DOTNET_GRAPH, {})
    assert set(t["clouds"]) == {"aws", "azure", "gcp"} and not {"aws", "azure", "gcp"} & set(t)
    assert t["current_mermaid"].startswith("flowchart") and t["basis"] == "code"
    old = {"source": "deterministic", "current_mermaid": "x", "aws": {"rows": []}, "platform": {"key": "containers"}}
    assert set(cloud_map.target_clouds(old)) == {"aws"} and cloud_map.target_clouds(t) == t["clouds"]
    cost.annotate_targets(old)
    cost.annotate_targets(t)
    assert all("pricing" in r for r in t["clouds"]["aws"]["rows"])


REQS = """InvoiceFlow lets small businesses create invoices in a web app and pay through Stripe webhooks.
Users sign in with email and password. Monthly reminder emails are sent on a schedule. PDF invoices are
stored and downloadable. Month-end bursts need queued processing. Customers are in Australia, the UK and
the EU with data residency requirements. Keep costs low; traffic is bursty."""


def test_requirements_only_proposed_architecture_per_cloud():
    t = cloud_map.requirements_targets([("reqs.md", REQS)])
    assert t is not None and t["basis"] == "requirements" and t["proposed"]["nodes"]
    aws = _rows(t, "aws")
    assert {"web", "api", "db", "queue", "worker", "scheduler", "storage", "email", "identity", "payments",
            "global"} <= set(aws)  # fmt: skip
    assert aws["email"]["service"].startswith("Amazon Simple Email Service")
    assert _rows(t, "gcp")["queue"]["service"] == "Pub/Sub"
    assert _rows(t, "azure")["global"]["service"].startswith("Azure Front Door")
    assert aws["payments"]["service"].startswith("Keep Payment provider")
    assert all(r["strategy"] == "build" and r["current"] is None for r in aws.values())
    assert "flowchart LR" in t["clouds"]["gcp"]["mermaid"] and t["proposed"]["edges"]
    assert cloud_map.requirements_targets([("x", "  ")]) is None
    reco = cloud_reco.recommend({}, t["proposed"], None, [("reqs.md", REQS)], None)
    assert {n["id"] for n in reco["notes"]} >= {"req.regions"}
    costs = cost.relative_costs(t, {}, reco["invested"], REQS, "early")
    assert costs["aws"]["level"] == "higher" and costs["gcp"]["level"] == "lower"
    rows = {r["key"] for r in cloud_map.service_mapping({}, None, t["proposed"])}
    assert {"queue", "object_storage", "PostgreSQL"} <= rows


def test_levels_similar_without_drivers():
    t = cloud_map.target_architectures({"nodes": [{"id": "db", "kind": "database", "name": "db", "tech": "MySQL"}]}, {})
    costs = cost.relative_costs(t, {}, [], "", "growth")
    assert {v["level"] for v in costs.values()} == {"similar"}


def test_option_shape_unchanged_without_det():
    out = ai.validate_cloud_options({**GOOD, "cloud_options": {c: _option(c) for c in ("aws", "azure", "gcp")}}, None)
    assert out["recommended_cloud"] == "gcp" and "recommendation_source" not in out
