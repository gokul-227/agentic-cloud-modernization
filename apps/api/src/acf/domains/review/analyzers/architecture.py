"""Current-state architecture extraction and non-functional gap rules.

Pure static analysis of the customer's sources: it reads Dockerfiles, Compose files, Kubernetes
manifests, Procfiles, Serverless/SAM templates, the workspace layout, dependency manifests and
environment variable NAMES (never values). Nothing is executed, imported or built.

The result is a graph stored in ``review.profile.current_architecture``::

    {"nodes": [{id, name, kind, tech, ports, origin, root, replicas, healthcheck, stateful, evidence}],
     "edges": [{source, target, kind, basis, evidence}],
     "auth": [{approach, evidence}], "jobs": [{name, kind, evidence}], "sources": [paths], "truncated": bool}

``basis`` is ``declared`` when the edge is written down (depends_on, event source, ingress rule) and
``inferred`` when it comes from a dependency or environment variable name.
"""

from __future__ import annotations

import json
import posixpath
import re
import tomllib
from collections.abc import Iterable
from typing import Any

import yaml

from acf.domains.review.analyzers import arch_iac
from acf.domains.review.analyzers.base import RawFinding, Snapshot, env_file_has_secrets

MAX_NODES = 40  # shown in the report; extraction keeps more and prunes by connectivity in ``_Graph.out``
MAX_EDGES = 80
HARD_MAX_NODES = 400  # memory guard during extraction
HARD_MAX_EDGES = 1500
# Deployment config other than Docker Compose (Kubernetes, Helm, IaC, serverless, PaaS platform files).
DEPLOY_CONFIG = re.compile(
    r"(^|/)(Chart\.yaml|kustomization\.ya?ml|[^/]+\.tf|[^/]+\.bicep|Pulumi(\.[\w-]+)?\.ya?ml|serverless\.ya?ml"
    r"|template\.ya?ml|samconfig\.toml|cdk\.json|Procfile|fly\.toml|render\.yaml|app\.yaml|vercel\.json"
    r"|netlify\.toml|railway\.json|[^/]+\.(cfn|cloudformation)\.(ya?ml|json))$"
    r"|(^|/)(k8s|kubernetes|helm|charts|manifests|terraform|cloudformation)/[^/]+\.(ya?ml|json|tf)$",
    re.I,
)
MAX_EVIDENCE = 6
APP_KINDS = ("service", "frontend", "worker", "function", "cron")
DATA_KINDS = ("database", "cache", "queue", "search", "storage")

# Container image name -> (kind, tech). Order matters: first match wins.
IMAGE_TECH: list[tuple[str, str, str]] = [
    (r"postgis|postgres|timescale", "database", "PostgreSQL"),
    (r"mysql|mariadb", "database", "MySQL"),
    (r"mongo", "database", "MongoDB"),
    (r"mssql|sqlserver|sql-server|azure-sql-edge", "database", "SQL Server"),
    (r"redis|valkey|keydb", "cache", "Redis"),
    (r"memcached", "cache", "Memcached"),
    (r"rabbitmq", "queue", "RabbitMQ"),
    (r"kafka|redpanda", "queue", "Kafka"),
    (r"\bnats\b|/nats", "queue", "NATS"),
    (r"elasticsearch|opensearch", "search", "Elasticsearch"),
    (r"minio", "storage", "Object storage (S3 compatible)"),
    (r"nginx|traefik|caddy|haproxy|envoy", "ingress", "Reverse proxy"),
]
# Ignore local-development helpers that have no production counterpart.
DEV_ONLY_IMAGES = re.compile(r"mailhog|mailpit|adminer|pgadmin|localstack|redis-commander|maildev|wiremock")

# Dependency name (manifest text) -> (kind, tech, display name).
DEP_TECH: list[tuple[str, str, str, str]] = [
    (r"psycopg|asyncpg|[\"']pg[\"']|\bpg\s*[=<>~]|postgres|prisma", "database", "PostgreSQL", "PostgreSQL"),
    (r"mysql", "database", "MySQL", "MySQL"),
    (r"mongo", "database", "MongoDB", "MongoDB"),
    (
        r"entityframeworkcore\.sqlserver|data\.sqlclient|mssql|tedious",
        "database",
        "SQL Server",
        "SQL Server",
    ),
    (r"com\.h2database|<artifactid>h2</artifactid>", "database", "H2", "H2 (embedded)"),
    (r"redis|ioredis", "cache", "Redis", "Redis"),
    (r"dynamodb", "database", "DynamoDB", "DynamoDB"),
    (r"sqlite", "database", "SQLite", "SQLite"),
    (r"elasticsearch|opensearch", "search", "Elasticsearch", "Search index"),
    (r"amqplib|pika|aio-pika|rabbitmq", "queue", "RabbitMQ", "RabbitMQ"),
    (r"kafkajs|kafka-python|confluent-kafka|aiokafka", "queue", "Kafka", "Kafka"),
    (r"bullmq|[\"']bull[\"']", "queue", "BullMQ (Redis)", "Job queue (BullMQ)"),
    (r"client-sqs|aws-sdk/client-sqs", "queue", "SQS", "SQS queue"),
    (
        r"client-s3|multer-s3|django-storages|@google-cloud/storage|azure-storage-blob|@azure/storage-blob",
        "storage",
        "Object storage",
        "Object storage",
    ),
]
# SaaS / external APIs: (pattern over a dependency / import NAME, pattern over an env var NAME, label).
# Only package names, env var names and outbound HTTP in code create these nodes; manifest metadata
# (repository / homepage URLs, tarball dependencies, Go module paths of the project itself) never does.
EXTERNALS: list[tuple[str, str, str]] = [
    (r"stripe", r"stripe", "Stripe"),
    (r"twilio", r"twilio", "Twilio"),
    (r"sendgrid", r"sendgrid", "SendGrid"),
    (r"mailgun", r"mailgun", "Mailgun"),
    (r"postmark", r"postmark", "Postmark"),
    (r"auth0", r"auth0", "Auth0"),
    (r"clerk", r"clerk", "Clerk"),
    (r"firebase", r"firebase", "Firebase"),
    (r"supabase", r"supabase", "Supabase"),
    (r"sentry", r"sentry", "Sentry"),
    (r"datadog|dd-trace", r"datadog|^dd_", "Datadog"),
    (r"algolia", r"algolia", "Algolia"),
    (r"@segment/|analytics-node|segment-analytics", r"segment", "Segment"),
    (r"@slack/|slack[-_]sdk|slack-go|slack-ruby|slack-api", r"slack", "Slack API"),
    (r"pusher", r"pusher", "Pusher"),
    (r"plaid", r"plaid", "Plaid"),
    (r"shopify", r"shopify", "Shopify API"),
    (r"paypal", r"paypal", "PayPal"),
    (r"octokit|pygithub|go-github|github3\.py|@actions/github|ghapi", r"^github_(app|api|token|client)", "GitHub API"),
    (r"googlemaps|google-maps|@googlemaps", r"google_?maps", "Google Maps API"),
    (r"cloudinary", r"cloudinary", "Cloudinary"),
    (r"mapbox", r"mapbox", "Mapbox"),
]
# AI model APIs: (pattern over a dependency / import name, pattern over an env var NAME, label, home cloud).
AI_SERVICES: list[tuple[str, str, str, str | None]] = [
    (
        r"^(@azure/openai|azure[-_.]ai[-_.]openai|azure\.ai\.openai)",
        r"^AZURE_OPENAI",
        "Azure OpenAI",
        "azure",
    ),
    (
        r"^(google[-_.]generativeai|google[-_.]genai|langchain[-_.]google[-_.]genai|@google/generative-ai|@google/genai"
        r"|@langchain/google-genai|google\.golang\.org/genai|github\.com/google/generative-ai-go)",
        r"^(GEMINI_|GOOGLE_GENAI|GOOGLE_AI_)",
        "Gemini API",
        "gcp",
    ),
    (
        r"^(google[-_.]cloud[-_.]aiplatform|vertexai|langchain[-_.]google[-_.]vertexai|@google-cloud/vertexai"
        r"|@langchain/google-vertexai|com\.google\.cloud:google-cloud-vertexai|cloud\.google\.com/go/vertexai"
        r"|cloud\.google\.com/go/aiplatform|google\.cloud\.aiplatform)",
        r"^VERTEX_?AI",
        "Vertex AI",
        "gcp",
    ),
    (
        r"^(@aws-sdk/client-bedrock|langchain[-_.]aws|@langchain/aws|software\.amazon\.awssdk:bedrock"
        r"|github\.com/aws/aws-sdk-go-v2/service/bedrock|awssdk\.bedrock)",
        r"^BEDROCK_",
        "Amazon Bedrock",
        "aws",
    ),
    (
        r"^(openai|@langchain/openai|langchain[-_.]openai|github\.com/openai/openai-go|github\.com/sashabaranov/go-openai"
        r"|com\.openai:openai-java|@ai-sdk/openai)$",
        r"^OPENAI_",
        "OpenAI API",
        None,
    ),
    (
        r"^(anthropic|@anthropic-ai/sdk|langchain[-_.]anthropic|@langchain/anthropic|github\.com/anthropics/anthropic-sdk-go"
        r"|@ai-sdk/anthropic)$",
        r"^ANTHROPIC_",
        "Anthropic API",
        None,
    ),
]
GRPC_DEPS = re.compile(
    r"^(grpcio|grpcio-tools|grpc|@grpc/grpc-js|grpc-js|google\.golang\.org/grpc|io\.grpc:[\w-]+|grpc\.aspnetcore"
    r"|grpc\.net\.client|grpc\.core|grpc-tools|tonic)$"
)
# Load generators, test harnesses and other non-production tooling (by component name / image).
TOOLING_NAME = re.compile(
    r"(^|[-_ .])(load[-_]?gen\w*|locust\w*|k6|sut|e2e|tests?|testing|smoke[-_]?tests?|jmeter|gatling|artillery"
    r"|vegeta|perf[-_]?tests?|benchmarks?|integration[-_]tests?)([-_ .]|$)"
)
TOOLING_IMAGE = re.compile(r"locust|grafana/k6|loadimpact/k6|/k6\b|jmeter|gatling|artillery|vegeta|selenium|cypress")
TOOLING_ROOT = re.compile(r"(^|/)(tests?|e2e|integration[-_]tests?|load[-_]?tests?|perf[-_]?tests?|testdata)(/|$)")
TOOLING_FILES = ("locustfile.py", "k6.js", "artillery.yml", "artillery.yaml")
# One-off jobs (seeders, migrations): listed as jobs, not long-running services.
ONE_OFF_NAME = re.compile(r"(^|[-_])(seed\w*|migrat\w*|init|setup|bootstrap|fixtures?|loaddata|provision\w*)([-_]|$)")
COMPOSE_TEST = re.compile(r"(^|/)(tests?|e2e|integration[-_]tests?|ci)/|[.\-_](test|tests|e2e|ci)\.ya?ml$")
# Env var NAME prefixes -> (kind, tech, display) for data stores and queues.
ENV_TECH: list[tuple[str, str, str, str]] = [
    (r"^(DATABASE_URL|POSTGRES_|PG(HOST|USER|DATABASE|PORT)\b)", "database", "PostgreSQL", "PostgreSQL"),
    (r"^MYSQL_", "database", "MySQL", "MySQL"),
    (r"^MONGO", "database", "MongoDB", "MongoDB"),
    (r"^REDIS_", "cache", "Redis", "Redis"),
    (r"^(AMQP_|RABBITMQ_|CELERY_BROKER)", "queue", "RabbitMQ", "RabbitMQ"),
    (r"^KAFKA_", "queue", "Kafka", "Kafka"),
    (r"^(ELASTICSEARCH_|OPENSEARCH_)", "search", "Elasticsearch", "Search index"),
    (r"^(S3_|AWS_S3_|BUCKET|GCS_|AZURE_STORAGE)", "storage", "Object storage", "Object storage"),
]
AUTH: list[tuple[str, str]] = [
    (r"jsonwebtoken|pyjwt|python-jose|\bjose\b|jwt", "JWT bearer tokens"),
    (r"express-session|cookie-session|flask-login|django\.contrib\.auth|\bdjango\b", "Server-side sessions"),
    (r"passport|next-auth|authlib|@auth/|oauthlib|openid", "OAuth 2.0 / OpenID Connect"),
    (r"auth0", "Hosted identity provider (Auth0)"),
    (r"@clerk/|clerk", "Hosted identity provider (Clerk)"),
    (r"cognito|amazon-cognito", "Hosted identity provider (Amazon Cognito)"),
    (r"firebase-admin|firebase/auth", "Hosted identity provider (Firebase Auth)"),
    (r"keycloak", "Self-hosted identity provider (Keycloak)"),
    (r"okta", "Hosted identity provider (Okta)"),
    (r"supabase", "Hosted identity provider (Supabase Auth)"),
    (r"msal|azure-identity", "Microsoft Entra ID"),
]
CRON_DEPS = re.compile(r"node-cron|[\"']cron[\"']|apscheduler|celery|agenda|bree|django-q|rq-scheduler|sidekiq")
FRONTEND_FW = re.compile(r"[\"'](react|next|vue|@angular/core|svelte|nuxt|vite)[\"']\s*:")
SERVER_FW = re.compile(
    r"[\"'](express|fastify|@nestjs/core|koa|hapi|@hapi/hapi)[\"']\s*:|^(django|flask|fastapi|starlette)\b|gin-gonic|spring-boot|rails",
    re.M,
)
MANIFESTS = (
    "package.json",
    "requirements.txt",
    "pyproject.toml",
    "go.mod",
    "pom.xml",
    "build.gradle",
    "gemfile",
    "pipfile",
    "composer.json",
    "cargo.toml",
)
ENV_EXAMPLES = re.compile(r"(^|/)\.env(\.[\w-]+)?$")
ENV_SAFE = re.compile(r"\.(example|sample|template|dist|defaults?)$|(^|/)(tests?|fixtures?|examples?|docs?)/")
BACKUP_SIGNAL = re.compile(
    r"backup|pg_dump|mysqldump|mongodump|backup_retention_period|point_in_time_recovery|geo_redundant_backup|snapshot_identifier|velero|wal-g|pgbackrest",
    re.I,
)


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return s or "node"


