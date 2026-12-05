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
