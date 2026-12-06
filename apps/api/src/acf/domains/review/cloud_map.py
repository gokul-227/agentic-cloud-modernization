"""Deterministic service mapping: detected stack -> each cloud's managed equivalent.

Plain code, not AI. It grounds the AI cloud-options prompt and is rendered on the report even
when no model is available. Rows are either *detected* (a signal in the sources) or *baseline*
(capabilities every production product needs: storage, secrets, observability, CI/CD).
"""

from __future__ import annotations

import re

from acf.domains.review.analyzers.arch_iac import classify
from acf.domains.review.analyzers.base import Snapshot

CLOUDS = ("aws", "azure", "gcp")
CLOUD_LABEL = {"aws": "AWS", "azure": "Azure", "gcp": "Google Cloud"}

# key: (capability label, {cloud: managed service(s)})
SERVICES: dict[str, tuple[str, dict[str, str]]] = {
    "containers": (
        "Containerised services (serverless containers)",
        {"aws": "Amazon ECS on AWS Fargate", "azure": "Azure Container Apps", "gcp": "Cloud Run"},
    ),
    "kubernetes": (
        "Kubernetes workloads",
        {
            "aws": "Amazon EKS",
            "azure": "Azure Kubernetes Service (AKS)",
            "gcp": "Google Kubernetes Engine (GKE)",
        },
    ),
    "PostgreSQL": (
        "PostgreSQL database",
        {
            "aws": "Amazon RDS for PostgreSQL / Aurora PostgreSQL",
            "azure": "Azure Database for PostgreSQL Flexible Server",
            "gcp": "Cloud SQL for PostgreSQL / AlloyDB",
        },
    ),
    "MySQL": (
        "MySQL database",
        {
            "aws": "Amazon RDS for MySQL / Aurora MySQL",
            "azure": "Azure Database for MySQL Flexible Server",
            "gcp": "Cloud SQL for MySQL",
        },
    ),
    "SQL Server": (
        "SQL Server database",
        {
            "aws": "Amazon RDS for SQL Server",
            "azure": "Azure SQL Database / Azure SQL Managed Instance",
            "gcp": "Cloud SQL for SQL Server",
        },
    ),
    "MongoDB": (
        "MongoDB / document database",
        {
            "aws": "Amazon DocumentDB (MongoDB compatible) or MongoDB Atlas on AWS",
            "azure": "Azure Cosmos DB for MongoDB",
            "gcp": "MongoDB Atlas on Google Cloud or Firestore",
        },
    ),
    "Redis": (
        "Redis cache",
        {
            "aws": "Amazon ElastiCache (Redis OSS / Valkey)",
            "azure": "Azure Cache for Redis",
            "gcp": "Memorystore for Redis",
        },
    ),
    "DynamoDB": (
        "Key-value / wide-column NoSQL",
        {"aws": "Amazon DynamoDB", "azure": "Azure Cosmos DB for NoSQL", "gcp": "Firestore or Bigtable"},
    ),
    "Elasticsearch": (
        "Search engine",
        {
            "aws": "Amazon OpenSearch Service",
            "azure": "Azure AI Search or Elastic Cloud on Azure",
            "gcp": "Elastic Cloud on Google Cloud or Vertex AI Search",
        },
    ),
    "queue": (
        "Message queue / event streaming",
        {
            "aws": "Amazon SQS / SNS / Amazon MSK",
            "azure": "Azure Service Bus / Event Hubs",
            "gcp": "Pub/Sub",
        },
    ),
    "ssr": (
        "Server-rendered web app (SSR, API routes, middleware)",
        {
            "aws": "AWS App Runner or Amazon ECS on AWS Fargate (Next.js server); AWS Amplify Hosting (SSR) as an "
            "alternative",
            "azure": "Azure Container Apps or Azure App Service (Next.js server); Azure Static Web Apps hybrid "
            "Next.js as an alternative",
            "gcp": "Cloud Run (Next.js server container)",
        },
    ),
    "cdn": (
        "Static frontend hosting and CDN",
        {
            "aws": "Amazon S3 + CloudFront (or AWS Amplify Hosting)",
            "azure": "Azure Static Web Apps / Azure Front Door",
            "gcp": "Cloud Storage + Cloud CDN (or Firebase Hosting)",
        },
    ),
    "object_storage": (
        "Object storage",
        {"aws": "Amazon S3", "azure": "Azure Blob Storage", "gcp": "Cloud Storage"},
    ),
    "secrets": (
        "Secrets management",
        {"aws": "AWS Secrets Manager", "azure": "Azure Key Vault", "gcp": "Secret Manager"},
    ),
    "observability": (
        "Logs, metrics and traces",
        {
            "aws": "Amazon CloudWatch + AWS X-Ray",
            "azure": "Azure Monitor + Application Insights",
            "gcp": "Cloud Logging + Cloud Monitoring + Cloud Trace",
        },
    ),
    "ci": (
        "CI/CD and container registry",
        {
            "aws": "AWS CodePipeline / CodeBuild + Amazon ECR (or GitHub Actions with OIDC)",
            "azure": "Azure Pipelines + Azure Container Registry (or GitHub Actions with OIDC)",
            "gcp": "Cloud Build + Artifact Registry (or GitHub Actions with Workload Identity Federation)",
        },
    ),
}
FRONTEND = {"React", "Next.js", "Vue", "Angular", "Svelte", "Nuxt"}
SSR_FRAMEWORKS = {"Next.js", "Nuxt"}
QUEUE_RE = re.compile(r"celery|bullmq|\bbull\b|amqp|rabbitmq|kafka|\bsqs\b|pubsub|pub/sub|servicebus|nats|\brq\b")