def _load_yaml_docs(text: str) -> list[Any]:
    try:
        return [d for d in yaml.safe_load_all(text) if d is not None]
    except yaml.YAMLError:
        return []


def _classify_image(image: str) -> tuple[str, str] | None:
    name = image.lower().split("@")[0]
    if ":" in name.rsplit("/", 1)[-1]:
        name = name.rsplit(":", 1)[0]
    for pat, kind, tech in IMAGE_TECH:
        if re.search(pat, name):
            return kind, tech
    return None


class _Graph:
    def __init__(self) -> None:
        self.nodes: dict[str, dict[str, Any]] = {}
        self.edges: dict[tuple[str, str], dict[str, Any]] = {}
        self.auth: dict[str, dict[str, Any]] = {}
        self.jobs: list[dict[str, Any]] = []
        self.sources: set[str] = set()
        self.truncated = False
        self.dropped_nodes: set[str] = set()
        self.dropped_edges: set[tuple[str, str]] = set()
        self.tooling: list[dict[str, Any]] = []
        self.k8s_services: dict[str, str] = {}  # Kubernetes Service name -> workload node id

    def node(
        self, name: str, kind: str, tech: str, path: str, *, origin: str, root: str | None = None, **extra: Any
    ) -> str:
        nid = _slug(name)
        if nid in self.nodes:
            n = self.nodes[nid]
            self._ev(n, path)
            for k, v in extra.items():
                if v is not None and n.get(k) in (None, [], False):
                    n[k] = v
            return nid
        if len(self.nodes) >= HARD_MAX_NODES:
            self.truncated = True
            self.dropped_nodes.add(nid)
            return ""
        self.sources.add(path)
        self.nodes[nid] = {
            "id": nid,
            "name": name[:80],
            "kind": kind,
            "tech": tech[:80],
            "ports": [],
            "origin": origin,
            "root": root,
            "replicas": None,
            "healthcheck": None,
            "stateful": False,
            "evidence": [{"path": path}],
        }
        self.nodes[nid].update({k: v for k, v in extra.items() if v is not None})
        return nid

    def find_tech(self, kind: str, tech: str) -> str | None:
        for n in self.nodes.values():
            if n["kind"] == kind and (n["tech"] == tech or tech.startswith(n["tech"]) or n["tech"].startswith(tech)):
                return str(n["id"])
        return None

    def data(self, kind: str, tech: str, display: str, path: str, env: str | None = None) -> str:
        nid = self.find_tech(kind, tech)
        if nid:
            self._ev(self.nodes[nid], path, env)
            return nid
        nid = self.node(display, kind, tech, path, origin="inferred")
        if nid and env:
            self.nodes[nid]["evidence"][-1]["env"] = env
        return nid

    def _ev(self, n: dict[str, Any], path: str, env: str | None = None) -> None:
        self.sources.add(path)
        ev = {"path": path, **({"env": env} if env else {})}
        if ev not in n["evidence"] and len(n["evidence"]) < MAX_EVIDENCE:
            n["evidence"].append(ev)

    def edge(self, src: str, dst: str, kind: str, basis: str, path: str) -> None:
        if not src or not dst or src == dst or src not in self.nodes or dst not in self.nodes:
            return
        key = (src, dst)  # one edge per pair; a declared edge wins over an inferred one
        if key in self.edges:
            e = self.edges[key]
            if basis == "declared" and e["basis"] != "declared":
                e.update(basis="declared", kind=kind)
            if {"path": path} not in e["evidence"] and len(e["evidence"]) < MAX_EVIDENCE:
                e["evidence"].append({"path": path})
            return
        if len(self.edges) >= HARD_MAX_EDGES:
            self.truncated = True
            self.dropped_edges.add(key)
            return
        self.edges[key] = {"source": src, "target": dst, "kind": kind, "basis": basis, "evidence": [{"path": path}]}

    def apps(self) -> list[dict[str, Any]]:
        return [n for n in self.nodes.values() if n["kind"] in APP_KINDS]

    def remove(self, nid: str) -> dict[str, Any] | None:
        n = self.nodes.pop(nid, None)
        for key in [k for k in self.edges if nid in k]:
            del self.edges[key]
        return n

    def out(self) -> dict[str, Any]:
        """The graph, pruned to MAX_NODES / MAX_EDGES keeping the most connected components."""
        total_nodes = len(self.nodes) + len(self.dropped_nodes)
        total_edges = len(self.edges) + len(self.dropped_edges)
        order = {nid: i for i, nid in enumerate(self.nodes)}
        degree = dict.fromkeys(self.nodes, 0)
        for s, t in self.edges:
            degree[s] += 1
            degree[t] += 1
        ranked = sorted(self.nodes, key=lambda nid: (-degree[nid], order[nid]))
        keep = set(ranked[:MAX_NODES])
        edges = [e for k, e in self.edges.items() if k[0] in keep and k[1] in keep]
        if len(edges) > MAX_EDGES:  # declared edges first, then edges between the busiest nodes
            edges.sort(key=lambda e: (e["basis"] != "declared", -(degree[e["source"]] + degree[e["target"]])))
            edges = edges[:MAX_EDGES]
        nodes = [n for nid, n in self.nodes.items() if nid in keep]
        truncated = self.truncated or len(nodes) < total_nodes or len(edges) < total_edges
        out: dict[str, Any] = {
            "nodes": nodes,
            "edges": edges,
            "auth": list(self.auth.values()),
            "jobs": self.jobs[:20],
            "tooling": self.tooling[:20],
            "sources": sorted(self.sources)[:60],
            "truncated": truncated,
            "total_nodes": total_nodes,
            "total_edges": total_edges,
        }
        if truncated:
            out["truncation"] = {
                "rule": "most_connected",
                "shown_nodes": len(nodes),
                "shown_edges": len(edges),
                "label": f"Showing the {len(nodes)} most connected of {total_nodes} components "
                f"and {len(edges)} of {total_edges} connections",
            }
        return out


