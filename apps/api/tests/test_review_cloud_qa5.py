"""QA5: consistent relative cost levels, balanced cloud recommendation with a low-confidence state, cloud
detection from IaC / azd / .NET SDKs, SSR-aware CDN advice and Spring profile datastores. Fixtures mirror the
QA4 live repos (eShopOnWeb, bakerydemo, spring-petclinic, podinfo, Next.js + Prisma, Rails getting-started)."""

import itertools

import pytest

from acf.domains.review import ai, cloud_map, cloud_reco
from acf.domains.review.analyzers import architecture, cost, inventory
from acf.domains.review.analyzers.base import load_zip
from tests.test_review_analyzers import make_zip
from tests.test_review_multicloud import GOOD

K8S_APP = (
    "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: {name}\nspec:\n  replicas: 2\n  template:\n"
    "    spec:\n      containers:\n        - name: {name}\n          image: example/{name}:1\n"
)
PETCLINIC = {
    "pom.xml": "<project><dependencies><dependency><groupId>com.h2database</groupId><artifactId>h2</artifactId>"
    "</dependency><dependency><artifactId>spring-boot-starter-data-jpa</artifactId></dependency>"
    "<dependency><artifactId>mysql-connector-j</artifactId></dependency>"
    "<dependency><artifactId>postgresql</artifactId></dependency></dependencies></project>",
    "src/main/resources/application.properties": "database=h2\nspring.jpa.open-in-view=false\n",
    "src/main/resources/application-mysql.properties": "spring.datasource.url=jdbc:mysql://localhost/petclinic\n",
    "src/main/resources/application-postgres.properties": "spring.datasource.url=jdbc:postgresql://localhost/p\n",
    "docker-compose.yml": "services:\n  mysql:\n    image: mysql:9\n  postgres:\n    image: postgres:17\n",
    "k8s/db.yml": "apiVersion: v1\nkind: Service\nmetadata:\n  name: demo-db\nspec:\n  selector:\n    app: demo-db\n"
    "---\napiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: demo-db\nspec:\n  template:\n    metadata:\n"
    "      labels:\n        app: demo-db\n    spec:\n      containers:\n        - image: postgres:17\n",
    "k8s/petclinic.yml": "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: petclinic\nspec:\n  template:\n"
    "    spec:\n      containers:\n        - image: example/petclinic\n          env:\n"
    "            - name: SPRING_PROFILES_ACTIVE\n              value: postgres\n"
    "            - name: SPRING_DATASOURCE_URL\n              value: jdbc:postgresql://demo-db/petclinic\n",
}
REPOS: dict[str, dict[str, str]] = {
    "eShopOnWeb": {
        "azure.yaml": "name: eshop\nservices:\n  web:\n    project: ./src/Web\n    host: appservice\n",
        "infra/main.bicep": "resource web 'Microsoft.Web/sites@2022-03-01' = {\n  name: 'web'\n}\n"
        "resource kv 'Microsoft.KeyVault/vaults@2022-07-01' = {\n  name: 'kv'\n}\n",
        "src/Web/Web.csproj": '<Project Sdk="Microsoft.NET.Sdk.Web"><ItemGroup>'
        '<PackageReference Include="Azure.Identity" /><PackageReference Include="Microsoft.EntityFrameworkCore.SqlServer" />'  # noqa: E501
        "</ItemGroup></Project>",
        "src/Web/Program.cs": "var builder = WebApplication.CreateBuilder(args);\n",
        "src/Web/Dockerfile": "FROM mcr.microsoft.com/dotnet/aspnet:8.0\n",
        "docker-compose.yml": "services:\n  eshopwebmvc:\n    build:\n      context: .\n      dockerfile: src/Web/Dockerfile\n"  # noqa: E501
        "    depends_on:\n      - sqlserver\n  sqlserver:\n    image: mcr.microsoft.com/azure-sql-edge\n",
        ".github/workflows/ci.yml": "steps:\n  - run: sudo apt-get remove 'google-cloud-.*' 'azure-.*'\n",
    },
    "bakerydemo": {
        "requirements/base.txt": "Django>=5.2\nwagtail>=7\npsycopg>=3\n",
        "requirements/production.txt": "-r base.txt\nboto3>=1.42\ngoogle-cloud-storage>=3.9\ndjango-storages\n",
        "Dockerfile": "FROM python:3.13-slim\nCMD gunicorn bakerydemo.wsgi\n",
        "docker-compose.yml": "services:\n  db:\n    image: postgres:17\n  redis:\n    image: redis:7\n  app:\n"
        "    build: .\n    depends_on:\n      - db\n      - redis\n",
        "manage.py": "import django\n",
    },
    "spring-petclinic": PETCLINIC,
    "podinfo": {
        "go.mod": "module github.com/stefanprodan/podinfo\n\ngo 1.24\n\nrequire google.golang.org/grpc v1.70.0\n",
        "main.go": 'package main\nimport "net/http"\nfunc main() { http.ListenAndServe(":9898", nil) }\n',
        "Dockerfile": "FROM golang:1.24\n",
        "deploy/frontend.yaml": K8S_APP.format(name="frontend"),
        "deploy/backend.yaml": K8S_APP.format(name="backend"),
        "charts/podinfo/Chart.yaml": "apiVersion: v2\nname: podinfo\nversion: 6.0.0\n",
    },
    "nextjs-prisma": {
        "package.json": '{"dependencies": {"next": "15.0.0", "react": "19.0.0", "@prisma/client": "6.0.0", '
        '"@auth/prisma-adapter": "2.0.0"}}',
        "app/page.tsx": "export default function Page() { return null }\n",
        "app/api/auth/[...nextauth]/route.ts": "export { GET, POST } from '@/auth'\n",
        "prisma/schema.prisma": 'datasource db {\n  provider = "postgresql"\n  url = env("DATABASE_URL")\n}\n',
    },
    "ruby-getting-started": {
        "Gemfile": 'source "https://rubygems.org"\ngem "rails", "~> 8.0"\ngem "pg"\n',
        "Procfile": "web: bundle exec puma -C config/puma.rb\n",
        "config/database.yml": "production:\n  adapter: postgresql\n",
    },
}