# SQL Server: container images, IaC resource types, EF Core / ADO.NET providers and Node/Python drivers.
SQLSERVER_RE = re.compile(
    r"mssql|sql-?server|azure-sql-edge|microsoft\.sql/|azurerm_(?:mssql|sql_)|sqlserver-(?:ee|se|ex|web)", re.I
)
SQLSERVER_DEP = re.compile(
    r"Microsoft\.EntityFrameworkCore\.SqlServer|Microsoft\.Data\.SqlClient|System\.Data\.SqlClient|UseSqlServer\s*\("
    r"|[\"'](?:mssql|tedious)[\"']\s*:|\bpyodbc\b|\bpymssql\b|mssql-jdbc|go-mssqldb|activerecord-sqlserver-adapter"
)
SQLSERVER_FILES = (
    ".csproj",
    ".fsproj",
    ".vbproj",
    ".cs",
    "package.json",
    "requirements.txt",
    "pyproject.toml",
    "pom.xml",
    "build.gradle",
    "go.mod",
    "gemfile",
)


def is_sqlserver(node: dict) -> bool:
    text = " ".join(str(node.get(k) or "") for k in ("tech", "image", "resource_type", "name"))
    return bool(SQLSERVER_RE.search(text))


def sqlserver_evidence(snap: Snapshot | None, graph: dict | None = None) -> list[str]:
    """Paths (or component names) showing SQL Server use; empty when none."""
    out = [str(n.get("name")) for n in (graph or {}).get("nodes") or [] if is_sqlserver(n)]
    if snap is not None:
        for f in snap.text_files():
            if f.path.lower().endswith(SQLSERVER_FILES) and SQLSERVER_DEP.search(f.text or ""):
                out.append(f.path)
                if len(out) >= 6:
                    break
    return out


# Next.js renders on a server unless it is a static export; server features need a server runtime.
NEXT_EXPORT = re.compile(r"""output\s*:\s*['"]export['"]""")
NEXT_SERVER_DEPS = re.compile(r'"(next-auth|@auth/[\w-]+|@prisma/client|prisma|@vercel/postgres|drizzle-orm)"\s*:')
NEXT_SERVER_CODE = re.compile(r"getServerSideProps|^\s*['\"]use server['\"]|NextResponse|next/headers", re.M)
_NEXT_DEFAULT = "Next.js serves pages from a Node.js server unless it is a static export"


def nextjs_rendering(snap: Snapshot | None) -> dict[str, object]:
    """{"mode": "ssr"|"static", "reasons": [...]} for a Next.js app (SSR unless ``output: 'export'``)."""
    if snap is None:
        return {"mode": "ssr", "reasons": [_NEXT_DEFAULT]}
    found: dict[str, str] = {}
    export = False
    for f in snap.text_files():
        low = f.path.lower()
        name = low.rsplit("/", 1)[-1]
        text = f.text or ""
        if name.startswith("next.config.") and NEXT_EXPORT.search(text):
            export = True
        elif re.search(r"(^|/)(src/)?middleware\.(t|j)sx?$", low):
            found.setdefault("middleware", f"middleware ({f.path})")
        elif re.search(r"(^|/)(src/)?pages/api/", low) or re.search(r"(^|/)(src/)?app/(.+/)?route\.(t|j)sx?$", low):
            found.setdefault("api", f"API routes ({f.path})")
        elif name == "package.json" and (m := NEXT_SERVER_DEPS.search(text)):
            found.setdefault("dep", f"{m.group(1)} dependency ({f.path})")
        elif low.endswith((".ts", ".tsx", ".js", ".jsx")) and NEXT_SERVER_CODE.search(text):
            found.setdefault("code", f"server-side code ({f.path})")
    if export:
        return {"mode": "static", "reasons": ["output: 'export' in next.config"]}
    return {"mode": "ssr", "reasons": list(found.values()) or [_NEXT_DEFAULT]}