def _dirname(path: str) -> str:
    d = posixpath.dirname(path)
    return d or "."


def _under(path: str, root: str | None) -> bool:
    return root in (None, ".", "") or path == root or path.startswith(root.rstrip("/") + "/")


def _env_names(value: Any) -> list[str]:
    if isinstance(value, dict):
        return [str(k) for k in value]
    if isinstance(value, list):
        out = []
        for item in value:
            if isinstance(item, str):
                out.append(item.split("=", 1)[0].strip())
            elif isinstance(item, dict) and item.get("name"):
                out.append(str(item["name"]))
        return out
    return []


def _ports(value: Any) -> list[int]:
    out: list[int] = []
    for p in value if isinstance(value, list) else []:
        if isinstance(p, dict):
            raw = p.get("containerPort") or p.get("target") or p.get("port")
        else:
            raw = str(p).split("/")[0].split(":")[-1]
        try:
            n = int(str(raw))
        except (TypeError, ValueError):
            continue
        if 0 < n < 65536 and n not in out:
            out.append(n)
    return out[:8]


# --- sources --------------------------------------------------------------------------------


def _env_pairs(value: Any) -> list[tuple[str, str | None]]:
    """(name, literal value) pairs. Values are only used to resolve references to other components and
    are never stored in the graph."""
    out: list[tuple[str, str | None]] = []
    if isinstance(value, dict):
        out = [(str(k), str(v) if isinstance(v, str | int) else None) for k, v in value.items()]
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, str):
                k, _, v = item.partition("=")
                out.append((k.strip(), v.strip() if v else None))
            elif isinstance(item, dict) and item.get("name"):
                v = item.get("value")
                out.append((str(item["name"]), str(v) if isinstance(v, str | int) else None))
    return out


def _named_volumes(vols: Any) -> bool:
    for v in vols if isinstance(vols, list) else []:
        if isinstance(v, str) and not v.startswith((".", "/", "~", "$")) and ":" in v:
            return True
        if isinstance(v, dict) and v.get("type") == "volume" and v.get("source"):
            return True
    return False


def _is_one_off(name: str, svc: dict[str, Any]) -> bool:
    restart = str(svc.get("restart") or "").strip("\"'").lower()
    if ONE_OFF_NAME.search(name.lower()) and (restart in ("no", "on-failure", "") or svc.get("profiles")):
        return True
    profiles = [str(p).lower() for p in svc.get("profiles") or [] if isinstance(svc.get("profiles"), list)]
    return restart == "no" and any(ONE_OFF_NAME.search(p) for p in profiles)


def _compose_order(path: str) -> tuple[int, int, int, str]:
    base = posixpath.basename(path).lower()
    main = re.fullmatch(r"(docker-)?compose\.ya?ml", base) is not None
    return (bool(COMPOSE_TEST.search(path.lower())), path.count("/"), not main, path)


EnvVal = tuple[str, str, str, str]  # (node id, env name, literal value, path)


def _compose(g: _Graph, snap: Snapshot, env_refs: list[tuple[str, str, str]], env_vals: list[EnvVal]) -> None:
    files = [
        f
        for f in snap.text_files()
        if re.fullmatch(
            r"(docker-)?compose([.\-_][\w.-]+)?\.ya?ml|docker-stack\.ya?ml", posixpath.basename(f.path).lower()
        )
    ]
    for f in sorted(files, key=lambda f: _compose_order(f.path)):
        docs = _load_yaml_docs(f.text or "")
        services = docs[0].get("services") if docs and isinstance(docs[0], dict) else None
        if not isinstance(services, dict):
            continue
        if COMPOSE_TEST.search(f.path.lower()):  # test / CI compose files never shape the production topology
            for name, svc in services.items():
                if isinstance(svc, dict) and _slug(str(name)) not in g.nodes:
                    _tooling(g, str(name), "Test harness (test Compose file)", f.path)
            continue
        ids: dict[str, str] = {}
        for name, svc in services.items():
            if not isinstance(svc, dict):
                continue
            image = str(svc.get("image") or "")
            if image and DEV_ONLY_IMAGES.search(image.lower()):
                continue
            if _is_one_off(str(name), svc):
                if not any(j["name"] == str(name) for j in g.jobs):
                    g.jobs.append({"name": str(name), "kind": "One-off job (Compose)", "evidence": [{"path": f.path}]})
                continue
            build = svc.get("build")
            cls = _classify_image(image) if image and not build else None
            if cls:
                kind, tech = cls
                existing = _slug(str(name)) if _slug(str(name)) in g.nodes else g.find_tech(kind, tech)
                nid = existing or g.node(str(name), kind, tech, f.path, origin="compose")
                if existing:
                    g._ev(g.nodes[existing], f.path)
            else:
                root = None
                if isinstance(build, str):
                    root = posixpath.normpath(posixpath.join(_dirname(f.path), build))
                elif isinstance(build, dict) and build.get("context"):
                    root = posixpath.normpath(posixpath.join(_dirname(f.path), str(build["context"])))
                cmd = json.dumps(svc.get("command") or "").lower()
                kind = "worker" if re.search(r"worker|celery|queue|consumer", f"{name} {cmd}") else "service"
                if re.search(r"\bbeat\b|cron|schedul", f"{name} {cmd}"):
                    kind = "cron"
                nid = g.node(str(name), kind, image or "Application container", f.path, origin="compose", root=root)
                if nid and image and g.nodes[nid].get("image") is None:
                    g.nodes[nid]["image"] = image[:120]
                if nid and svc.get("command"):
                    g.nodes[nid].setdefault("_cmd", cmd)
            if not nid:
                continue
            ids[str(name)] = nid
            n = g.nodes[nid]
            n["ports"] = sorted({*n["ports"], *_ports(svc.get("ports") or svc.get("expose"))})
            n["healthcheck"] = bool(svc.get("healthcheck")) or n.get("healthcheck") or False
            deploy = svc.get("deploy") if isinstance(svc.get("deploy"), dict) else {}
            if isinstance(deploy.get("replicas"), int):
                n["replicas"] = deploy["replicas"]
            if _named_volumes(svc.get("volumes")):
                n["stateful"] = True
                if n["kind"] not in APP_KINDS:
                    n["persistent_volume"] = True
            for env, val in _env_pairs(svc.get("environment")):
                env_refs.append((nid, env, f.path))
                if val:
                    env_vals.append((nid, env, val, f.path))
        for name, svc in services.items():
            if not isinstance(svc, dict) or str(name) not in ids:
                continue
            deps = svc.get("depends_on") or []
            for dep in deps if isinstance(deps, list) else list(deps) if isinstance(deps, dict) else []:
                if str(dep) in ids:
                    g.edge(ids[str(name)], ids[str(dep)], "depends_on", "declared", f.path)
            for link in svc.get("links") or []:
                target = str(link).split(":")[0]
                if target in ids:
                    g.edge(ids[str(name)], ids[target], "depends_on", "declared", f.path)


def _tooling(g: _Graph, name: str, reason: str, path: str) -> None:
    if not any(t["name"] == name for t in g.tooling):
        g.tooling.append({"name": name[:80], "kind": "tooling", "reason": reason, "evidence": [{"path": path}]})