def _review(files: dict[str, str], preferred: str | None = None, reqs: list | None = None):
    snap = load_zip(make_zip(files))
    prof = inventory.profile(snap)
    graph = architecture.extract(snap)
    inventory.merge_graph(prof, graph)
    targets = cloud_map.target_architectures(graph, prof, snap)
    reco = cloud_reco.recommend(prof, graph, snap, reqs or [], preferred)
    costs = cost.relative_costs(targets, prof, reco["invested"], "", "growth")
    found, _ = cost.analyze(snap, graph, [])
    return prof, graph, reco, costs, found


def test_qa4_profiles_recommendation_and_cost():
    out = {name: _review(files) for name, files in REPOS.items()}
    prof, _, reco, costs, _ = out["eShopOnWeb"]
    assert prof["clouds_detected"] == ["azure"]  # Bicep + azure.yaml + Azure.Identity; .github ignored
    assert reco["recommended"] == "azure" and reco["confidence"] == "strong" and not reco["undecided"]
    assert costs["azure"]["level"] == "lower" and costs["aws"]["level"] == costs["gcp"]["level"] == "higher"
    # bakerydemo: optional S3 and Cloud Storage backends are portability, not an existing deployment.
    prof, _, reco, costs, _ = out["bakerydemo"]
    assert prof["clouds_detected"] == ["aws", "gcp"]
    assert reco["invested"] == [] and reco["recommended"] is None and reco["undecided"]
    assert "optional adapters" in reco["reason"]
    assert {v["level"] for v in costs.values()} == {"similar"}
    for name in ("spring-petclinic", "podinfo", "nextjs-prisma", "ruby-getting-started"):
        _, _, reco, costs, _ = out[name]
        assert reco["recommended"] is None and reco["undecided"] and reco["confidence"] == "low", name
        assert "No strong preference" in reco["reason"]
        assert len({r["score"] for r in reco["ranked"]}) == 1, name  # workload shape alone is a tie
    for name in ("spring-petclinic", "podinfo"):
        costs = out[name][3]
        assert {c: v["level"] for c, v in costs.items()} == {"aws": "higher", "azure": "lower", "gcp": "similar"}
        assert "GKE" in costs["gcp"]["reasoning"] and "(similar)" in costs["gcp"]["reasoning"]
        assert "EKS" not in costs["azure"]["reasoning"] and "AKS" not in costs["aws"]["reasoning"]