def _queue_signal(snap: Snapshot | None) -> bool:
    if snap is None:
        return False
    for f in snap.text_files():
        name = f.path.rsplit("/", 1)[-1].lower()
        if name in ("package.json", "requirements.txt", "pyproject.toml", "go.mod", "pom.xml", "gemfile", "pipfile"):
            if QUEUE_RE.search((f.text or "").lower()):
                return True
    return False


def service_mapping(profile: dict, snap: Snapshot | None = None, graph: dict | None = None) -> list[dict[str, object]]:
    """Return mapping rows: {key, capability, basis, detected_from, aws, azure, gcp}."""
    rows: list[dict[str, object]] = []

    def add(key: str, basis: str, detected_from: str) -> None:
        if any(r["key"] == key for r in rows):
            return
        label, svc = SERVICES[key]
        rows.append({"key": key, "capability": label, "basis": basis, "detected_from": detected_from, **svc})

    frameworks = set(profile.get("frameworks") or [])
    if profile.get("has_kubernetes"):
        add("kubernetes", "detected", "Kubernetes manifests")
    if profile.get("has_docker") or not profile.get("has_kubernetes"):
        add(
            "containers",
            "detected" if profile.get("has_docker") else "baseline",
            "Dockerfile" if profile.get("has_docker") else "application runtime",
        )
    for ds in profile.get("datastores") or []:
        if ds in SERVICES:
            add(ds, "detected", f"{ds} client in dependency manifests")
    sqlserver = sqlserver_evidence(snap, graph)
    if sqlserver:
        add("SQL Server", "detected", "SQL Server: " + ", ".join(sqlserver[:3]))
    if _queue_signal(snap):
        add("queue", "detected", "queue/messaging library in dependency manifests")
    ssr = frameworks & SSR_FRAMEWORKS
    if "Next.js" in ssr and nextjs_rendering(snap)["mode"] == "static":
        ssr.discard("Next.js")
    if ssr:
        add("ssr", "detected", ", ".join(sorted(ssr)) + " (server rendering)")
    static = (frameworks & FRONTEND) - ssr - ({"React", "Vue"} if ssr else set())
    if static:
        add("cdn", "detected", ", ".join(sorted(static)))
    for n in (graph or {}).get("nodes") or []:  # requirements-only reviews: components inferred from text
        key = n.get("service_key")
        if n.get("origin") == "requirements" and key in SERVICES:
            add(str(key), "detected", f"requirements: {n.get('name')}")
    add("object_storage", "baseline", "uploads, backups and static assets")
    add("secrets", "baseline", "credentials and API keys")
    add(
        "observability",
        "detected" if profile.get("has_observability") else "baseline",
        "observability library" if profile.get("has_observability") else "production operations",
    )
    add(
        "ci",
        "detected" if profile.get("has_ci") else "baseline",
        "CI configuration" if profile.get("has_ci") else "delivery pipeline",
    )
    return rows


def mapping_digest(rows: list[dict[str, object]]) -> str:
    return "\n".join(
        f"- {r['capability']} ({r['basis']}): AWS={r['aws']} | Azure={r['azure']} | GCP={r['gcp']}" for r in rows
    )