def _kubernetes(g: _Graph, snap: Snapshot, env_refs: list[tuple[str, str, str]], env_vals: list[EnvVal]) -> bool:
    hpa: set[str] = set()
    found = False
    ingresses: list[tuple[str, list[str]]] = []
    k8s_services: list[tuple[str, dict[str, Any]]] = []
    pod_labels: list[tuple[str, dict[str, Any]]] = []
    config_hosts: dict[str, set[str]] = {}  # Secret / ConfigMap name -> hosts its values point at
    config_refs: list[tuple[str, str, str]] = []  # (workload node id, Secret / ConfigMap name, path)
    for f in snap.text_files():
        if not f.path.endswith((".yml", ".yaml")) or "kind:" not in (f.text or ""):
            continue
        for doc in _load_yaml_docs(f.text or ""):
            if not isinstance(doc, dict) or not isinstance(doc.get("kind"), str):
                continue
            kind = doc["kind"]
            meta = doc.get("metadata") if isinstance(doc.get("metadata"), dict) else {}
            name = str(meta.get("name") or "workload")
            spec = doc.get("spec") if isinstance(doc.get("spec"), dict) else {}
            if kind == "HorizontalPodAutoscaler":
                ref = spec.get("scaleTargetRef") if isinstance(spec.get("scaleTargetRef"), dict) else {}
                hpa.add(_slug(str(ref.get("name") or "")))
                continue
            if kind == "Service":
                sel = spec.get("selector") if isinstance(spec.get("selector"), dict) else {}
                k8s_services.append((name, sel))
                continue
            if kind in ("Secret", "ConfigMap"):
                # only host-like values are kept, to resolve references to other components
                for key in ("stringData", "data"):
                    for k, v in (doc.get(key) or {}).items() if isinstance(doc.get(key), dict) else []:
                        if isinstance(v, str) and re.search(r"host|url|uri|addr", str(k), re.I):
                            parsed = _host_of(v)
                            if parsed and "." not in parsed[0]:
                                config_hosts.setdefault(_slug(name), set()).add(_slug(parsed[0]))
                continue
            if kind == "Ingress":
                backends = re.findall(
                    r"'name':\s*'([^']+)'", str(spec.get("rules") or spec.get("defaultBackend") or "")
                )
                ingresses.append((f.path, backends))
                continue
            if kind not in ("Deployment", "StatefulSet", "DaemonSet", "CronJob", "Job"):
                continue
            found = True
            pod = spec
            if kind == "CronJob":
                pod = (
                    ((spec.get("jobTemplate") or {}).get("spec") or {})
                    if isinstance(spec.get("jobTemplate"), dict)
                    else {}
                )
            template = pod.get("template") if isinstance(pod.get("template"), dict) else {}
            pspec = template.get("spec") if isinstance(template.get("spec"), dict) else {}
            containers = [c for c in pspec.get("containers") or [] if isinstance(c, dict)]
            image = str(containers[0].get("image") or "") if containers else ""
            cls = _classify_image(image) if image else None
            if kind == "Job" and not cls:  # one-off Job (migration, seed): a job, not a long-running component
                if not any(j["name"] == name for j in g.jobs):
                    g.jobs.append({"name": name, "kind": "Kubernetes Job", "evidence": [{"path": f.path}]})
                continue
            if cls:
                nid = g.node(name, cls[0], cls[1], f.path, origin="kubernetes")
            else:
                nkind = (
                    "cron"
                    if kind in ("CronJob", "Job")
                    else ("worker" if re.search(r"worker|consumer", name) else "service")
                )
                nid = g.node(name, nkind, image or "Container image", f.path, origin="kubernetes")
                if kind == "CronJob":
                    g.jobs.append(
                        {
                            "name": name,
                            "kind": "Kubernetes CronJob",
                            "schedule": str(spec.get("schedule") or ""),
                            "evidence": [{"path": f.path}],
                        }
                    )
            if not nid:
                continue
            n = g.nodes[nid]
            if image and not cls and n.get("image") is None:
                n["image"] = image[:120]
            meta_t = template.get("metadata") if isinstance(template.get("metadata"), dict) else {}
            if isinstance(meta_t.get("labels"), dict):
                pod_labels.append((nid, meta_t["labels"]))
            if kind in ("Deployment", "StatefulSet"):
                n["replicas"] = spec.get("replicas") if isinstance(spec.get("replicas"), int) else 1
            n["healthcheck"] = any(c.get("readinessProbe") or c.get("livenessProbe") for c in containers) or bool(
                n.get("healthcheck")
            )
            for c in containers:
                n["ports"] = sorted({*n["ports"], *_ports(c.get("ports"))})
                for env, val in _env_pairs(c.get("env")):
                    env_refs.append((nid, env, f.path))
                    if val:
                        env_vals.append((nid, env, val, f.path))
            if kind == "StatefulSet" or "persistentVolumeClaim" in str(pspec.get("volumes") or ""):
                n["stateful"] = True
            refs = re.findall(
                r"'(?:secretKeyRef|configMapKeyRef|secretRef|configMapRef|configMap|secret)':\s*\{[^{}]*?'(?:name|secretName)':\s*'([^']+)'",
                str([pspec.get("volumes"), [(c.get("env"), c.get("envFrom")) for c in containers]]),
            )
            config_refs += [(nid, r, f.path) for r in dict.fromkeys(refs)]
    for svc_name, sel in k8s_services:
        for nid, labels in pod_labels:
            if sel and all(labels.get(k) == v for k, v in sel.items()):
                g.k8s_services.setdefault(_slug(svc_name), nid)
                break
    # A workload mounting / reading a Secret or ConfigMap that names another component (service binding,
    # DB host) depends on that component.
    for src, ref, path in config_refs:
        for host in {_slug(ref), *config_hosts.get(_slug(ref), set())}:
            dst = g.k8s_services.get(host) or (host if host in g.nodes else None)
            if dst and dst != src and src in g.nodes and g.nodes[dst]["kind"] in DATA_KINDS:
                g.edge(src, dst, "uses", "declared", path)
    for nid in hpa:
        if nid in g.nodes:
            g.nodes[nid]["autoscaled"] = True
    for path, backends in ingresses:
        ing = g.node("Ingress", "ingress", "Kubernetes Ingress", path, origin="kubernetes")
        for b in backends:
            target = _slug(b)
            if target in g.nodes:
                g.edge(ing, target, "routes", "declared", path)
    return found


def _serverless(g: _Graph, snap: Snapshot) -> None:
    for f in snap.text_files():
        base = posixpath.basename(f.path).lower()
        if base in ("serverless.yml", "serverless.yaml"):
            docs = _load_yaml_docs(f.text or "")
            doc = docs[0] if docs and isinstance(docs[0], dict) else {}
            functions = doc.get("functions") if isinstance(doc.get("functions"), dict) else {}
            for fname, fn in functions.items():
                if not isinstance(fn, dict):
                    continue
                events = fn.get("events") if isinstance(fn.get("events"), list) else []
                nid = g.node(
                    str(fname), "function", "Serverless function", f.path, origin="serverless", root=_dirname(f.path)
                )
                for ev in events:
                    if not isinstance(ev, dict):
                        continue
                    etype = next(iter(ev), "")
                    if etype in ("http", "httpApi"):
                        gw = g.node("API Gateway", "ingress", "Amazon API Gateway", f.path, origin="serverless")
                        g.edge(gw, nid, "routes", "declared", f.path)
                    elif etype == "schedule":
                        g.jobs.append(
                            {"name": str(fname), "kind": "Scheduled function", "evidence": [{"path": f.path}]}
                        )
                        sched = g.node("Scheduler", "cron", "Scheduled trigger", f.path, origin="serverless")
                        g.edge(sched, nid, "triggers", "declared", f.path)
                    elif etype == "sqs":
                        q = g.data("queue", "SQS", "SQS queue", f.path)
                        g.edge(q, nid, "triggers", "declared", f.path)
                    elif etype == "s3":
                        s3 = g.data("storage", "Object storage", "Object storage", f.path)
                        g.edge(s3, nid, "triggers", "declared", f.path)
                    elif etype == "stream":
                        db = g.data("database", "DynamoDB", "DynamoDB", f.path)
                        g.edge(db, nid, "triggers", "declared", f.path)
                for env in _env_names(fn.get("environment")):
                    _env_to_node(g, nid, env, f.path)
            _cfn_resources(
                g, doc.get("resources", {}).get("Resources") if isinstance(doc.get("resources"), dict) else None, f.path
            )
            provider = doc.get("provider") if isinstance(doc.get("provider"), dict) else {}
            for env in _env_names(provider.get("environment")):
                for fn_id in [
                    n["id"] for n in g.nodes.values() if n["kind"] == "function" and n["evidence"][0]["path"] == f.path
                ]:
                    _env_to_node(g, fn_id, env, f.path)
        elif base in ("template.yaml", "template.yml") and "AWS::Serverless" in (f.text or ""):
            # SAM templates use CloudFormation intrinsic tags (!Ref); a tolerant regex pass is enough.
            for m in re.finditer(r"(?m)^  (\w+):\s*\n\s+Type:\s*AWS::Serverless::Function", f.text or ""):
                g.node(m.group(1), "function", "Serverless function", f.path, origin="sam", root=_dirname(f.path))
            for m in re.finditer(r"(?m)^  (\w+):\s*\n\s+Type:\s*(AWS::\w+::\w+)", f.text or ""):
                _cfn_resources(g, {m.group(1): {"Type": m.group(2)}}, f.path)


def _cfn_resources(g: _Graph, resources: Any, path: str) -> None:
    if not isinstance(resources, dict):
        return
    for _rname, res in resources.items():
        rtype = str(res.get("Type") if isinstance(res, dict) else "")
        if rtype in ("AWS::DynamoDB::Table", "AWS::Serverless::SimpleTable"):
            g.data("database", "DynamoDB", "DynamoDB", path)
        elif rtype == "AWS::SQS::Queue":
            g.data("queue", "SQS", "SQS queue", path)
        elif rtype == "AWS::S3::Bucket":
            g.data("storage", "Object storage", "Object storage", path)
        elif rtype == "AWS::SNS::Topic":
            g.data("queue", "SNS", "SNS topic", path)
        elif rtype.startswith("AWS::RDS::"):
            g.data("database", "Relational database (RDS)", "Relational database", path)


def _procfile(g: _Graph, snap: Snapshot) -> dict[str, str]:
    procs: dict[str, str] = {}
    for f in snap.by_name("Procfile"):
        for m in re.finditer(r"(?m)^([\w-]+):\s*(.+)$", f.text or ""):
            ptype, cmd = m.group(1), m.group(2).lower()
            if ptype == "release":
                continue
            kind = (
                "service"
                if ptype == "web"
                else ("cron" if re.search(r"clock|beat|schedul|cron", f"{ptype} {cmd}") else "worker")
            )
            nid = g.node(ptype, kind, "Procfile process", f.path, origin="procfile", root=_dirname(f.path))
            if nid:
                procs[nid] = cmd
    return procs


