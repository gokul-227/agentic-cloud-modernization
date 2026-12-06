"""Current-state architecture extraction, target mapping, Mermaid, gap rules and AI narrative
validation (gateway mocked). Fixture repos are tiny and never executed."""

import json

import pytest

from acf.domains.review import ai, cloud_map
from acf.domains.review.analyzers import architecture, inventory
from acf.domains.review.analyzers.base import load_zip
from tests.test_review_analyzers import make_zip

COMPOSE_REPO = {
    "docker-compose.yml": """
services:
  api:
    build: ./api
    ports: ["3000:3000"]
    environment:
      DATABASE_URL: postgres://placeholder
      REDIS_URL: redis://placeholder
      STRIPE_SECRET_KEY: placeholder
    volumes:
      - uploads:/app/uploads
    depends_on: [db, cache]
  worker:
    build: ./api
    command: node worker.js
    depends_on: [cache]
  db:
    image: postgres:16
    volumes: [pgdata:/var/lib/postgresql/data]
  cache:
    image: redis:7
  mail:
    image: mailhog/mailhog
volumes:
  pgdata: {}
  uploads: {}
""",
    "api/package.json": json.dumps(
        {"dependencies": {"express": "^5", "pg": "^8", "ioredis": "^5", "stripe": "^17", "jsonwebtoken": "^9"}}
    ),
    "api/Dockerfile": "FROM node:24\nEXPOSE 3000\nCMD node server.js\n",
    "api/server.js": "require('express')().listen(3000)\n",
    ".env": "SOMETHING=1\n",
    ".env.example": "SENDGRID_API_KEY=\n",
}

SERVERLESS_REPO = {
    "serverless.yml": """
service: orders
provider:
  name: aws
  environment:
    TABLE_NAME: orders
functions:
  createOrder:
    handler: src/create.handler
    events:
      - httpApi: {path: /orders, method: post}
  nightly:
    handler: src/nightly.handler
    events:
      - schedule: rate(1 day)
  consume:
    handler: src/consume.handler
    events:
      - sqs: {arn: placeholder}
resources:
  Resources:
    OrdersTable:
      Type: AWS::DynamoDB::Table
""",
    "package.json": json.dumps({"dependencies": {"@aws-sdk/client-dynamodb": "^3"}}),
}

K8S_REPO = {
    "k8s/web.yaml": """
apiVersion: apps/v1
kind: Deployment
metadata: {name: web}
spec:
  replicas: 1
  template:
    spec:
      containers:
        - name: web
          image: registry.example/web:1.2
          ports: [{containerPort: 8080}]
          env: [{name: MONGO_URI, value: placeholder}]
---
apiVersion: apps/v1
kind: StatefulSet
metadata: {name: mongo}
spec:
  template:
    spec:
      containers:
        - name: mongo
          image: mongo:7
---
apiVersion: batch/v1
kind: CronJob
metadata: {name: report}
spec:
  schedule: "0 2 * * *"
  jobTemplate:
    spec:
      template:
        spec:
          containers: [{name: r, image: registry.example/report:1}]
---
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata: {name: main}
spec:
  rules:
    - http:
        paths:
          - path: /
            backend: {service: {name: web, port: {number: 80}}}
""",
}


def graph_of(files):
    return architecture.extract(load_zip(make_zip(files)))


def nodes(g):
    return {n["id"]: n for n in g["nodes"]}


def edges(g):
    return {(e["source"], e["target"]): e for e in g["edges"]}


def test_compose_node_app_postgres_redis():
    g = graph_of(COMPOSE_REPO)
    n = nodes(g)
    assert (
        n["api"]["kind"] == "service"
        and n["api"]["tech"] == "Express"
        and n["api"]["root"] == "api"
        and 3000 in n["api"]["ports"]
    )
    assert n["worker"]["kind"] == "worker"
    assert n["db"]["tech"] == "PostgreSQL" and n["cache"]["tech"] == "Redis"
    assert "mail" not in n  # dev-only helper ignored
    assert n["stripe"]["kind"] == "external"
    # dependency-detected Postgres/Redis merge into the compose services instead of duplicating
    assert sum(1 for x in g["nodes"] if x["tech"] == "PostgreSQL") == 1
    e = edges(g)
    assert e[("api", "db")]["basis"] == "declared"
    assert e[("api", "stripe")]["kind"] == "calls"
    assert any(a["approach"] == "JWT bearer tokens" for a in g["auth"])
    assert any(ev["path"] == "docker-compose.yml" for ev in n["db"]["evidence"])
    # env var names only, never values
    assert "placeholder" not in json.dumps(g)


def test_compose_gaps():
    snap = load_zip(make_zip(COMPOSE_REPO))
    found = {f.rule_id: f for f in architecture.gaps(architecture.extract(snap), snap)}
    assert {
        "arch.self-hosted-data",
        "arch.no-healthcheck",
        "arch.stateful-app",
        "arch.env-committed",
        "arch.no-db-backup",
    } <= set(found)
    env = found["arch.env-committed"]
    assert [e["path"] for e in env.evidence] == [".env"]  # .env.example is fine
    assert all(e.get("path") for f in found.values() for e in f.evidence)


