"""Deterministic service mapping: detected stack -> each cloud's managed equivalent.

Plain code, not AI. It grounds the AI cloud-options prompt and is rendered on the report even
when no model is available. Rows are either *detected* (a signal in the sources) or *baseline*
(capabilities every production product needs: storage, secrets, observability, CI/CD).
"""

from __future__ import annotations

import re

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
QUEUE_RE = re.compile(r"celery|bullmq|\bbull\b|amqp|rabbitmq|kafka|\bsqs\b|pubsub|pub/sub|servicebus|nats|\brq\b")


def _queue_signal(snap: Snapshot | None) -> bool:
    if snap is None:
        return False
    for f in snap.text_files():
        name = f.path.rsplit("/", 1)[-1].lower()
        if name in ("package.json", "requirements.txt", "pyproject.toml", "go.mod", "pom.xml", "gemfile", "pipfile"):
            if QUEUE_RE.search((f.text or "").lower()):
                return True
    return False


def service_mapping(profile: dict, snap: Snapshot | None = None) -> list[dict[str, object]]:
    """Return mapping rows: {key, capability, basis, detected_from, aws, azure, gcp}."""
    rows: list[dict[str, object]] = []

    def add(key: str, basis: str, detected_from: str) -> None:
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
    if _queue_signal(snap):
        add("queue", "detected", "queue/messaging library in dependency manifests")
    if frameworks & FRONTEND:
        add("cdn", "detected", ", ".join(sorted(frameworks & FRONTEND)))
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
# Cross-cloud equivalents for IaC resources (key = arch_iac equivalence). The source cloud's own
# service is shown as "current: <service>"; the other two clouds get the equivalent.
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
AI_PLATFORM = {
    "aws": "Amazon Bedrock",
    "azure": "Azure OpenAI in Azure AI Foundry",
    "gcp": "Vertex AI (Gemini)",
}


def iac_service(node: dict, cloud: str) -> str | None:
    """Equivalent of an IaC-declared resource on ``cloud``; ``current: <service>`` on its own cloud."""
    eq = IAC_EQUIVALENTS.get(str(node.get("equivalence") or ""))
    if not eq or node.get("provider") not in CLOUDS:
        return None
    if node["provider"] == cloud:
        return f"current: {node.get('tech') or eq[cloud]}"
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
    if kind == "ai":
        home = node.get("ai_provider")
        if home == cloud:
            return f"current: {node.get('name')} on {AI_PLATFORM[cloud]}"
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


def target_architectures(graph: dict, profile: dict) -> dict[str, object]:
    """Per cloud: one row per current component with its managed service, plus Mermaid diagrams."""
    plat = platform(graph, profile)
    k8s = plat["key"] == "kubernetes"
    out: dict[str, object] = {
        "source": "deterministic",
        "current_mermaid": mermaid(graph),
        "platform": {**plat, **{c: _platform_service(plat["key"], c) for c in CLOUDS}},
        # load generators / test harnesses: listed separately, never migrated as production components
        "tooling": [t.get("name") for t in graph.get("tooling") or []],
    }
    for cloud in CLOUDS:
        rows = [
            {
                "component": n["id"],
                "name": n["name"],
                "kind": n["kind"],
                "current": n.get("tech"),
                "service": component_service(n, cloud, k8s),
                "strategy": DEFAULT_STRATEGY.get(str(n["kind"]), "replatform"),
                "evidence": [ev["path"] for ev in (n.get("evidence") or [])][:4],
            }
            for n in graph.get("nodes") or []
        ]
        out[cloud] = {
            "cloud": CLOUD_LABEL[cloud],
            "platform": _platform_service(plat["key"], cloud),
            "rows": rows,
            "mermaid": mermaid(graph, cloud, k8s),
        }
    return out


def graph_digest(graph: dict, limit: int = 2500) -> str:
    """Compact text form of the graph for the AI narrative call (no code, no env values)."""
    lines = [f"{n['id']} | {n['kind']} | {n.get('tech')}" for n in graph.get("nodes") or []]
    lines += [f"{e['source']} -> {e['target']} ({e['kind']})" for e in graph.get("edges") or []]
    lines += [f"auth: {a['approach']}" for a in graph.get("auth") or []]
    return "\n".join(lines)[:limit]


def _platform_service(key: str, cloud: str) -> str:
    if key == "serverless":
        return COMPONENT_SERVICES["function"][cloud]
    return SERVICES[key][1][cloud]