# Docker base image -> language / runtime. First matching FROM wins (build stages usually name the toolchain).
BASE_IMAGE_LANG: list[tuple[str, str]] = [
    (r"(^|/)(golang|go)(:|$)|tinygo", "Go"),
    (r"(^|/)(node|bun|deno)(:|$)", "Node.js"),
    (r"(^|/)(python|pypy)(:|$)|/python\d|uv:|miniconda|anaconda", "Python"),
    (r"temurin|openjdk|(^|/)(maven|gradle|amazoncorretto|corretto|jdk|jre|ibm-semeru\w*|sapmachine)(:|$)", "Java"),
    (r"mcr\.microsoft\.com/dotnet|(^|/)dotnet", ".NET (C#)"),
    (r"(^|/)ruby(:|$)", "Ruby"),
    (r"(^|/)php(:|$)|php-fpm", "PHP"),
    (r"(^|/)rust(:|$)", "Rust"),
    (r"(^|/)elixir(:|$)", "Elixir"),
]
MANIFEST_LANG: list[tuple[str, str]] = [
    (r"go\.mod$", "Go"),
    (r"package\.json$", "Node.js"),
    (r"requirements[\w.-]*\.(txt|in)$|pyproject\.toml$|pipfile$|setup\.py$", "Python"),
    (r"pom\.xml$|build\.gradle(\.kts)?$", "Java"),
    (r"\.csproj$|\.sln$", ".NET (C#)"),
    (r"gemfile$", "Ruby"),
    (r"composer\.json$", "PHP"),
    (r"cargo\.toml$", "Rust"),
]
GENERIC_TECH = ("Application container", "Container image", "Procfile process", "Application")


def _base_language(dockerfile: str) -> str | None:
    stages: set[str] = set()
    for m in re.finditer(r"(?mi)^\s*FROM\s+(?:--\S+\s+)*(\S+)(?:\s+AS\s+(\S+))?", dockerfile):
        image = m.group(1).lower()
        if image not in stages:
            for pat, lang in BASE_IMAGE_LANG:
                if re.search(pat, image.split("@")[0]):
                    return lang
        if m.group(2):
            stages.add(m.group(2).lower())
    return None


def _link_roots(g: _Graph, snap: Snapshot) -> None:
    """Give orchestrator-defined components (Kubernetes, Helm, Compose images) a source directory: the
    directory whose name matches the component or its image and that holds a Dockerfile or manifest."""
    dirs: set[str] = set()
    for f in snap.text_files():
        base = posixpath.basename(f.path).lower()
        if base.startswith("dockerfile") or base in MANIFESTS or base.endswith(".csproj"):
            dirs.add(_dirname(f.path))
    for n in g.apps():
        if n.get("root") is not None:
            continue
        keys = {_slug(n["name"])}
        image = str(n.get("image") or "")
        if image:
            keys.add(_slug(image.split("@")[0].rsplit("/", 1)[-1].split(":")[0]))
        best: str | None = None
        for d in dirs:
            parts = d.split("/")
            for i, part in enumerate(parts):
                if _slug(part) in keys and not TOOLING_ROOT.search("/".join(parts[: i + 1]) + "/"):
                    cand = "/".join(parts[: i + 1])
                    if best is None or (cand.count("/"), cand) < (best.count("/"), best):
                        best = cand
                    break
        if best:
            n["root"] = best


def _dockerfiles(g: _Graph, snap: Snapshot) -> None:
    for f in sorted(snap.text_files(), key=lambda f: f.path):
        if not posixpath.basename(f.path).lower().startswith("dockerfile"):
            continue
        root = _dirname(f.path)
        text = f.text or ""
        ports = [int(p) for p in re.findall(r"(?mi)^\s*EXPOSE\s+(\d+)", text)]
        targets = [n for n in g.apps() if n.get("root") == root]
        if not targets:
            targets = [g.nodes[o] for o in _owner(g, f.path) if g.nodes[o].get("root") not in (None, ".")]
        if not targets and not g.apps():
            name = "app" if root == "." else posixpath.basename(root)
            nid = g.node(name, "service", "Application container", f.path, origin="dockerfile", root=root)
            targets = [g.nodes[nid]] if nid else []
        lang = _base_language(text)
        for target in targets:
            g._ev(target, f.path)
            target["ports"] = sorted({*target["ports"], *ports})
            if lang and not target.get("language"):
                target["language"] = lang
            if re.search(r"(?mi)^\s*HEALTHCHECK\s+(?!NONE)", text):
                target["healthcheck"] = True
            elif target.get("healthcheck") is None:
                target["healthcheck"] = False


def _workspaces(g: _Graph, snap: Snapshot) -> None:
    """Monorepo layout: apps/*, services/*, functions/* with their own manifest are components."""
    roots: dict[str, str] = {}
    for f in snap.text_files():
        parts = f.path.split("/")
        if (
            len(parts) == 3
            and parts[0] in ("apps", "services", "functions", "workers")
            and parts[2].lower() in MANIFESTS
        ):
            roots.setdefault(f"{parts[0]}/{parts[1]}", f.path)
    for root, path in sorted(roots.items()):
        if any(n.get("root") == root for n in g.nodes.values()):
            continue
        text = snap.get(path) or ""
        kind = "service"
        if FRONTEND_FW.search(text) and not SERVER_FW.search(text):
            kind = "frontend"
        elif root.startswith("workers/") or "worker" in root:
            kind = "worker"
        elif root.startswith("functions/"):
            kind = "function"
        g.node(posixpath.basename(root), kind, _tech_of(text), path, origin="workspace", root=root)


def _tech_of(manifest: str) -> str:
    for pat, label in (
        (r"[\"']next[\"']", "Next.js"),
        (r"@nestjs/core", "NestJS"),
        (r"[\"']express[\"']", "Express"),
        (r"[\"']fastify[\"']", "Fastify"),
        (r"[\"']react[\"']", "React"),
        (r"[\"']vue[\"']", "Vue"),
        (r"@angular/core", "Angular"),
        (r"(?m)^\s*\"?fastapi", "FastAPI"),
        (r"(?m)^\s*\"?django", "Django"),
        (r"(?m)^\s*\"?flask", "Flask"),
        (r"spring-boot", "Spring Boot"),
        (r"gin-gonic", "Gin"),
        (r"Microsoft\.AspNetCore|Grpc\.AspNetCore|Sdk=\"Microsoft\.NET\.Sdk\.Web\"", "ASP.NET Core"),
    ):
        if re.search(pat, manifest, re.I):
            return label
    return "Application"


def _root_app(g: _Graph, snap: Snapshot) -> None:
    if g.apps():
        return
    manifest = next((f for f in snap.text_files() if f.path.lower() in MANIFESTS), None)
    if manifest is None:
        return
    text = manifest.text or ""
    kind = "frontend" if FRONTEND_FW.search(text) and not SERVER_FW.search(text) else "service"
    g.node("app", kind, _tech_of(text), manifest.path, origin="manifest", root=".")


def _owner(g: _Graph, path: str) -> list[str]:
    """App nodes whose root contains this manifest path (deepest root wins)."""
    apps = [n for n in g.apps() if n.get("root") not in (None,)]
    matches = [n for n in apps if _under(path, n["root"])]
    if not matches:
        return []
    depth = max(len(str(n["root"]).split("/")) if n["root"] != "." else 0 for n in matches)
    return [n["id"] for n in matches if (len(str(n["root"]).split("/")) if n["root"] != "." else 0) == depth]


def _ai_node(g: _Graph, label: str, cloud: str | None, path: str, origin: str) -> str:
    return g.node(label, "ai", f"{label} (AI model API)", path, origin=origin, ai_provider=cloud)


def _env_to_node(g: _Graph, src: str, env: str, path: str) -> None:
    name = env.upper()
    for pat, kind, tech, display in ENV_TECH:
        if re.search(pat, name):
            g.edge(src, g.data(kind, tech, display, path, env), "uses", "inferred", path)
            return
    for _dep, env_pat, label, cloud in AI_SERVICES:
        if re.search(env_pat, name):
            g.edge(src, _ai_node(g, label, cloud, path, "env"), "calls", "inferred", path)
            return
    for _dep, env_pat, label in EXTERNALS:
        if re.search(env_pat, name.lower()) and re.search(r"_(KEY|TOKEN|SECRET|URL|ID|DSN|SID)", name):
            ext = g.node(label, "external", "SaaS API", path, origin="env")
            g.edge(src, ext, "calls", "inferred", path)
            return


def _toml_names(text: str) -> list[str]:
    try:
        doc = tomllib.loads(text)
    except (tomllib.TOMLDecodeError, ValueError):
        return []
    out: list[str] = []
    project = doc.get("project") if isinstance(doc.get("project"), dict) else {}
    specs = list(project.get("dependencies") or [])
    for extra in (project.get("optional-dependencies") or {}).values():
        specs += list(extra or [])
    out += [re.split(r"[\s<>=!~;\[(]", str(x), maxsplit=1)[0] for x in specs]
    tool = doc.get("tool") if isinstance(doc.get("tool"), dict) else {}
    poetry = tool.get("poetry") if isinstance(tool.get("poetry"), dict) else {}
    for key in ("dependencies", "dev-dependencies"):
        out += list(poetry[key].keys()) if isinstance(poetry.get(key), dict) else []
    for key in ("dependencies", "dev-dependencies", "build-dependencies"):  # Cargo.toml
        out += list(doc[key].keys()) if isinstance(doc.get(key), dict) else []
    return out