# --- component-level target architecture ------------------------------------------------------
# Extra managed-service rows used only for component mapping (current architecture graph nodes).
COMPONENT_SERVICES: dict[str, dict[str, str]] = {
    "function": {"aws": "AWS Lambda", "azure": "Azure Functions", "gcp": "Cloud Run functions"},
    "cron": {
        "aws": "Amazon EventBridge Scheduler + ECS task or Lambda",
        "azure": "Azure Container Apps jobs (scheduled)",
        "gcp": "Cloud Scheduler + Cloud Run jobs",
    },
    "worker": {
        "aws": "Amazon ECS on AWS Fargate (worker service)",
        "azure": "Azure Container Apps (queue-scaled)",
        "gcp": "Cloud Run (worker pools)",
    },
    "ingress": {
        "aws": "Application Load Balancer / Amazon API Gateway",
        "azure": "Azure Front Door / Azure API Management",
        "gcp": "Cloud Load Balancing / API Gateway",
    },
    "global_routing": {
        "aws": "Amazon Route 53 latency/geo routing + Amazon CloudFront",
        "azure": "Azure Front Door (global routing and CDN)",
        "gcp": "Global external Application Load Balancer + Cloud CDN",
    },
    "email": {
        "aws": "Amazon Simple Email Service (SES)",
        "azure": "Azure Communication Services Email",
        "gcp": "Third-party email API (no first-party Google Cloud email service); credentials in Secret Manager",
    },
    "identity": {
        "aws": "Amazon Cognito",
        "azure": "Microsoft Entra External ID",
        "gcp": "Identity Platform",
    },
    "ai_platform": {
        "aws": "Amazon Bedrock",
        "azure": "Azure OpenAI in Azure AI Foundry",
        "gcp": "Vertex AI (Gemini)",
    },
    "Memcached": {
        "aws": "Amazon ElastiCache for Memcached",
        "azure": "Azure Cache for Redis (replaces Memcached)",
        "gcp": "Memorystore for Memcached",
    },
    "RabbitMQ": {
        "aws": "Amazon MQ for RabbitMQ (or Amazon SQS)",
        "azure": "Azure Service Bus",
        "gcp": "Pub/Sub",
    },
    "Kafka": {
        "aws": "Amazon MSK",
        "azure": "Azure Event Hubs (Kafka endpoint)",
        "gcp": "Google Cloud Managed Service for Apache Kafka",
    },
    "SQS": {"aws": "Amazon SQS", "azure": "Azure Service Bus queues", "gcp": "Pub/Sub"},
    "SNS": {"aws": "Amazon SNS", "azure": "Azure Service Bus topics / Event Grid", "gcp": "Pub/Sub topics"},
    "NATS": {
        "aws": "NATS on Amazon EKS (no first-party managed NATS)",
        "azure": "NATS on AKS (no first-party managed NATS)",
        "gcp": "NATS on GKE (no first-party managed NATS)",
    },
    "SQLite": {
        "aws": "Amazon RDS for PostgreSQL (replaces local SQLite file)",
        "azure": "Azure Database for PostgreSQL Flexible Server (replaces SQLite)",
        "gcp": "Cloud SQL for PostgreSQL (replaces SQLite)",
    },
    "Relational database (RDS)": {
        "aws": "Amazon RDS / Aurora",
        "azure": "Azure Database for PostgreSQL / MySQL Flexible Server",
        "gcp": "Cloud SQL",
    },
}
# Cross-cloud equivalents for IaC resources (key = arch_iac equivalence). The source cloud keeps its
# own service (row ``existing: true``); the other two clouds get the equivalent.
IAC_EQUIVALENTS: dict[str, dict[str, str]] = {
    "function": {"aws": "AWS Lambda", "azure": "Azure Functions", "gcp": "Cloud Run functions"},
    "container": {"aws": "Amazon ECS on AWS Fargate", "azure": "Azure Container Apps", "gcp": "Cloud Run"},
    "kubernetes": {
        "aws": "Amazon EKS",
        "azure": "Azure Kubernetes Service (AKS)",
        "gcp": "Google Kubernetes Engine (GKE)",
    },
    "vm": {"aws": "Amazon EC2", "azure": "Azure Virtual Machines", "gcp": "Compute Engine"},
    "appservice": {
        "aws": "AWS App Runner / Elastic Beanstalk",
        "azure": "Azure App Service",
        "gcp": "App Engine / Cloud Run",
    },
    "sql": {"aws": "Amazon RDS / Aurora", "azure": "Azure SQL / Azure Database Flexible Server", "gcp": "Cloud SQL"},
    "nosql": {"aws": "Amazon DynamoDB", "azure": "Azure Cosmos DB", "gcp": "Firestore / Bigtable"},
    "cache": {"aws": "Amazon ElastiCache", "azure": "Azure Cache for Redis", "gcp": "Memorystore"},
    "queue": {"aws": "Amazon SQS", "azure": "Azure Service Bus queues", "gcp": "Pub/Sub"},
    "topic": {"aws": "Amazon SNS", "azure": "Azure Service Bus topics / Event Grid", "gcp": "Pub/Sub topics"},
    "stream": {"aws": "Amazon Kinesis Data Streams", "azure": "Azure Event Hubs", "gcp": "Pub/Sub (or Managed Kafka)"},
    "storage": {"aws": "Amazon S3", "azure": "Azure Blob Storage", "gcp": "Cloud Storage"},
    "cdn": {"aws": "Amazon CloudFront", "azure": "Azure Front Door", "gcp": "Cloud CDN"},
    "lb": {
        "aws": "Application Load Balancer",
        "azure": "Azure Application Gateway / Load Balancer",
        "gcp": "Cloud Load Balancing",
    },
    "apigw": {"aws": "Amazon API Gateway", "azure": "Azure API Management", "gcp": "API Gateway"},
    "dns": {"aws": "Amazon Route 53", "azure": "Azure DNS", "gcp": "Cloud DNS"},
    "secrets": {"aws": "AWS Secrets Manager", "azure": "Azure Key Vault", "gcp": "Secret Manager"},
    "iam": {"aws": "AWS IAM role", "azure": "Managed identity + Azure RBAC", "gcp": "IAM service account"},
    "scheduler": {
        "aws": "Amazon EventBridge Scheduler",
        "azure": "Logic Apps / Functions timer trigger",
        "gcp": "Cloud Scheduler",
    },
    "identity": {
        "aws": "Amazon Cognito",
        "azure": "Microsoft Entra External ID",
        "gcp": "Identity Platform",
    },
    "config": {
        "aws": "AWS Systems Manager Parameter Store",
        "azure": "Azure App Configuration",
        "gcp": "Parameter Manager",
    },
    "network": {"aws": "Amazon VPC", "azure": "Azure Virtual Network", "gcp": "VPC network"},
    "nat": {"aws": "NAT gateway", "azure": "Azure NAT Gateway", "gcp": "Cloud NAT"},
    "igw": {
        "aws": "Internet gateway",
        "azure": "Virtual Network default outbound / Public IP",
        "gcp": "VPC default internet gateway route",
    },
    "endpoints": {
        "aws": "VPC endpoints (PrivateLink)",
        "azure": "Azure Private Endpoint / Private Link",
        "gcp": "Private Service Connect",
    },
    "flowlogs": {
        "aws": "VPC Flow Logs",
        "azure": "Virtual network flow logs (Network Watcher)",
        "gcp": "VPC Flow Logs",
    },
    "vpn": {"aws": "AWS Site-to-Site VPN / Transit Gateway", "azure": "Azure VPN Gateway", "gcp": "Cloud VPN"},
    "firewall": {"aws": "Security groups", "azure": "Network security groups", "gcp": "VPC firewall rules"},
}
# Managed AI model platform per cloud (AI SDK usage detected in code or manifests).
AI_PLATFORM = COMPONENT_SERVICES["ai_platform"]
# A container image or registry path is not a service name ("mcr.microsoft.com/azure-sql-edge").
_IMAGE_LIKE = re.compile(r"[/:]|^\$\{")