def test_serverless_graph():
    g = graph_of(SERVERLESS_REPO)
    n = nodes(g)
    assert {n["createorder"]["kind"], n["nightly"]["kind"], n["consume"]["kind"]} == {"function"}
    assert n["api_gateway"]["kind"] == "ingress" and n["dynamodb"]["tech"] == "DynamoDB"
    e = edges(g)
    assert ("api_gateway", "createorder") in e
    assert ("scheduler", "nightly") in e
    assert ("sqs_queue", "consume") in e
    assert any(j["kind"] == "Scheduled function" for j in g["jobs"])


def test_k8s_graph_and_spof():
    snap = load_zip(make_zip(K8S_REPO))
    g = architecture.extract(snap)
    n = nodes(g)
    assert n["web"]["replicas"] == 1 and n["web"]["healthcheck"] is False and 8080 in n["web"]["ports"]
    assert n["mongo"]["tech"] == "MongoDB" and n["report"]["kind"] == "cron"
    assert ("ingress", "web") in edges(g)
    assert ("web", "mongo") in edges(g)
    rules = {f.rule_id for f in architecture.gaps(g, snap)}
    assert "arch.spof-replicas" in rules and "arch.no-healthcheck" not in rules  # k8s probes are infra's job


def test_target_mapping_and_mermaid():
    snap = load_zip(make_zip(COMPOSE_REPO))
    g = architecture.extract(snap)
    t = cloud_map.target_architectures(g, inventory.profile(snap))
    assert t["source"] == "deterministic"
    aws = {r["component"]: r for r in t["clouds"]["aws"]["rows"]}
    assert "RDS" in aws["db"]["service"] and "ElastiCache" in aws["cache"]["service"]
    assert aws["stripe"]["strategy"] == "retain" and "Secrets Manager" in aws["stripe"]["service"]
    gcp = {r["component"]: r for r in t["clouds"]["gcp"]["rows"]}
    assert "Cloud SQL" in gcp["db"]["service"]
    azure = {r["component"]: r for r in t["clouds"]["azure"]["rows"]}
    assert "Container Apps" in azure["worker"]["service"]
    cur = t["current_mermaid"]
    assert cur.startswith("flowchart LR") and 'n_db[("db<br/>PostgreSQL")]' in cur
    assert "n_api -->|depends_on| n_db" in cur and "-.->|calls|" in cur
    assert "Cloud SQL for PostgreSQL" in t["clouds"]["gcp"]["mermaid"]
    for c in ("aws", "azure", "gcp"):
        assert '"' not in t["clouds"][c]["mermaid"].replace('["', "").replace('"]', "").replace('("', "").replace(
            '")', ""
        ).replace('{{"', "").replace('"}}', "").replace('>"', "")


def test_mermaid_escapes_labels():
    g = {"nodes": [{"id": "x-1", "name": 'a"b<script>[c]', "kind": "service", "tech": "t|u"}], "edges": []}
    out = cloud_map.mermaid(g)
    assert "<script>" not in out and "|" not in out.split("\n")[1] and "a b script  c" in out


def test_validate_narrative_drops_unknown_components():
    g = graph_of(COMPOSE_REPO)
    data = {
        "phases": [
            {
                "name": "Data",
                "components": [
                    {"id": "db", "strategy": "replatform", "why": "Managed Postgres."},
                    {"id": "ghost", "strategy": "refactor"},
                ],
            },
            {"name": "Nothing real", "components": [{"id": "nope"}]},
        ],
        "risks": ["Downtime during `db` cutover.", "`ghost` may break.", "Costs $500 more."],
        "rationale": "Move data first.",
    }
    out = ai.validate_narrative(data, g)
    assert out["origin"] == "ai" and len(out["phases"]) == 1
    assert [c["id"] for c in out["phases"][0]["components"]] == ["db"]
    assert out["risks"] == ["Downtime during `db` cutover."]
    assert out["strategies"] == {"db": "replatform"}  # per-component map, graph ids only
    with pytest.raises(ai.InvalidNarrative):
        ai.validate_narrative({"phases": [{"components": [{"id": "ghost"}]}]}, g)


async def test_architecture_narrative_uses_compact_graph(monkeypatch):
    g = graph_of(COMPOSE_REPO)
    seen = {}

    async def fake(settings, system, user, max_tokens=0):
        seen["user"] = user
        return {"phases": [{"name": "P1", "components": [{"id": "api", "strategy": "replatform", "why": "x"}]}]}, "m"

    monkeypatch.setattr(ai, "complete_json", fake)
    out = await ai.architecture_narrative(None, g)
    assert out["model"] == "m" and out["phases"][0]["components"][0]["id"] == "api"
    assert len(seen["user"]) <= 2500 and "api | service" in seen["user"]


def _self_hosted(repo):
    snap = load_zip(make_zip(repo))
    return next(f for f in architecture.gaps(architecture.extract(snap), snap) if f.rule_id == "arch.self-hosted-data")