def dependency_names(path: str, text: str) -> list[str]:
    """Package NAMES declared in a dependency manifest (lower case). Repository, homepage, bugs and tarball
    URLs and the project's own module path are never returned."""
    base = posixpath.basename(path).lower()
    names: list[str] = []
    if base in ("package.json", "composer.json"):
        try:
            doc = json.loads(text)
        except ValueError:
            return []
        if isinstance(doc, dict):
            for key in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies", "require"):
                if isinstance(doc.get(key), dict):
                    names += [str(k) for k in doc[key]]
    elif base.startswith("requirements") or base == "pipfile":
        for line in text.splitlines():
            line = line.split("#", 1)[0].strip()
            if not line or line.startswith(("-", "[")) or "://" in line:
                continue
            names.append(re.split(r"[\s<>=!~;\[(]", line, maxsplit=1)[0])
    elif base in ("pyproject.toml", "cargo.toml"):
        names = _toml_names(text)
    elif base == "go.mod":
        for m in re.finditer(r"(?m)^(?:require\s+)?\s*([a-z0-9.-]+\.[a-z]{2,}/[\w./-]+)\s+v\d", text):
            names.append(m.group(1))
    elif base == "pom.xml":
        for dep in re.findall(r"<dependency>(.*?)</dependency>", text, re.S):
            gid = re.search(r"<groupId>\s*([^<\s]+)", dep)
            aid = re.search(r"<artifactId>\s*([^<\s]+)", dep)
            if aid:
                names.append(f"{gid.group(1) if gid else ''}:{aid.group(1)}".lstrip(":"))
    elif base.startswith("build.gradle"):
        for m in re.finditer(
            r"(?m)^\s*(?:implementation|api|compileOnly|runtimeOnly|testImplementation|compile|annotationProcessor)"
            r"\s*\(?\s*[\"']([\w.-]+):([\w.-]+)",
            text,
        ):
            names.append(f"{m.group(1)}:{m.group(2)}")
    elif base == "gemfile":
        names = re.findall(r"""(?m)^\s*gem\s+["']([\w.-]+)["']""", text)
    elif base.endswith(".csproj"):
        names = re.findall(r"""<PackageReference\s+Include=["']([\w.-]+)["']""", text)
    return [n.lower() for n in names if n][:500]


def _match_name(pat: str, name: str) -> bool:
    """SDK pattern against one package name, anchored to name segment boundaries."""
    if pat.startswith("^"):
        return re.search(pat, name) is not None
    # Go module / Maven coordinates: drop the code-hosting host so a hosting domain never means its API.
    short = re.sub(r"^(github\.com|gitlab\.com|bitbucket\.org|golang\.org/x)/", "", name)
    return re.search(rf"(?:^|[/@:._-])(?:{pat})", short) is not None


def _is_manifest(path: str) -> bool:
    base = posixpath.basename(path).lower()
    return (
        base in MANIFESTS
        or base.endswith(".csproj")
        or re.fullmatch(r"requirements[\w.-]*\.(txt|in)", base) is not None
        or (posixpath.basename(posixpath.dirname(path)).lower() == "requirements" and base.endswith((".txt", ".in")))
    )


def _dependencies(g: _Graph, snap: Snapshot) -> None:
    primary = g.apps()[0]["id"] if g.apps() else ""
    for f in snap.text_files():
        if not _is_manifest(f.path):
            continue
        text = (f.text or "").lower()
        owners = _owner(g, f.path) or ([primary] if primary and f.path.count("/") == 0 else [])
        base = posixpath.basename(f.path).lower()
        if base.endswith(".txt") and snap.get(f.path[: -len(".txt")] + ".in") is not None:
            continue  # pip-compiled lock file: the direct dependencies live in requirements.in
        names = dependency_names(f.path, f.text or "")
        for o in owners:
            n = g.nodes[o]
            tech = _tech_of(f.text or "")
            if tech != "Application" and not n.get("framework"):
                n["framework"] = tech
            for pat, lang in MANIFEST_LANG:
                if re.search(pat, f.path.lower()) and not n.get("manifest_language"):
                    n["manifest_language"] = lang
            if any(GRPC_DEPS.match(x) for x in names):
                n["protocol"] = "gRPC"
        for pat, kind, tech, display in DEP_TECH:
            if re.search(pat, text):
                nid = g.data(kind, tech, display, f.path)
                for o in owners:
                    g.edge(o, nid, "uses", "inferred", f.path)
        for dep_pat, _env, label, cloud in AI_SERVICES:
            if any(_match_name(dep_pat, x) for x in names):
                nid = _ai_node(g, label, cloud, f.path, "dependency")
                for o in owners:
                    g.edge(o, nid, "calls", "inferred", f.path)
        for dep_pat, _env, label in EXTERNALS:
            if any(_match_name(dep_pat, x) for x in names):
                nid = g.node(label, "external", "SaaS API", f.path, origin="dependency")
                for o in owners:
                    g.edge(o, nid, "calls", "inferred", f.path)
        for pat, approach in AUTH:
            if re.search(pat, text):
                a = g.auth.setdefault(approach, {"approach": approach, "evidence": []})
                if len(a["evidence"]) < MAX_EVIDENCE and {"path": f.path} not in a["evidence"]:
                    a["evidence"].append({"path": f.path})
        m = CRON_DEPS.search(text)
        if m:
            g.jobs.append(
                {"name": m.group(0).strip("\"'"), "kind": "Scheduler / job library", "evidence": [{"path": f.path}]}
            )


def _env_files(g: _Graph, snap: Snapshot, env_refs: list[tuple[str, str, str]]) -> None:
    primary = g.apps()[0]["id"] if g.apps() else ""
    for f in snap.text_files():
        if not ENV_EXAMPLES.search(f.path):
            continue
        owners = _owner(g, f.path) or ([primary] if primary else [])
        for m in re.finditer(r"(?m)^\s*(?:export\s+)?([A-Z][A-Z0-9_]{2,})\s*=", f.text or ""):
            for o in owners:
                env_refs.append((o, m.group(1), f.path))
    for src, env, path in env_refs:
        if src in g.nodes and g.nodes[src]["kind"] in APP_KINDS:
            _env_to_node(g, src, env, path)


ENV_ADDR_NAME = re.compile(
    r"(ADDR|ADDRESS|HOST|HOSTNAME|URL|URI|ENDPOINT|SERVICE|SERVER|DSN|TARGET|UPSTREAM|BACKEND|API)S?$"
)
HOST_RE = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*")


def _host_of(value: str) -> tuple[str, bool] | None:
    """Host name in an env value like ``svc:3550``, ``http://svc/api`` or ``redis://user@svc:6379/0``; the
    flag tells whether the value carried a scheme or a port (a strong sign it is an address)."""
    v = value.strip().strip("\"'").lower()
    if not v or "${" in v or "{{" in v or " " in v:
        return None
    strong = "://" in v
    v = v.split("://", 1)[-1].split("/", 1)[0].split("?", 1)[0].split(",", 1)[0]
    v = v.rsplit("@", 1)[-1]
    host, _, port = v.partition(":")
    if port:
        if not port.isdigit():
            return None
        strong = True
    if not HOST_RE.fullmatch(host):
        return None
    m = re.match(r"^([a-z0-9-]+)(\.[a-z0-9-]+)?\.svc(\.cluster\.local)?$", host)
    if m:
        return m.group(1), True
    return host, strong


def _service_edges(g: _Graph, env_vals: list[EnvVal]) -> None:
    """Edges from env values that point at another component, e.g. ``CART_SERVICE_ADDR=cartservice:7070``.
    Values are matched against component / Kubernetes Service / Compose service names and then dropped."""
    hosts: dict[str, str] = {}
    for nid, n in g.nodes.items():
        hosts.setdefault(nid, nid)
        hosts.setdefault(_slug(str(n["name"])), nid)
    for svc, nid in g.k8s_services.items():
        hosts.setdefault(svc, nid)
    for src, env, val, path in env_vals:
        parsed = _host_of(val)
        if src not in g.nodes or parsed is None:
            continue
        host, strong = parsed
        if not strong and not ENV_ADDR_NAME.search(env.upper()):
            continue
        dst = hosts.get(_slug(host)) if "." not in host else None
        if not dst or dst == src or dst not in g.nodes:
            continue
        g.edge(src, dst, "uses" if g.nodes[dst]["kind"] in DATA_KINDS else "calls", "declared", path)
        e = g.edges.get((src, dst))
        if e is not None:
            for ev in e["evidence"]:
                if ev.get("path") == path and "env" not in ev:
                    ev["env"] = env  # the variable NAME only; its value is never stored
                    break
            if g.nodes[dst].get("protocol") == "gRPC":
                e["protocol"] = "gRPC"


def _finalize_tech(g: _Graph, snap: Snapshot) -> None:
    """Per-component language / framework / protocol from the component's own directory."""
    protos = [f.path for f in snap.text_files() if f.path.endswith(".proto")]
    for n in g.apps():
        root = n.get("root")
        lang = n.get("language") or n.get("manifest_language")
        if root not in (None, ".") and any(_under(p, root) for p in protos):
            n["protocol"] = "gRPC"
        if lang:
            n["language"] = lang
        n.pop("manifest_language", None)
        tech = str(n.get("tech") or "")
        generic = tech in GENERIC_TECH or tech == n.get("image") or tech == n["name"]
        label = n.get("framework") or lang
        if generic and label:
            n["tech"] = f"{label} (gRPC)" if n.get("protocol") == "gRPC" else str(label)
    for e in g.edges.values():
        if e["kind"] == "calls" and g.nodes.get(e["target"], {}).get("protocol") == "gRPC":
            e["protocol"] = "gRPC"