def current_service_name(node: dict) -> str | None:
    """Name of the managed service a component already uses on its IaC cloud (never an image path)."""
    tech = str(node.get("tech") or "")
    if is_sqlserver(node) and node.get("provider") == "azure":
        return "Azure SQL Database"
    if tech and not _IMAGE_LIKE.search(tech):
        return tech
    cls = classify(str(node.get("resource_type") or ""))
    if cls:
        return cls[4]
    eq = IAC_EQUIVALENTS.get(str(node.get("equivalence") or ""))
    return eq[str(node["provider"])] if eq and node.get("provider") in CLOUDS else None


def existing_on(node: dict, cloud: str) -> bool:
    """True when the component is an IaC-declared resource that already runs on ``cloud``."""
    if node.get("kind") == "ai" and node.get("ai_provider") == cloud:
        return True
    return node.get("provider") == cloud and str(node.get("equivalence") or "") in IAC_EQUIVALENTS


def iac_service(node: dict, cloud: str) -> str | None:
    """Equivalent of an IaC-declared resource on ``cloud``; the current service name on its own cloud."""
    eq = IAC_EQUIVALENTS.get(str(node.get("equivalence") or ""))
    if not eq or node.get("provider") not in CLOUDS:
        return None
    if node["provider"] == cloud:
        return current_service_name(node) or eq[cloud]
    if node.get("equivalence") == "sql" and is_sqlserver(node):
        return SERVICES["SQL Server"][1][cloud]
    return eq[cloud]


# Deterministic default strategy per kind; the AI narrative may refine it per component.
DEFAULT_STRATEGY = {
    "service": "replatform",
    "frontend": "replatform",
    "worker": "replatform",
    "function": "rehost",
    "cron": "replatform",
    "database": "replatform",
    "cache": "replatform",
    "queue": "replatform",
    "search": "replatform",
    "storage": "replatform",
    "ingress": "replatform",
    "external": "retain",
    "cdn": "replatform",
    "dns": "replatform",
    "secrets": "replatform",
    "iam": "refactor",
    "identity": "replatform",
    "config": "replatform",
    "network": "replatform",
    "ai": "retain",
    "email": "replatform",
}


CONTAINER_ORIGINS = ("compose", "kubernetes", "helm", "dockerfile")


def platform(graph: dict, profile: dict) -> dict[str, str]:
    """One compute platform for every long-running container of the app, chosen by signal."""
    nodes = graph.get("nodes") or []
    k8s_nodes = [n for n in nodes if n.get("origin") in ("kubernetes", "helm")]
    if k8s_nodes or profile.get("has_kubernetes"):
        where = (k8s_nodes[0].get("evidence") or [{}])[0].get("path") if k8s_nodes else None
        reason = "Kubernetes manifests or Helm charts are present" + (f" ({where})" if where else "")
        return {"key": "kubernetes", "reason": reason + "; all long-running containers run on one managed cluster."}
    if any(n.get("origin") in CONTAINER_ORIGINS for n in nodes) or profile.get("has_docker"):
        return {
            "key": "containers",
            "reason": "Containers (Dockerfile / Docker Compose) without Kubernetes manifests; all long-running "
            "containers run on one serverless container platform.",
        }
    if any(n.get("kind") == "function" for n in nodes):
        return {"key": "serverless", "reason": "Only serverless functions are defined; they stay on functions."}
    return {"key": "containers", "reason": "No container or Kubernetes signal; serverless containers by default."}


