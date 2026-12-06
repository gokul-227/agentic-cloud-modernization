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
from collections.abc import Iterable
from typing import Any

import yaml

from acf.domains.review.analyzers import arch_iac
from acf.domains.review.analyzers.base import RawFinding, Snapshot

MAX_NODES = 40
MAX_EDGES = 80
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
# SaaS / external APIs detected from SDK dependencies or env var names.
EXTERNALS: list[tuple[str, str]] = [
    (r"stripe", "Stripe"),
    (r"twilio", "Twilio"),
    (r"sendgrid", "SendGrid"),
    (r"mailgun", "Mailgun"),
    (r"postmark", "Postmark"),
    (r"openai", "OpenAI API"),
    (r"anthropic", "Anthropic API"),
    (r"auth0", "Auth0"),
    (r"@clerk/|clerk_", "Clerk"),
    (r"firebase", "Firebase"),
    (r"supabase", "Supabase"),
    (r"sentry", "Sentry"),
    (r"datadog|dd-trace", "Datadog"),
    (r"algolia", "Algolia"),
    (r"segment|analytics-node", "Segment"),
    (r"slack", "Slack API"),
    (r"pusher", "Pusher"),
    (r"plaid", "Plaid"),
    (r"shopify", "Shopify API"),
    (r"paypal", "PayPal"),
    (r"github|octokit", "GitHub API"),
    (r"googlemaps|google-maps|@googlemaps", "Google Maps API"),
    (r"cloudinary", "Cloudinary"),
    (r"mapbox", "Mapbox"),
]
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
        if len(self.nodes) >= MAX_NODES:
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
        if len(self.edges) >= MAX_EDGES:
            self.truncated = True
            self.dropped_edges.add(key)
            return
        self.edges[key] = {"source": src, "target": dst, "kind": kind, "basis": basis, "evidence": [{"path": path}]}

    def apps(self) -> list[dict[str, Any]]:
        return [n for n in self.nodes.values() if n["kind"] in APP_KINDS]

    def out(self) -> dict[str, Any]:
        return {
            "nodes": list(self.nodes.values()),
            "edges": list(self.edges.values()),
            "auth": list(self.auth.values()),
            "jobs": self.jobs[:20],
            "sources": sorted(self.sources)[:60],
            "truncated": self.truncated,
            "total_nodes": len(self.nodes) + len(self.dropped_nodes),
            "total_edges": len(self.edges) + len(self.dropped_edges),
        }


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


def _compose(g: _Graph, snap: Snapshot, env_refs: list[tuple[str, str, str]]) -> None:
    for f in snap.text_files():
        base = posixpath.basename(f.path).lower()
        if not re.fullmatch(r"(docker-)?compose(\.[\w-]+)?\.ya?ml", base):
            continue
        docs = _load_yaml_docs(f.text or "")
        services = docs[0].get("services") if docs and isinstance(docs[0], dict) else None
        if not isinstance(services, dict):
            continue
        ids: dict[str, str] = {}
        for name, svc in services.items():
            if not isinstance(svc, dict):
                continue
            image = str(svc.get("image") or "")
            if image and DEV_ONLY_IMAGES.search(image.lower()):
                continue
            build = svc.get("build")
            cls = _classify_image(image) if image and not build else None
            if cls:
                kind, tech = cls
                existing = g.find_tech(kind, tech)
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
            if not nid:
                continue
            ids[str(name)] = nid
            n = g.nodes[nid]
            n["ports"] = sorted({*n["ports"], *_ports(svc.get("ports") or svc.get("expose"))})
            n["healthcheck"] = bool(svc.get("healthcheck")) or n.get("healthcheck") or False
            deploy = svc.get("deploy") if isinstance(svc.get("deploy"), dict) else {}
            if isinstance(deploy.get("replicas"), int):
                n["replicas"] = deploy["replicas"]
            vols = svc.get("volumes") or []
            named = [v for v in vols if isinstance(v, str) and not v.startswith((".", "/", "~", "$"))]
            if named and n["kind"] in APP_KINDS:
                n["stateful"] = True
            for env in _env_names(svc.get("environment")):
                env_refs.append((nid, env, f.path))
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


def _kubernetes(g: _Graph, snap: Snapshot, env_refs: list[tuple[str, str, str]]) -> bool:
    hpa: set[str] = set()
    found = False
    ingresses: list[tuple[str, list[str]]] = []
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
            if kind in ("Deployment", "StatefulSet"):
                n["replicas"] = spec.get("replicas") if isinstance(spec.get("replicas"), int) else 1
            n["healthcheck"] = any(c.get("readinessProbe") or c.get("livenessProbe") for c in containers)
            for c in containers:
                n["ports"] = sorted({*n["ports"], *_ports(c.get("ports"))})
                for env in _env_names(c.get("env")):
                    env_refs.append((nid, env, f.path))
            if n["kind"] in APP_KINDS and (
                kind == "StatefulSet" or "persistentVolumeClaim" in str(pspec.get("volumes") or "")
            ):
                n["stateful"] = True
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