def _is_tooling(snap: Snapshot, n: dict[str, Any]) -> str | None:
    name = str(n["name"]).lower()
    if TOOLING_NAME.search(name):
        return "Load generator / test tool (by name)"
    if TOOLING_IMAGE.search(str(n.get("image") or n.get("tech") or "").lower()):
        return "Load generator / test tool (by image)"
    root = n.get("root")
    if root not in (None, ".", ""):
        if TOOLING_ROOT.search(str(root) + "/"):
            return "Lives in a test directory"
        if any(snap.get(f"{root}/{x}") is not None for x in TOOLING_FILES):
            return "Load-test script (locust / k6 / artillery)"
    return None


def _split_tooling(g: _Graph, snap: Snapshot) -> None:
    """Load generators and test harnesses are not part of the production (target) architecture."""
    for n in list(g.apps()):
        reason = _is_tooling(snap, n)
        if reason:
            g.remove(n["id"])
            _tooling(g, str(n["name"]), reason, n["evidence"][0]["path"])


def _frontend_edges(g: _Graph) -> None:
    fronts = [n for n in g.apps() if n["kind"] == "frontend"]
    backs = [n for n in g.apps() if n["kind"] == "service"]
    for fr in fronts:
        for b in backs[:3]:
            g.edge(fr["id"], b["id"], "calls", "inferred", fr["evidence"][0]["path"])


def _command_tokens(text: str) -> set[str]:
    """Executable names in a command line / Dockerfile CMD (uwsgi, gunicorn, puma, node, ...)."""
    skip = {"bundle", "exec", "python", "python3", "-m", "sh", "-c", "bash", "npm", "run", "yarn", "env"}
    words = re.findall(r"[a-z][\w.-]*", text.lower())
    return {w for w in words if w not in skip and len(w) > 2}


def _dockerfile_cmd(snap: Snapshot, root: str) -> str:
    path = "Dockerfile" if root in (".", "") else f"{root}/Dockerfile"
    text = snap.get(path) or ""
    return " ".join(m.group(1) for m in re.finditer(r"(?mi)^\s*(?:CMD|ENTRYPOINT)\s+(.+)$", text))


def _merge_procfile(g: _Graph, snap: Snapshot, procs: dict[str, str]) -> None:
    """A Procfile process and a Compose / Dockerfile component built from the same directory that run the
    same command (or are the only web process there) are one component."""
    for pid, cmd in procs.items():
        p = g.nodes.get(pid)
        if p is None or p.get("origin") != "procfile":
            continue
        cands = [
            n
            for n in g.apps()
            if n["id"] != pid
            and n.get("origin") != "procfile"
            and n.get("root") == p.get("root")
            and n["kind"] == p["kind"]
        ]
        if not cands:
            continue
        ptok = _command_tokens(cmd)
        same = [n for n in cands if ptok & _command_tokens(str(n.get("_cmd") or _dockerfile_cmd(snap, str(n["root"]))))]
        target = same[0] if same else (cands[0] if len(cands) == 1 and p["kind"] == "service" else None)
        if target is None:
            continue
        for (s, t), e in list(g.edges.items()):
            if pid in (s, t):
                ns, nt = (target["id"] if s == pid else s), (target["id"] if t == pid else t)
                g.edge(ns, nt, e["kind"], e["basis"], e["evidence"][0]["path"])
        for ev in p["evidence"]:
            g._ev(target, ev["path"])
        target.setdefault("merged_from", []).append(f"procfile:{p['name']}")
        g.remove(pid)


SPRING_PROFILE = re.compile(r"(^|/)application-([\w-]+)\.(properties|ya?ml)$")
PROFILE_TECH: list[tuple[str, str]] = [
    (r"postgres|jdbc:postgresql", "PostgreSQL"),
    (r"mysql|mariadb", "MySQL"),
    (r"sqlserver|mssql", "SQL Server"),
    (r"oracle", "Oracle"),
    (r"\bh2\b|jdbc:h2", "H2"),
]


SPRING_DEFAULT = re.compile(r"(^|/)application\.(properties|ya?ml)$")


def _spring_profiles(g: _Graph, snap: Snapshot, env_vals: list[EnvVal]) -> None:
    """Spring ``application-<profile>`` files that each select a different database are alternatives: the
    database nodes are marked as such and connected to the app with dashed ``alternative`` edges; an app with
    an active profile keeps a normal edge to that profile's database. Embedded H2 without a datasource URL in
    ``application.properties`` is the default profile (local runs and tests), not a component to retire."""
    h2 = next((n for n in g.nodes.values() if n["kind"] == "database" and n["tech"] == "H2"), None)
    if h2 is not None:
        defaults = [f for f in snap.text_files() if SPRING_DEFAULT.search(f.path) and "/test/" not in f"/{f.path}"]
        urls = [
            m.group(1).lower()
            for f in defaults
            if (m := re.search(r"(?m)^\s*(?:spring\.datasource\.url|url)\s*[=:]\s*(.+)$", f.text or ""))
        ]
        if defaults and (not urls or any("h2" in u for u in urls)):
            h2["profile"] = "default"
            h2["default_profile"] = True
    profiles: dict[str, str] = {}
    for f in snap.text_files():
        m = SPRING_PROFILE.search(f.path)
        if not m or "/test/" in f"/{f.path}":
            continue
        url = re.search(r"(?m)^\s*(?:spring\.datasource\.url|url)\s*[=:]\s*(.+)$", f.text or "")
        hay = f"{m.group(2)} {url.group(1) if url else ''}".lower()
        tech = next((t for pat, t in PROFILE_TECH if re.search(pat, hay)), None)
        if tech:
            profiles.setdefault(m.group(2).lower(), tech)
    if len(set(profiles.values())) < 2:
        return
    active = {
        src: {p.strip().lower() for p in val.split(",")}
        for src, env, val, _ in env_vals
        if env.upper() == "SPRING_PROFILES_ACTIVE"
    }
    tech_profile = {t: p for p, t in profiles.items()}
    data = [n for n in g.nodes.values() if n["kind"] == "database" and n["tech"] in tech_profile]
    for n in data:
        n["profile"] = tech_profile[n["tech"]]
        n["alternatives"] = sorted(x["id"] for x in data if x["tech"] != n["tech"])
    targets = data + ([h2] if h2 is not None and h2.get("default_profile") else [])
    consumers = sorted({s for (s, t) in g.edges if g.nodes[t] in targets and g.nodes[s]["kind"] in APP_KINDS})
    for (s, t), e in list(g.edges.items()):
        n = g.nodes[t]
        if s not in consumers or n not in targets:
            continue
        chosen = {profiles[p] for p in active.get(s, set()) if p in profiles}
        e["profile"] = n["profile"]
        # Another node of the same tech wired explicitly (e.g. the Kubernetes database) makes this one (e.g. a
        # Compose-only copy) an alternative deployment of the profile.
        twin = e["basis"] == "inferred" and any(
            s2 == s and t2 != t and g.nodes[t2]["tech"] == n["tech"] and e2["basis"] == "declared"
            for (s2, t2), e2 in g.edges.items()
        )
        e["alternative"] = (bool(chosen) and n["tech"] not in chosen) or twin
        if e["alternative"]:
            e["kind"] = "alternative"
            e["basis"] = "inferred"
    # Profile datastores the app is not wired to (e.g. Compose-only MySQL / PostgreSQL): dashed alternatives.
    for s in consumers:
        chosen = {profiles[p] for p in active.get(s, set()) if p in profiles}
        for n in data:
            if (s, n["id"]) in g.edges:
                continue
            path = str((n.get("evidence") or [{}])[0].get("path") or "")
            g.edge(s, n["id"], "alternative", "inferred", path)
            e = g.edges.get((s, n["id"]))
            if e is not None:
                e["profile"] = n["profile"]
                e["alternative"] = not (chosen and n["tech"] in chosen)
    for n in data:
        n["profile_active"] = any(t == n["id"] and not e.get("alternative") for (_, t), e in g.edges.items())


EMBEDDED_DB = ("H2", "SQLite")
EDGE_PROTOCOL: list[tuple[str, str]] = [
    (r"redis|memcached|bullmq", "redis"),
    (r"rabbitmq|amqp", "amqp"),
    (r"kafka", "kafka"),
    (r"mongo", "mongodb"),
    (r"elasticsearch|opensearch|search", "http"),
    (r"postgres|mysql|mariadb|sql server|sql|h2|oracle|rds|aurora|database", "sql"),
]


def _finalize_data(g: _Graph) -> None:
    for n in g.nodes.values():
        if n.get("category") == "db" and n["kind"] not in DATA_KINDS:
            n["kind"] = "database"
            if n.get("image"):
                cls = _classify_image(str(n["image"]))
                n["tech"] = cls[1] if cls else n["tech"]
        if n["kind"] == "database":
            if n["tech"] == "H2":
                n["embedded"] = True
            else:
                n["stateful"] = True
        elif n["kind"] in DATA_KINDS and n.get("persistent_volume"):
            n["stateful"] = True
    # an app wired explicitly (env / binding / depends_on) to one database of a tech does not also use
    # another node of the same tech only because a driver is in its manifest
    declared = {(s, g.nodes[t]["tech"]) for (s, t), e in g.edges.items() if e["basis"] == "declared"}
    for (s, t), e in list(g.edges.items()):
        if (
            e["basis"] == "inferred"
            and e["kind"] != "alternative"
            and g.nodes[t]["kind"] in DATA_KINDS
            and (s, g.nodes[t]["tech"]) in declared
        ):
            del g.edges[(s, t)]
    for e in g.edges.values():
        if e.get("protocol"):
            continue
        t = g.nodes[e["target"]]
        if t["kind"] in DATA_KINDS:
            hay = f"{t['tech']} {t['kind']}".lower()
            proto = next((p for pat, p in EDGE_PROTOCOL if re.search(pat, hay)), None)
            if proto and t["kind"] != "storage":
                e["protocol"] = proto
        elif e["kind"] in ("calls", "routes") and t["kind"] in ("service", "frontend", "external", "ai"):
            e["protocol"] = "http"