def component_service(node: dict, cloud: str, kubernetes: bool = False) -> str:
    kind, tech = str(node.get("kind")), str(node.get("tech"))
    iac = iac_service(node, cloud)
    if iac:
        return iac
    key = node.get("service_key")
    if key in COMPONENT_SERVICES:
        return COMPONENT_SERVICES[str(key)][cloud]
    if key in SERVICES:
        return SERVICES[str(key)][1][cloud]
    if kind in ("database", "service") and is_sqlserver(node):
        return SERVICES["SQL Server"][1][cloud]
    if kind == "ai":
        home = node.get("ai_provider")
        if home == cloud:
            return f"{node.get('name')} on {AI_PLATFORM[cloud]}"
        if home in CLOUDS:
            return AI_PLATFORM[cloud]
        return (
            f"Keep {node.get('name')} or move to {AI_PLATFORM[cloud]}; store its key in {SERVICES['secrets'][1][cloud]}"
        )
    if kind == "external":
        return f"Keep {node.get('name')} (SaaS); store its credentials in {SERVICES['secrets'][1][cloud]}"
    if tech in COMPONENT_SERVICES:
        return COMPONENT_SERVICES[tech][cloud]
    if tech in SERVICES:
        return SERVICES[tech][1][cloud]
    containerized = node.get("origin") in CONTAINER_ORIGINS
    if kind == "frontend" and node.get("rendering") == "ssr" and not (kubernetes and containerized):
        return SERVICES["ssr"][1][cloud]
    if kind in ("service", "worker") or (kind == "frontend" and containerized):
        if kubernetes:
            return SERVICES["kubernetes"][1][cloud]
        return COMPONENT_SERVICES["worker"][cloud] if kind == "worker" else SERVICES["containers"][1][cloud]
    if kind == "cron" and kubernetes and containerized:
        return f"{SERVICES['kubernetes'][1][cloud]} (Kubernetes CronJob)"
    by_kind = {
        "cache": "Redis",
        "queue": "queue",
        "search": "Elasticsearch",
        "storage": "object_storage",
        "frontend": "cdn",
    }
    if kind in by_kind:
        return SERVICES[by_kind[kind]][1][cloud]
    if kind in COMPONENT_SERVICES:
        return COMPONENT_SERVICES[kind][cloud]
    return SERVICES["kubernetes" if kubernetes else "containers"][1][cloud]


_LABEL_BAD = re.compile(r"[\"<>{}\[\]()|#;`&]")
SHAPES = {
    "database": ('[("', '")]'),
    "cache": ('[("', '")]'),
    "storage": ('[("', '")]'),
    "search": ('[("', '")]'),
    "queue": ('>"', '"]'),
    "external": ('{{"', '"}}'),
    "ingress": ('(["', '"])'),
    "function": ('[["', '"]]'),
    "cron": ('[/"', '"/]'),
    "secrets": ('[("', '")]'),
    "cdn": ('(["', '"])'),
    "dns": ('(["', '"])'),
    "ai": ('{{"', '"}}'),
    "identity": ('[("', '")]'),
    "config": ('[("', '")]'),
    "email": ('>"', '"]'),
}


def _label(*parts: str) -> str:
    return "<br/>".join(_LABEL_BAD.sub(" ", p).strip()[:48] for p in parts if p)


def _mid(node_id: str) -> str:
    return "n_" + re.sub(r"[^A-Za-z0-9_]", "_", node_id)


def mermaid(graph: dict, cloud: str | None = None, kubernetes: bool = False) -> str:
    """Mermaid flowchart for the current graph (cloud=None) or its target on one cloud. Generated in
    code, never by AI. Declared edges are solid, inferred edges dotted."""
    lines = ["flowchart LR"]
    for n in graph.get("nodes") or []:
        open_, close = SHAPES.get(str(n["kind"]), ('["', '"]'))
        if cloud:
            svc = component_service(n, cloud, kubernetes).split(" / ")[0].split(" (")[0].split(";")[0]
            text = _label(str(n["name"]), svc)
        else:
            text = _label(str(n["name"]), str(n.get("tech") or ""))
        lines.append(f"  {_mid(str(n['id']))}{open_}{text}{close}")
    for e in graph.get("edges") or []:
        arrow = "-->" if e.get("basis") == "declared" else "-.->"
        kind = re.sub(r"[^a-z_]", "", str(e.get("kind")))
        lines.append(f"  {_mid(str(e['source']))} {arrow}|{kind}| {_mid(str(e['target']))}")
    return "\n".join(lines)