def test_low_confidence_follows_preference_and_digest_says_undecided():
    files = REPOS["podinfo"]
    _, _, reco, _, _ = _review(files, preferred="aws")
    assert reco["recommended"] == "aws" and reco["confidence"] == "low" and not reco["undecided"]
    assert reco["reason"].startswith("Low confidence") and reco["ranked"][0]["cloud"] == "aws"
    _, _, reco, _, _ = _review(files)
    assert "undecided" in cloud_reco.digest(reco)
    # Real evidence still decides: team skills in the requirements.
    _, _, reco, _, _ = _review(files, reqs=[("r", "The team has deep Azure experience.")])
    assert reco["recommended"] == "azure" and reco["confidence"] in ("moderate", "strong")


def test_investment_cost_driver_applies_to_clouds_moved_to():
    t = cloud_map.target_architectures({"nodes": [{"id": "db", "kind": "database", "name": "db", "tech": "MySQL"}]}, {})
    one = cost.relative_costs(t, {}, ["aws"], "", "growth")
    assert one["aws"]["level"] == "lower" and one["azure"]["level"] == one["gcp"]["level"] == "higher"
    assert "Moving away from AWS" in one["gcp"]["reasoning"] and "Already on AWS" in one["aws"]["reasoning"]
    two = cost.relative_costs(t, {}, ["aws", "gcp"], "", "growth")
    assert two["aws"]["level"] == two["gcp"]["level"] == "similar" and two["azure"]["level"] == "higher"
    assert "(lower)" not in two["aws"]["reasoning"] + two["gcp"]["reasoning"]


def _targets(kind: str, plat: str | None, sql: bool, cosmos: bool, ai_kind: bool) -> dict:
    rows = [{"kind": kind, "service": "x", "current": "SQL Server" if sql else "x"}]
    if cosmos:
        rows.append({"kind": "database", "service": "Azure Cosmos DB", "current": "MongoDB"})
    if ai_kind:
        rows.append({"kind": "ai", "service": "x", "current": "x"})
    clouds = {c: {"rows": rows if c == "azure" else rows[:1] + rows[2:]} for c in ("aws", "azure", "gcp")}
    return {"platform": {"key": plat} if plat else None, "clouds": clouds}


CASES = list(
    itertools.product(
        ("service", "worker"),
        (None, "containers", "kubernetes", "serverless"),
        (False, True),
        (False, True),
        (False, True),
        ([], ["aws"], ["azure"], ["gcp"], ["aws", "gcp"], ["aws", "azure", "gcp"]),
        ("", "bursty traffic", "24/7 steady"),
        ("growth", "early"),
    )
)


@pytest.mark.parametrize("case", CASES[::7] + CASES[3::11])
def test_property_cost_levels_and_reasons_agree(case):
    kind, plat, sql, cosmos, ai_kind, invested, reqs, stage = case
    out = cost.relative_costs(_targets(kind, plat, sql, cosmos, ai_kind), {}, invested, reqs, stage)
    step = {"lower": -1, "similar": 0, "higher": 1}
    scores = {c: v["score"] for c, v in out.items()}
    lo, hi = min(scores.values()), max(scores.values())
    for c, v in out.items():
        cited = v["drivers"]
        # The score is exactly the cited directions; the reasoning names each cited driver with its direction.
        assert v["score"] == sum(step[d["effect"]] for d in cited)
        for d in cited:
            assert f"{d['driver']} ({d['effect']})" in v["reasoning"]
        if not cited:
            assert v["level"] == "similar" and "No pricing-model difference" in v["reasoning"]
        if v["level"] == "lower":
            assert scores[c] == lo < hi
            assert "lower" in {d["effect"] for d in cited} or list(scores.values()).count(lo) == 1
        if v["level"] == "higher":
            assert scores[c] == hi > lo
            assert "higher" in {d["effect"] for d in cited} or list(scores.values()).count(hi) == 1
        if lo == hi:
            assert v["level"] == "similar"
    levels = [v["level"] for v in out.values()]
    # Never two clouds "lower" from one-sided investment, and never everyone lower or everyone higher.
    assert not (set(levels) <= {"lower"} or set(levels) <= {"higher"})
    if len(invested) == 1:  # the migration driver itself favours the current cloud
        mig = [d for d in out[invested[0]]["drivers"] if d["driver"].startswith("Migration")]
        assert [d["effect"] for d in mig] == ["lower"]