def extract(snap: Snapshot) -> dict[str, Any]:
    g = _Graph()
    env_refs: list[tuple[str, str, str]] = []
    env_vals: list[EnvVal] = []
    _compose(g, snap, env_refs, env_vals)
    _kubernetes(g, snap, env_refs, env_vals)
    from acf.domains.review.analyzers import arch_helm  # local import: arch_helm reuses helpers from here

    arch_helm.extract_into(g, snap, env_refs, env_vals)
    _serverless(g, snap)
    arch_iac.merge(g, snap)  # Terraform / CloudFormation / Bicep / ARM / Pulumi resources
    procs = _procfile(g, snap)
    _workspaces(g, snap)
    _link_roots(g, snap)
    _dockerfiles(g, snap)
    _merge_procfile(g, snap, procs)
    _root_app(g, snap)
    _dependencies(g, snap)
    _env_files(g, snap, env_refs)
    _service_edges(g, env_vals)
    _finalize_tech(g, snap)
    _split_tooling(g, snap)
    _frontend_edges(g)
    from acf.domains.review.analyzers import arch_code  # local import: arch_code imports this module

    arch_code.enrich(g, snap)
    _spring_profiles(g, snap, env_vals)
    _finalize_data(g)
    for n in g.nodes.values():
        n.pop("_cmd", None)
    # Without any app component the data nodes have nothing to attach to; keep them but note it.
    demo = _hide_demo(g)
    out = g.out()
    if demo:
        out["demo"] = demo
    return out


# Example/demo/sample manifests (podinfo's deploy/*/microservices, examples/, demo/, samples/) describe
# showcase workloads, not the product: they are kept out of the main graph and counted instead.
DEMO_PATH = re.compile(r"(?i)(^|/)(?:examples?|demos?|samples?)/|(^|/)deploy/(?:[\w.-]+/)*microservices/")


def _hide_demo(g: _Graph) -> dict[str, Any] | None:
    """Remove nodes whose every evidence path is a demo/example manifest; returns the hidden summary."""
    hidden: list[dict[str, Any]] = []
    paths: set[str] = set()
    for nid, n in list(g.nodes.items()):
        ps = [str(e["path"]) for e in n.get("evidence") or [] if isinstance(e, dict) and e.get("path")]
        if not ps or not all(DEMO_PATH.search(p) for p in ps):
            continue
        hidden.append({"name": n.get("name"), "kind": n.get("kind"), "path": ps[0], "tag": "demo"})
        paths.update(ps)
        del g.nodes[nid]
    if not hidden:
        return None
    gone = set(g.nodes)
    for k in [k for k in g.edges if k[0] not in gone or k[1] not in gone]:
        del g.edges[k]
    n = len(paths)
    return {
        "hidden": len(hidden),
        "manifests": n,
        "nodes": hidden[:30],
        "label": f"{n} demo manifest{'s' if n != 1 else ''} hidden",
    }


# --- non-functional gaps --------------------------------------------------------------------


def _paths(items: Iterable[dict[str, Any]], limit: int = 10) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    for n in items:
        for ev in n.get("evidence") or []:
            item = {"type": "code", "path": ev["path"]}
            if item not in out:
                out.append(item)
    return out[:limit]


def gaps(graph: dict[str, Any], snap: Snapshot) -> list[RawFinding]:
    """Deterministic non-functional gaps over the extracted graph. No IaC / CI / observability gaps are
    reported by the inventory analyzer (inv.no-iac, inv.no-ci, inv.no-observability) and not repeated here."""
    out: list[RawFinding] = []
    nodes: list[dict[str, Any]] = graph.get("nodes") or []
    apps = [n for n in nodes if n["kind"] in APP_KINDS and n["kind"] not in ("function", "cron")]
    runtime_k8s = any(n["origin"] == "kubernetes" for n in nodes)

    single = [
        n for n in apps if n["origin"] == "kubernetes" and (n.get("replicas") or 1) < 2 and not n.get("autoscaled")
    ]
    if single:
        out.append(
            RawFinding(
                "architecture",
                "high" if len(single) == len(apps) else "medium",
                "Single replica for application workloads",
                f"{len(single)} workload(s) run one replica without a HorizontalPodAutoscaler "
                f"({', '.join(n['name'] for n in single[:6])}). A node drain, crash or deployment takes them offline.",
                "Run at least two replicas spread across zones (topologySpreadConstraints) with a PodDisruptionBudget, "
                "and add autoscaling.",
                "arch.spof-replicas",
                _paths(single),
                "S",
            )
        )
    self_hosted = [
        n
        for n in nodes
        if n["kind"] in ("database", "cache", "queue", "search") and n["origin"] in ("compose", "kubernetes")
    ]
    if self_hosted:
        # Compose-only data services next to other deployment config are most likely a local-dev setup.
        dev_only = all(n["origin"] == "compose" for n in self_hosted) and any(
            DEPLOY_CONFIG.search(p) for p in snap.files
        )
        out.append(
            RawFinding(
                "architecture",
                "low" if dev_only else "medium",
                "Data services run as single self-managed containers",
                "These stateful services are defined as containers in the repository: "
                + ", ".join(f"{n['name']} ({n['tech']})" for n in self_hosted[:6])
                + (
                    ". Docker Compose here looks like a local-development setup because the repository also has other "
                    "deployment configuration; confirm production uses managed data services, not these containers."
                    if dev_only
                    else ". Unless production uses something else, each is a single point of failure with manual "
                    "patching, failover and backups."
                ),
                "Move them to the cloud's managed equivalents (see the target architecture) with multi-zone high availability.",
                "arch.self-hosted-data",
                _paths(self_hosted),
                "M",
            )
        )
    if not runtime_k8s:
        no_hc = [n for n in apps if n["origin"] in ("compose", "dockerfile") and n.get("healthcheck") is False]
        if no_hc:
            out.append(
                RawFinding(
                    "architecture",
                    "medium",
                    "No health checks on application containers",
                    "No HEALTHCHECK (Dockerfile) or healthcheck (Compose) is defined for: "
                    + ", ".join(n["name"] for n in no_hc[:6])
                    + ". Orchestrators cannot detect a hung process or "
                    "hold traffic until the app is ready.",
                    "Expose a lightweight /healthz endpoint and configure container and load-balancer health checks.",
                    "arch.no-healthcheck",
                    _paths(no_hc),
                    "S",
                )
            )
    stateful = [n for n in apps if n.get("stateful")]
    if stateful:
        out.append(
            RawFinding(
                "architecture",
                "medium",
                "Application containers keep state on local volumes",
                "These application components mount persistent volumes: "
                + ", ".join(n["name"] for n in stateful[:6])
                + ". Local state blocks horizontal scaling and is lost or diverges when instances are replaced.",
                "Keep app containers stateless: move files to object storage, sessions to a cache and data to a database.",
                "arch.stateful-app",
                _paths(stateful),
                "M",
            )
        )
    env_files = [p for p in snap.files if ENV_EXAMPLES.search(p) and not ENV_SAFE.search(p)]
    secret_env = [p for p in env_files if env_file_has_secrets(snap.get(p) or "")]
    if secret_env:
        out.append(
            RawFinding(
                "security",
                "high",
                "Environment files with secrets committed to the repository",
                "Environment files that assign secret-looking values are committed: "
                + ", ".join(secret_env[:6])
                + ". Those credentials now live in version history. (Values were not copied into this report.)",
                "Remove them from the repository and history, rotate the credentials they held, commit only a "
                ".env.example with names, and load values from a secret manager.",
                "arch.env-committed",
                [{"type": "code", "path": p} for p in secret_env[:10]],
                "S",
            )
        )
    elif env_files:
        out.append(
            RawFinding(
                "security",
                "low",
                "Environment file committed (no secrets detected)",
                "Environment files are committed: "
                + ", ".join(env_files[:6])
                + ". No secret-looking values were found, but real credentials added later would land in "
                "version history.",
                "Commit a .env.example instead and add .env to .gitignore.",
                "arch.env-committed",
                [{"type": "code", "path": p} for p in env_files[:10]],
                "S",
            )
        )
    dbs = [n for n in nodes if n["kind"] == "database" and n["tech"] != "SQLite" and not n.get("embedded")]
    if dbs and not any(
        BACKUP_SIGNAL.search(f.text or "")
        for f in snap.text_files()
        if f.path.endswith((".tf", ".yml", ".yaml", ".sh", ".json", ".bicep", ".toml", "Makefile"))
        and not f.path.endswith(("package.json", "package-lock.json"))
    ):
        out.append(
            RawFinding(
                "architecture",
                "high",
                "No database backup configuration found",
                "Databases were detected ("
                + ", ".join(sorted({n["tech"] for n in dbs}))
                + ") but no backup, snapshot or "
                "point-in-time recovery configuration appears in the IaC, manifests or scripts.",
                "Use a managed database with automated backups and point-in-time recovery, define retention in IaC, "
                "and test restores regularly.",
                "arch.no-db-backup",
                _paths(dbs),
                "S",
            )
        )
    sqlite = [n for n in nodes if n["tech"] == "SQLite"]
    if sqlite and len(apps) >= 1:
        out.append(
            RawFinding(
                "architecture",
                "medium",
                "SQLite used by a server application",
                "SQLite stores data in a local file, which ties the app to one instance and one disk.",
                "Move to a managed relational database before scaling out.",
                "arch.sqlite-server",
                _paths(sqlite),
                "M",
            )
        )
    from acf.domains.review.analyzers import arch_helm

    out += arch_helm.gaps(graph, snap, out)
    return out