def _with_rendering(graph: dict, snap: Snapshot | None) -> dict:
    """Copy of the graph with ``rendering`` (ssr/static) on Next.js / Nuxt frontends."""
    nodes = []
    rendering: dict[str, object] | None = None
    for n in graph.get("nodes") or []:
        if n.get("kind") == "frontend" and str(n.get("tech")) in SSR_FRAMEWORKS and "rendering" not in n:
            if n.get("tech") == "Next.js":
                rendering = rendering or nextjs_rendering(snap)
                n = {**n, "rendering": rendering["mode"], "rendering_reasons": rendering["reasons"]}
            else:
                n = {**n, "rendering": "ssr", "rendering_reasons": ["Nuxt renders on a Node.js server by default"]}
        nodes.append(n)
    return {**graph, "nodes": nodes}


def target_architectures(
    graph: dict, profile: dict, snap: Snapshot | None = None, basis: str = "code"
) -> dict[str, object]:
    """Per cloud: one row per component with its managed service, plus Mermaid diagrams.

    Shape: ``{"clouds": {aws, azure, gcp}, "source", "basis", "current_mermaid", "platform", "tooling"}``.
    ``basis`` is "code" (current architecture from the sources) or "requirements" (proposed architecture
    inferred from requirement text; there is no current architecture then)."""
    graph = _with_rendering(graph, snap)
    plat = platform(graph, profile)
    k8s = plat["key"] == "kubernetes"
    out: dict[str, object] = {
        "source": "deterministic",
        "basis": basis,
        "current_mermaid": mermaid(graph) if basis == "code" else "",
        "platform": {**plat, **{c: _platform_service(plat["key"], c) for c in CLOUDS}},
        # load generators / test harnesses: listed separately, never migrated as production components
        "tooling": [t.get("name") for t in graph.get("tooling") or []],
    }
    if basis == "requirements":
        out["proposed"] = {
            "nodes": graph.get("nodes") or [],
            "edges": graph.get("edges") or [],
            "mermaid": mermaid(graph),
        }
    clouds: dict[str, object] = {}
    for cloud in CLOUDS:
        rows = []
        for n in graph.get("nodes") or []:
            row: dict[str, object] = {
                "component": n["id"],
                "name": n["name"],
                "kind": n["kind"],
                "current": None if basis == "requirements" else (current_service_name(n) or n.get("tech")),
                "service": component_service(n, cloud, k8s),
                "strategy": "build" if basis == "requirements" else DEFAULT_STRATEGY.get(str(n["kind"]), "replatform"),
                "evidence": [ev["path"] for ev in (n.get("evidence") or [])][:4],
            }
            if existing_on(n, cloud):
                row["existing"] = True
            if n.get("default_profile") and basis != "requirements":
                row["strategy"] = "retain"
                row["note"] = (
                    "Default profile: embedded database for local runs and tests; keep it there and run "
                    "production on a managed database through a profile."
                )
            if n.get("rendering"):
                row["note"] = f"{'Server-rendered' if n['rendering'] == 'ssr' else 'Static export'}: " + "; ".join(
                    str(r) for r in n.get("rendering_reasons") or []
                )
            rows.append(row)
        clouds[cloud] = {
            "cloud": CLOUD_LABEL[cloud],
            "platform": _platform_service(plat["key"], cloud),
            "rows": rows,
            "mermaid": mermaid(graph, cloud, k8s),
        }
    out["clouds"] = clouds
    return out


def target_clouds(targets: object) -> dict[str, dict]:
    """Per-cloud blocks of ``profile.target_architectures``: new shape (``clouds``) or old reviews
    (cloud keys mixed with metadata at the top level)."""
    if not isinstance(targets, dict):
        return {}
    src = targets.get("clouds") if isinstance(targets.get("clouds"), dict) else targets
    return {c: src[c] for c in CLOUDS if isinstance(src.get(c), dict)}