def _procfile(g: _Graph, snap: Snapshot) -> None:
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
            g.node(ptype, kind, "Procfile process", f.path, origin="procfile", root=_dirname(f.path))


def _dockerfiles(g: _Graph, snap: Snapshot) -> None:
    for f in snap.text_files():
        if not posixpath.basename(f.path).lower().startswith("dockerfile"):
            continue
        root = _dirname(f.path)
        text = f.text or ""
        ports = [int(p) for p in re.findall(r"(?mi)^\s*EXPOSE\s+(\d+)", text)]
        target = next((n for n in g.apps() if n.get("root") == root), None)
        if target is None and not g.apps():
            name = "app" if root == "." else posixpath.basename(root)
            nid = g.node(name, "service", "Application container", f.path, origin="dockerfile", root=root)
            target = g.nodes.get(nid)
        if target is None:
            continue
        g._ev(target, f.path)
        target["ports"] = sorted({*target["ports"], *ports})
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


def _env_to_node(g: _Graph, src: str, env: str, path: str) -> None:
    name = env.upper()
    for pat, kind, tech, display in ENV_TECH:
        if re.search(pat, name):
            g.edge(src, g.data(kind, tech, display, path, env), "uses", "inferred", path)
            return
    for pat, label in EXTERNALS:
        if re.search(pat, name.lower()) and re.search(r"_(KEY|TOKEN|SECRET|URL|ID|DSN|SID)", name):
            ext = g.node(label, "external", "SaaS API", path, origin="env")
            g.edge(src, ext, "calls", "inferred", path)
            return


def _dependencies(g: _Graph, snap: Snapshot) -> None:
    primary = g.apps()[0]["id"] if g.apps() else ""
    for f in snap.text_files():
        if posixpath.basename(f.path).lower() not in MANIFESTS:
            continue
        text = (f.text or "").lower()
        owners = _owner(g, f.path) or ([primary] if primary and f.path.count("/") == 0 else [])
        for o in owners:
            if g.nodes[o]["tech"] in ("Application container", "Procfile process", "Application"):
                tech = _tech_of(f.text or "")
                if tech != "Application":
                    g.nodes[o]["tech"] = tech
        for pat, kind, tech, display in DEP_TECH:
            if re.search(pat, text):
                nid = g.data(kind, tech, display, f.path)
                for o in owners:
                    g.edge(o, nid, "uses", "inferred", f.path)
        for pat, label in EXTERNALS:
            if re.search(rf"[\"'\s/@]{pat}|^{pat}", text, re.M):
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


def _frontend_edges(g: _Graph) -> None:
    fronts = [n for n in g.apps() if n["kind"] == "frontend"]
    backs = [n for n in g.apps() if n["kind"] == "service"]
    for fr in fronts:
        for b in backs[:3]:
            g.edge(fr["id"], b["id"], "calls", "inferred", fr["evidence"][0]["path"])


def extract(snap: Snapshot) -> dict[str, Any]:
    g = _Graph()
    env_refs: list[tuple[str, str, str]] = []
    _compose(g, snap, env_refs)
    _kubernetes(g, snap, env_refs)
    from acf.domains.review.analyzers import arch_helm  # local import: arch_helm reuses helpers from here

    arch_helm.extract_into(g, snap, env_refs)
    _serverless(g, snap)
    arch_iac.merge(g, snap)  # Terraform / CloudFormation / Bicep / ARM / Pulumi resources
    _procfile(g, snap)
    _workspaces(g, snap)
    _dockerfiles(g, snap)
    _root_app(g, snap)
    _dependencies(g, snap)
    _env_files(g, snap, env_refs)
    _frontend_edges(g)
    from acf.domains.review.analyzers import arch_code  # local import: arch_code imports this module

    arch_code.enrich(g, snap)
    # Without any app component the data nodes have nothing to attach to; keep them but note it.
    return g.out()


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
    if env_files:
        out.append(
            RawFinding(
                "security",
                "high",
                "Environment files committed to the repository",
                "Environment files are committed: "
                + ", ".join(env_files[:6])
                + ". They usually hold credentials, which "
                "then live in version history. (Contents were not copied into this report.)",
                "Remove them from the repository and history, rotate any credentials they held, commit only a "
                ".env.example with names, and load values from a secret manager.",
                "arch.env-committed",
                [{"type": "code", "path": p} for p in env_files[:10]],
                "S",
            )
        )
    dbs = [n for n in nodes if n["kind"] == "database" and n["tech"] != "SQLite"]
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