def test_self_hosted_data_medium_when_compose_is_only_deployment():
    f = _self_hosted(COMPOSE_REPO)
    assert f.severity == "medium" and "local-development" not in f.description


@pytest.mark.parametrize(
    "extra",
    ["fly.toml", "render.yaml", "Procfile", "infra/main.tf", "deploy/helm/Chart.yaml", "k8s/notes.yaml", "main.bicep"],
)
def test_self_hosted_data_low_when_other_deploy_config(extra):
    f = _self_hosted({**COMPOSE_REPO, extra: "# deployment config\n"})
    assert f.severity == "low" and "local-development" in f.description


def test_truncated_graph_reports_totals():
    services = "\n".join(f"  svc{i}:\n    image: example/app{i}\n    ports: ['{3000 + i}:80']" for i in range(55))
    g = graph_of({"docker-compose.yml": f"services:\n{services}\n"})
    assert g["truncated"] is True
    assert len(g["nodes"]) == architecture.MAX_NODES
    assert g["total_nodes"] == 55


def test_small_graph_totals_match():
    g = graph_of(COMPOSE_REPO)
    assert g["truncated"] is False
    assert g["total_nodes"] == len(g["nodes"]) and g["total_edges"] == len(g["edges"])


async def test_rate_limited_narrative_retries_and_resumes(client, make_user, monkeypatch):
    """A 429 on the narrative call leaves coverage.ai.narrative_retry pending; the background retry fills
    the plan in, and a pending retry interrupted by a restart is found and resumed on startup."""
    import asyncio
    import uuid

    from acf.domains.review import engine
    from acf.domains.review.gateway import NoModelAvailable
    from tests.test_reviews_api import setup_project, wait_review

    state = {"narr": 0, "fail_until": 2}
    plan = {"phases": [{"name": "Data", "components": [{"id": "db", "strategy": "replatform", "why": "managed"}]}]}

    async def fake(settings, system, user, *, max_tokens=6000):
        if system is ai.ARCH_SYSTEM:
            state["narr"] += 1
            if state["narr"] <= state["fail_until"]:
                raise NoModelAvailable("groq: HTTP 429 rate_limit_exceeded")
            return plan, "groq:test"
        raise NoModelAvailable("groq: invalid json")  # other calls fail without a retry

    async def fake_review(*args, **kwargs):
        return [], {"summary": "ok"}, "groq:test"

    monkeypatch.setattr(ai, "complete_json", fake)
    monkeypatch.setattr(ai, "review", fake_review)
    monkeypatch.setattr(engine, "providers", lambda s: ["groq"])
    monkeypatch.setattr(ai, "NARRATIVE_RETRY_DELAYS", (0.2, 0.2, 0.2))
    u = await make_user("narr")
    pid = await setup_project(u)
    up = await client.post(
        f"/api/v1/projects/{pid}/sources/archive",
        headers=u.h(),
        files={"file": ("app.zip", make_zip(COMPOSE_REPO), "application/zip")},
    )
    assert up.status_code == 201, up.text
    rv = (await client.post(f"/api/v1/projects/{pid}/reviews", json={}, headers=u.h())).json()
    rv = await wait_review(u, rv["id"])
    assert rv["status"] == "completed"
    retry = rv["coverage"]["ai"]["narrative_retry"]
    assert retry["pending"] is True and retry["attempts"] == 0 and retry["max_attempts"] == 3

    async def poll() -> dict:
        r: dict = {}
        for _ in range(60):
            await asyncio.sleep(0.1)
            r = (await client.get(f"/api/v1/reviews/{rv['id']}", headers=u.h())).json()
            if not r["coverage"]["ai"]["narrative_retry"]["pending"]:
                break
        return r

    rv = await poll()
    retry = rv["coverage"]["ai"]["narrative_retry"]
    assert retry["pending"] is False and retry["succeeded"] is True and retry["attempts"] == 2
    nar = rv["profile"]["architecture_narrative"]
    assert nar["strategies"]["db"] == "replatform"
    # Table components the AI left out are added from the (unanimous) target table.
    assert nar["added_from_table"] == len(nar["strategies"]) - 1
    assert rv["coverage"]["ai"]["models"]["narrative"]

    # Restart: a pending narrative retry is resumed from the persisted graph with the remaining attempts.
    review_id, org_id = uuid.UUID(rv["id"]), uuid.UUID(u.org)
    await engine._update_narrative_retry(org_id, review_id, {"pending": True, "attempts": 1, "max_attempts": 3})
    assert await engine.resume_cloud_retries() >= 1
    rv = await poll()
    retry = rv["coverage"]["ai"]["narrative_retry"]
    assert retry["pending"] is False and retry["succeeded"] is True and retry["attempts"] == 2

    await engine._update_narrative_retry(org_id, review_id, {"pending": True, "attempts": 3, "max_attempts": 3})
    await engine.resume_cloud_retries()
    rv = (await client.get(f"/api/v1/reviews/{rv['id']}", headers=u.h())).json()
    assert rv["coverage"]["ai"]["narrative_retry"]["pending"] is False