# --- requirements-only reviews: proposed architecture from requirement text ---------------------
# (id, kind, name, service_key, pattern). Order matters for the diagram only.
REQ_COMPONENTS: tuple[tuple[str, str, str, str | None, str], ...] = (
    ("web", "frontend", "Web app", None, r"web ?app|website|web portal|portal|dashboard|browser|front-?end|\bui\b"),
    ("api", "service", "API / backend", None, r"\bapi\b|backend|back-end|rest\b|graphql|endpoint|integration"),
    ("db", "database", "Relational database", "PostgreSQL", r"database|store[sd]?\b|records?|accounts?|history|data"),
    (
        "queue",
        "queue",
        "Queue for bursts and background work",
        "queue",
        r"burst|spike|peak|queue|asynchron|\basync\b|background|batch|retr(y|ies)|high volume",
    ),
    ("worker", "worker", "Background worker", None, r"burst|spike|peak|queue|asynchron|background|batch"),
    (
        "scheduler",
        "cron",
        "Scheduler",
        None,
        r"schedul|daily|nightly|weekly|monthly|\bcron\b|reminder|recurring|every (day|hour|week|month)",
    ),
    (
        "storage",
        "storage",
        "Object storage",
        "object_storage",
        r"upload|attachment|\bfiles?\b|\bpdfs?\b|images?|photos?|documents?|export|backups?",
    ),
    ("email", "email", "Email delivery", "email", r"e-?mail|smtp|newsletter"),
    (
        "identity",
        "identity",
        "User sign-in",
        "identity",
        r"log ?in|sign[- ]?in|sign[- ]?up|\bsso\b|authenticat|single sign|\bmfa\b|2fa|user accounts?",
    ),
    (
        "payments",
        "external",
        "Payment provider (webhooks)",
        None,
        r"payment|stripe|paypal|billing|checkout|subscription|webhook",
    ),
    ("search", "search", "Search", "Elasticsearch", r"full[- ]text|search"),
    ("ai", "ai", "AI model", "ai_platform", r"\bai\b|\bllm\b|machine learning|chatbot|gpt|generative"),
    (
        "global",
        "ingress",
        "Global routing (multi-region)",
        "global_routing",
        r"multi-?region|multiple regions|global(ly)?|geo-?redundan|disaster recovery|across regions|"
        r"data residency|\b(australia|europe|\beu\b|uk|united kingdom|us and|asia)",
    ),
)
REQ_EDGES = (
    ("global", "web"),
    ("web", "api"),
    ("web", "identity"),
    ("api", "identity"),
    ("api", "db"),
    ("api", "queue"),
    ("queue", "worker"),
    ("worker", "db"),
    ("scheduler", "api"),
    ("api", "storage"),
    ("api", "email"),
    ("worker", "email"),
    ("payments", "api"),
    ("api", "search"),
    ("api", "ai"),
)


def requirements_graph(requirements: list[tuple[str, str]]) -> dict:
    """Proposed component graph inferred from requirement text (rules, no AI). Always has a web app or
    API and a database when there is any requirement text."""
    nodes: list[dict[str, object]] = []
    text_all = "\n".join(t for _, t in requirements)
    if not text_all.strip():
        return {"nodes": [], "edges": []}
    for cid, kind, name, key, pat in REQ_COMPONENTS:
        evidence = []
        for src_name, text in requirements:
            m = re.search(pat, text, re.I)
            if m:
                evidence.append({"path": src_name, "match": m.group(0)[:60]})
        if not evidence and cid not in ("api", "db"):
            continue
        node: dict[str, object] = {
            "id": cid,
            "kind": kind,
            "name": name,
            "tech": name,
            "origin": "requirements",
            "evidence": evidence,
        }
        if key:
            node["service_key"] = key
        if cid == "db" and re.search(r"document (store|database)|nosql|mongo", text_all, re.I):
            node.update(name="Document database", tech="Document database", service_key="MongoDB")
        nodes.append(node)
    ids = {str(n["id"]) for n in nodes}
    edges = [
        {"source": a, "target": b, "kind": "calls", "basis": "inferred"} for a, b in REQ_EDGES if a in ids and b in ids
    ]
    return {"nodes": nodes, "edges": edges, "source": "requirements"}


def requirements_targets(requirements: list[tuple[str, str]]) -> dict[str, object] | None:
    graph = requirements_graph(requirements)
    if not graph["nodes"]:
        return None
    return target_architectures(graph, {}, None, basis="requirements")


def _profile_note(n: dict) -> str:
    if n.get("default_profile"):
        return " | default profile: embedded database for local runs and tests; retain, do not retire"
    if n.get("profile"):
        state = "active" if n.get("profile_active") else "alternative"
        return f" | {state} datastore for the '{n['profile']}' profile"
    return ""


def graph_digest(graph: dict, limit: int = 2500) -> str:
    """Compact text form of the graph for the AI narrative call (no code, no env values)."""
    lines = [f"{n['id']} | {n['kind']} | {n.get('tech')}{_profile_note(n)}" for n in graph.get("nodes") or []]
    lines += [f"{e['source']} -> {e['target']} ({e['kind']})" for e in graph.get("edges") or []]
    lines += [f"auth: {a['approach']}" for a in graph.get("auth") or []]
    return "\n".join(lines)[:limit]


def _platform_service(key: str, cloud: str) -> str:
    if key == "serverless":
        return COMPONENT_SERVICES["function"][cloud]
    return SERVICES[key][1][cloud]