def test_ai_cost_note_contradicting_levels_is_dropped():
    det = {"costs": {"aws": {"level": "higher"}, "azure": {"level": "lower"}, "gcp": {"level": "similar"}}}
    det["invested"] = []
    bad = "GKE's free control-plane credit makes cost comparable to Azure and higher than AWS's per-cluster fee."
    assert not ai.cost_note_consistent("gcp", bad, det)
    assert ai.cost_note_consistent("gcp", "Higher than Azure, lower than AWS for the control plane.", det)
    assert ai.cost_note_consistent("aws", "EKS bills per cluster, so cost is higher than AKS.", det)
    assert not ai.cost_note_consistent("gcp", "Existing GCP investment keeps cost down.", det)
    reco = _review(REPOS["podinfo"])[2]
    reco["relative_cost"] = _review(REPOS["podinfo"])[3]
    data = {**GOOD, "cloud_options": {c: {**GOOD["cloud_options"][c]} for c in ("aws", "azure", "gcp")}}
    data["cloud_options"]["gcp"]["relative_cost"] = {"level": "similar", "reasoning": bad}
    out = ai.validate_cloud_options(data, None, ai.det_payload(reco))
    assert "ai_note" not in out["cloud_options"]["gcp"]["relative_cost"]


def test_undecided_det_payload_round_trips_and_forces_no_pick():
    reco = _review(REPOS["podinfo"])[2]
    reco["relative_cost"] = _review(REPOS["podinfo"])[3]
    det = ai.det_payload(reco)
    assert det is not None and det["recommended"] is None and det["undecided"]
    digest = ai.cloud_digest({"cloud_recommendation": reco}, [], [], None, [], "growth", None)
    assert ai.parse_det(digest) == det
    out = ai.validate_cloud_options(GOOD, None, det)  # GOOD confidently picks gcp
    assert out["recommended_cloud"] is None and out["undecided"] and out["confidence"] == "low"
    assert "No strong preference" in out["recommendation_reason"]
    assert out["target_architecture"]["cloud"]  # older views still get one option


def test_clouds_detected_from_graph_iac_nodes():
    prof: dict = {"clouds_detected": [], "datastores": []}
    graph = {
        "nodes": [
            {"id": "b", "kind": "storage", "iac": "terraform", "provider": "gcp", "evidence": [{"path": "main.tf"}]},
            {"id": "x", "kind": "ci", "iac": "terraform", "provider": "aws",
             "evidence": [{"path": ".github/workflows/x.tf"}]},
        ]
    }  # fmt: skip
    inventory.merge_graph(prof, graph)
    assert prof["clouds_detected"] == ["gcp"]


def test_cdn_advice_follows_rendering_mode():
    found = _review(REPOS["nextjs-prisma"])[4]
    cdn = next(f for f in found if f.rule_id == "cost.cdn-missing")
    assert cdn.title == "Web frontend without a CDN for static assets" and "Static frontend" not in cdn.title
    assert "server" in cdn.description
    static = {**REPOS["nextjs-prisma"], "next.config.js": "module.exports = { output: 'export' }\n"}
    static.pop("app/api/auth/[...nextauth]/route.ts")
    cdn = next(f for f in _review(static)[4] if f.rule_id == "cost.cdn-missing")
    assert cdn.title == "Static frontend without a CDN"


def test_petclinic_default_h2_and_alternative_profile_datastores():
    _, graph, _, _, _ = _review(PETCLINIC)
    nodes = {n["id"]: n for n in graph["nodes"]}
    edges = {(e["source"], e["target"]): e for e in graph["edges"]}
    assert edges[("petclinic", "demo_db")]["kind"] != "alternative"  # k8s binding stays
    for db in ("mysql", "postgres"):
        assert edges[("petclinic", db)]["kind"] == "alternative" and edges[("petclinic", db)]["basis"] == "inferred"
    h2 = next(n for n in graph["nodes"] if n["tech"] == "H2")
    assert h2["default_profile"] and h2["profile"] == "default"
    digest = cloud_map.graph_digest(graph)
    assert "retain, do not retire" in digest and "active datastore for the 'postgres' profile" in digest
    assert nodes["mysql"]["profile_active"] is False
    t = cloud_map.target_architectures(graph, {})
    row = next(r for r in t["clouds"]["aws"]["rows"] if r["component"] == h2["id"])
    assert row["strategy"] == "retain" and "Default profile" in row["note"]
    assert "-.->|alternative|" in t["clouds"]["aws"]["mermaid"]
