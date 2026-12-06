"""Cost and efficiency analysis over IaC, Kubernetes, Compose, serverless manifests and the architecture graph.

No prices are invented: findings describe cost *drivers* and *relative* levels (lower / similar / higher)
with evidence, and per-cloud advice names pricing models (on-demand, serverless, reserved/committed,
spot) rather than amounts. Pure function over a read-only snapshot.
"""

from __future__ import annotations

import posixpath
import re
from typing import Any

from acf.domains.review.analyzers.base import RawFinding, Snapshot, line_of, snippet

NONPROD_PATH = re.compile(
    r"(^|[/_.\-])(dev|develop|development|staging|stage|stg|test|testing|qa|sandbox|nonprod)([/_.\-]|$)", re.I
)
TF_RES = re.compile(r'(?m)^\s*resource\s+"(\w+)"\s+"([\w-]+)"\s*\{')
YAML_DOC_SPLIT = re.compile(r"(?m)^---[^\n]*$")
K8S_KIND = re.compile(r"(?m)^kind:\s*(\w+)")
SCHEDULER = re.compile(
    r"aws_autoscaling_schedule|instance[_-]?scheduler|aws_scheduler_schedule|stop[_-]?start|downscaler", re.I
)
BUILD_STEP = re.compile(
    r"(?mi)^\s*RUN\s+.*\b(npm (ci|install)|yarn( install)?\b|pnpm install|pip install|poetry install|go build|mvn |gradle |cargo build|dotnet (build|publish)|apt-get install)"
)
SLIM_BASE = re.compile(r"(?i)(alpine|slim|distroless|scratch|chiseled|-minimal|ubi-micro|busybox)")
CRON_CMD = re.compile(r"(?i)\b(cron|crond|crontab|schedule:run|celery\s+beat|while\s+true.*sleep|sleep\s+\d{3,})")


def _ev(path: str, text: str, idx: int) -> dict[str, object]:
    ln = line_of(text, idx)
    return {"type": "code", "path": path, "line": ln, "snippet": snippet(text, ln)}


def _block(text: str, start: int, limit: int = 4000) -> str:
    """Body of the HCL block opening at ``start`` (brace-balanced, bounded)."""
    i = text.find("{", start)
    if i < 0:
        return ""
    depth = 0
    for j in range(i, min(len(text), i + limit)):
        c = text[j]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return text[i : j + 1]
    return text[i : i + limit]


def _cpu(v: str) -> float | None:
    v = v.strip("\"' ")
    try:
        return float(v[:-1]) / 1000 if v.endswith("m") else float(v)
    except ValueError:
        return None


def _mem_gi(v: str) -> float | None:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(Ki|Mi|Gi|Ti|K|M|G|T)?", v.strip("\"' "))
    if not m:
        return None
    n, unit = float(m.group(1)), m.group(2) or ""
    return n * {"Ki": 1 / 1024**2, "Mi": 1 / 1024, "Gi": 1, "Ti": 1024, "K": 1e-6, "M": 1e-3, "G": 1, "T": 1000}.get(
        unit, 1 / 1024**3
    )


def _large_instance(value: str) -> bool:
    v = value.lower()
    if re.search(r"\.metal\b", v):
        return True
    m = re.search(r"\.(\d+)xlarge\b", v)  # AWS: m5.4xlarge, db.r6g.8xlarge
    if m:
        return int(m.group(1)) >= 4
    m = re.fullmatch(r"[a-z]\w*-(standard|highmem|highcpu)-(\d+)", v)  # GCP: n2-standard-16
    if m:
        return int(m.group(2)) >= 16
    m = re.fullmatch(r"standard_[a-z]+(\d+)[a-z_0-9]*", v)  # Azure: Standard_D16s_v5
    if m:
        return int(m.group(1)) >= 16
    return False


# rule: (title, impact, effort, description, recommendation, {cloud: advice})
RULES: dict[str, tuple[str, str, str, str, str, dict[str, str]]] = {
    "cost.k8s-fixed-replicas": (
        "Fixed replica counts without autoscaling",
        "medium",
        "S",
        "Workloads run a fixed number of replicas (3 or more) and no HorizontalPodAutoscaler or KEDA ScaledObject "
        "targets them, so capacity is sized for peak load around the clock.",
        "Add a HorizontalPodAutoscaler (CPU/memory or request-rate) with a lower minReplicas, plus cluster "
        "autoscaling so nodes are released when pods scale in.",
        {
            "aws": "EKS: HPA plus Karpenter or Cluster Autoscaler; consider Fargate profiles for spiky workloads.",
            "azure": "AKS: HPA plus cluster autoscaler or KEDA; Azure Container Apps scales to zero natively.",
            "gcp": "GKE: HPA plus cluster autoscaler, or GKE Autopilot (billed per pod request).",
        },
    ),
    "cost.k8s-large-requests": (
        "Large Kubernetes resource requests",
        "medium",
        "S",
        "Containers request 2 or more CPUs or 4 GiB or more of memory. Requests reserve node capacity whether or not "
        "it is used, so over-sized requests are a direct driver of node count.",
        "Right-size requests from observed usage (e.g. Vertical Pod Autoscaler in recommendation mode) and keep "
        "limits close to real peaks.",
        {
            "aws": "Use VPA recommendations or Container Insights; Karpenter can pick smaller instance types.",
            "azure": "Use VPA recommendations and Azure Monitor container insights on AKS.",
            "gcp": "Use GKE cost-optimisation insights and VPA recommendations; Autopilot bills by request.",
        },
    ),
    "cost.always-on-scheduled": (
        "Always-on container for a scheduled or bursty job",
        "medium",
        "S",
        "A long-running container exists only to run scheduled work (cron, a sleep loop or a beat scheduler). It "
        "consumes capacity between runs.",
        "Run the job as a scheduled task that only exists while it runs (Kubernetes CronJob, scheduled serverless "
        "container job or function).",
        {
            "aws": "EventBridge Scheduler triggering ECS Fargate tasks or Lambda.",
            "azure": "Azure Container Apps jobs (scheduled) or Azure Functions timer trigger.",
            "gcp": "Cloud Scheduler with Cloud Run jobs or Cloud Run functions.",
        },
    ),
    "cost.nat-per-az": (
        "NAT gateway per availability zone",
        "medium",
        "S",
        "A NAT gateway is created per availability zone (count/for_each or one_nat_gateway_per_az). Each NAT "
        "gateway is billed hourly plus per GB processed; in non-production one shared gateway is usually enough.",
        "Use a single NAT gateway outside production, and VPC endpoints / private access for cloud-service traffic "
        "so it does not pass through NAT.",
        {
            "aws": "single_nat_gateway in non-prod; gateway endpoints for S3/DynamoDB (no NAT processing).",
            "azure": "One NAT Gateway per VNet where possible; Private Endpoints / service endpoints for PaaS traffic.",
            "gcp": "Cloud NAT is regional; use Private Google Access so API traffic skips NAT.",
        },
    ),
    "cost.storage-no-lifecycle": (
        "Object storage without lifecycle rules",
        "medium",
        "S",
        "Buckets are declared but no lifecycle rule transitions or expires objects, so storage grows forever in the "
        "most expensive class (and old versions accumulate when versioning is on).",
        "Add lifecycle rules: transition infrequently read data to colder classes and expire temporary objects and "
        "noncurrent versions.",
        {
            "aws": "aws_s3_bucket_lifecycle_configuration; consider S3 Intelligent-Tiering for unknown access patterns.",
            "azure": "Blob Storage lifecycle management policies (hot to cool/cold/archive).",
            "gcp": "lifecycle_rule on google_storage_bucket or Autoclass.",
        },
    ),
    "cost.dynamodb-provisioned": (
        "Provisioned DynamoDB capacity without autoscaling",
        "medium",
        "S",
        "Tables use provisioned read/write capacity and no Application Auto Scaling target is defined, so capacity "
        "is fixed at the configured level regardless of traffic.",
        "Use on-demand capacity for unpredictable traffic, or add auto scaling (and reserved capacity for a steady "
        "baseline).",
        {
            "aws": "billing_mode = PAY_PER_REQUEST, or aws_appautoscaling_target/policy for read and write capacity.",
            "azure": "Cosmos DB: serverless or autoscale throughput instead of fixed manual RU/s.",
            "gcp": "Firestore is billed per operation; Bigtable supports autoscaling.",
        },
    ),
    "cost.multi-az-nonprod": (
        "Multi-AZ database in a non-production configuration",
        "medium",
        "S",
        "multi_az / zone-redundant HA is enabled in a file that looks like a development, test or staging "
        "configuration. A standby replica roughly doubles the database instance footprint.",
        "Disable multi-AZ outside production; keep it (and backups) where availability matters.",
        {
            "aws": "multi_az = false for RDS in non-prod; Aurora Serverless v2 can scale low for dev.",
            "azure": "Disable zone-redundant high availability on Flexible Server in non-prod.",
            "gcp": "Use zonal (not regional) Cloud SQL availability in non-prod.",
        },
    ),
    "cost.large-instance": (
        "Large instance or machine types",
        "medium",
        "M",
        "Infrastructure code requests large instance/machine types (4xlarge and above, metal, or 16+ vCPU "
        "families). Without utilisation evidence these are a common over-provisioning driver.",
        "Validate utilisation and right-size; for steady usage commit (reserved / savings plans / committed use), "
        "for interruptible work use spot capacity.",
        {
            "aws": "Compute Optimizer recommendations; Savings Plans for steady load; Spot for fault-tolerant work.",
            "azure": "Azure Advisor right-sizing; Reservations or Savings Plan for compute; Spot VMs for batch.",
            "gcp": "Recommender right-sizing; committed use discounts; Spot VMs for batch.",
        },
    ),
    "cost.log-retention": (
        "Log groups without a retention period",
        "medium",
        "S",
        "Log groups are declared without retention (or with retention 0 = never expire), so log storage grows "
        "without bound.",
        "Set an explicit retention per environment and archive what must be kept to cheaper object storage.",
        {
            "aws": "retention_in_days on aws_cloudwatch_log_group; export long-term logs to S3.",
            "azure": "Set Log Analytics workspace / table retention; use Basic or Auxiliary logs for verbose data.",
            "gcp": "Set retention on Cloud Logging buckets; exclude noisy logs with sink exclusions.",
        },
    ),
    "cost.nonprod-always-on": (
        "Non-production environment runs around the clock",
        "low",
        "S",
        "Development, test or staging configurations create instances, databases or node groups and no start/stop "
        "schedule is defined, so they run outside working hours too.",
        "Schedule non-production compute to stop outside working hours, or use scale-to-zero platforms for dev.",
        {
            "aws": "Instance Scheduler on AWS or EventBridge Scheduler; Aurora Serverless v2 / Fargate for dev.",
            "azure": "Start/Stop VMs v2, AKS cluster stop/start; Container Apps scale to zero.",
            "gcp": "Instance schedules on Compute Engine; Cloud Run scales to zero.",
        },
    ),
    "cost.cdn-missing": (
        "Static frontend without a CDN",
        "medium",
        "S",
        "A frontend is part of the architecture but no CDN is declared. Serving static assets from application "
        "containers drives compute and egress that a CDN cache absorbs.",
        "Serve static assets from object storage behind a CDN with long cache lifetimes for hashed assets.",
        {
            "aws": "S3 + CloudFront (CloudFront has an always-free usage allowance) or Amplify Hosting.",
            "azure": "Azure Static Web Apps (free plan available) or Blob Storage + Front Door.",
            "gcp": "Cloud Storage + Cloud CDN, or Firebase Hosting (free tier available).",
        },
    ),
    # Variant of cost.cdn-missing (same rule id) for server-rendered frontends: only static assets go to a CDN.
    "cost.cdn-missing@ssr": (
        "Web frontend without a CDN for static assets",
        "medium",
        "S",
        "A server-rendered web frontend is part of the architecture but no CDN is declared. Its static assets "
        "(JavaScript bundles, images, fonts) are served by the application server, which drives compute and "
        "egress that a CDN cache absorbs; pages still render on the server.",
        "Put a CDN in front of the app and cache the static asset paths (for Next.js, /_next/static and public/) "
        "with long lifetimes; keep dynamic pages and API routes on the server.",
        {
            "aws": "CloudFront in front of App Runner / ECS (CloudFront has an always-free usage allowance), or "
            "Amplify Hosting (SSR).",
            "azure": "Azure Front Door in front of Container Apps / App Service, or Static Web Apps hybrid Next.js.",
            "gcp": "Cloud CDN on the load balancer in front of Cloud Run, or Firebase App Hosting.",
        },
    ),
    "cost.cross-region": (
        "Resources spread across several regions",
        "low",
        "M",
        "Infrastructure code targets more than one region. Data transfer between regions is billed, and duplicated "
        "regional infrastructure multiplies fixed costs.",
        "Keep chatty components in one region; replicate across regions only for explicit DR/latency requirements.",
        {
            "aws": "Inter-region transfer is billed per GB; prefer same-region endpoints and S3 replication only where needed.",
            "azure": "Inter-region bandwidth is billed; co-locate dependent services in one region pair.",
            "gcp": "Inter-region egress is billed; prefer regional over multi-regional resources where possible.",
        },
    ),
    "cost.duplicate-backing": (
        "Several technologies for the same backing service",
        "low",
        "M",
        "More than one cache or queue technology is in use. Each one is a separate always-on service to run, "
        "monitor and pay for.",
        "Consolidate onto one cache and one messaging technology unless a requirement needs both.",
        {
            "aws": "One ElastiCache (Valkey/Redis) cluster and SQS/SNS or MSK, not several.",
            "azure": "One Azure Cache for Redis and Service Bus or Event Hubs, not several.",
            "gcp": "One Memorystore instance and Pub/Sub.",
        },
    ),
    "cost.self-hosted-data": (
        "Self-hosted data services in containers",
        "low",
        "M",
        "Databases, caches, queues or search engines run as containers. Self-hosting trades a lower unit price for "
        "operational effort (backups, patching, failover); small instances are often cheaper overall as managed or "
        "serverless tiers, while very large steady workloads can be cheaper self-managed.",
        "Compare managed (including serverless and burstable tiers) against the operating effort of the containers.",
        {
            "aws": "RDS / Aurora Serverless v2, ElastiCache Serverless, Amazon MQ / SQS; several have free-tier options.",
            "azure": "Flexible Server (burstable), Azure Cache for Redis, Service Bus; Azure free account services.",
            "gcp": "Cloud SQL, Memorystore, Pub/Sub (Pub/Sub has a monthly free allowance).",
        },
    ),
    "cost.lambda-extremes": (
        "Extreme function memory or timeout",
        "low",
        "S",
        "Functions are configured with very high memory (3 GB or more) or very long timeouts (10 minutes or "
        "more). Function cost scales with memory x duration, and long timeouts let stuck invocations bill for "
        "longer.",
        "Tune memory from measurements (e.g. AWS Lambda Power Tuning) and set timeouts close to real durations; move "
        "long jobs to containers/jobs.",
        {
            "aws": "AWS Lambda Power Tuning; Arm (Graviton) functions; ECS/Batch for long jobs.",
            "azure": "Azure Functions Flex Consumption with right-sized instance memory; Container Apps jobs for long work.",
            "gcp": "Right-size Cloud Run functions memory/CPU; Cloud Run jobs for long work.",
        },
    ),
    "cost.docker-single-stage": (
        "Single-stage image with build tooling",
        "low",
        "S",
        "Dockerfiles build the application in a full (non-slim) base image without a separate runtime stage, so "
        "compilers and dev dependencies ship in the runtime image: more registry storage, slower pulls and cold "
        "starts.",
        "Use a multi-stage build that copies only the build output into a slim or distroless runtime image.",
        {
            "aws": "Smaller images pull faster on Fargate/Lambda; enable ECR lifecycle policies for old images.",
            "azure": "Smaller images help Container Apps cold starts; enable ACR retention/purge.",
            "gcp": "Smaller images help Cloud Run cold starts; Artifact Registry cleanup policies.",
        },
    ),
    "cost.n-plus-one": (
        "Database queries in loops (performance cost)",
        "low",
        "S",
        "The code issues database queries inside loops (see the performance findings). Each extra round trip "
        "consumes database capacity and request time, which on per-request or per-capacity billing becomes cost.",
        "Batch the queries; the database tier can then stay smaller.",
        {
            "aws": "Fewer queries lower RDS/Aurora capacity needs and Lambda duration.",
            "azure": "Fewer queries lower vCore/DTU or Cosmos DB RU consumption.",
            "gcp": "Fewer queries lower Cloud SQL capacity needs and Cloud Run request time.",
        },
    ),
}
SEVERITY = {"high": "medium", "medium": "low", "low": "low"}


def _k8s(snap: Snapshot, hit) -> None:
    docs: list[tuple[str, str, int, str]] = []
    hpa_targets: set[str] = set()
    for f in snap.files.values():
        if not f.text or not f.path.endswith((".yml", ".yaml")):
            continue
        offset = 0
        for part in YAML_DOC_SPLIT.split(f.text):
            m = K8S_KIND.search(part)
            if m:
                kind = m.group(1)
                if kind in ("HorizontalPodAutoscaler", "ScaledObject"):
                    for t in re.finditer(r"(?m)^\s+name:\s*[\"']?([\w.-]+)", part):
                        hpa_targets.add(t.group(1))
                elif kind in ("Deployment", "StatefulSet"):
                    docs.append((f.path, f.text, offset, part))
            offset += len(part) + 4
    for path, text, offset, doc in docs:
        name = re.search(r"(?m)^metadata:\s*\n(?:\s+.*\n)*?\s+name:\s*[\"']?([\w.-]+)", doc)
        nm = name.group(1) if name else ""
        rep = re.search(r"(?m)^\s+replicas:\s*(\d+)", doc)
        if rep and int(rep.group(1)) >= 3 and nm not in hpa_targets:
            hit("cost.k8s-fixed-replicas", path, text, max(0, text.find(rep.group(0), offset)))
        for m in re.finditer(r"(?m)^(\s+)requests:\s*\n((?:\1\s+.*\n?)+)", doc):
            body = m.group(2)
            cpu = re.search(r"cpu:\s*([\"']?[\d.]+m?[\"']?)", body)
            mem = re.search(r"memory:\s*([\"']?[\d.]+\w*[\"']?)", body)
            big = (cpu and (_cpu(cpu.group(1)) or 0) >= 2) or (mem and (_mem_gi(mem.group(1)) or 0) >= 4)
            if big:
                hit("cost.k8s-large-requests", path, text, max(0, text.find(m.group(0), offset)))


def _terraform(snap: Snapshot, hit, drivers: list[dict[str, object]]) -> None:
    tf = [f for f in snap.files.values() if f.text and f.path.endswith((".tf", ".tfvars"))]
    alltext = "\n".join(f.text or "" for f in tf)
    has_lifecycle = bool(re.search(r"aws_s3_bucket_lifecycle_configuration|lifecycle_rule\s*\{", alltext))
    has_ddb_scaling = bool(re.search(r"aws_appautoscaling_target[\s\S]{0,800}dynamodb", alltext))
    has_scheduler = bool(SCHEDULER.search(alltext))
    regions: set[str] = set()
    counts: dict[str, int] = {}
    for f in tf:
        t = f.text or ""
        nonprod = bool(NONPROD_PATH.search(f.path))
        for m in re.finditer(r'(?m)^\s*(region|location)\s*=\s*"([a-z]{2,}-?[a-z]+-?\d?[a-z]*\d?)"', t):
            regions.add(m.group(2))
        for m in TF_RES.finditer(t):
            rtype = m.group(1)
            counts[rtype] = counts.get(rtype, 0) + 1
            body = _block(t, m.start())
            if rtype == "aws_nat_gateway" and re.search(r"\b(count|for_each)\s*=", body):
                hit("cost.nat-per-az", f.path, t, m.start())
            elif (
                rtype in ("aws_s3_bucket", "google_storage_bucket")
                and not has_lifecycle
                and "lifecycle_rule" not in body
            ):
                hit("cost.storage-no-lifecycle", f.path, t, m.start())
            elif rtype == "aws_dynamodb_table":
                provisioned = 'billing_mode = "PROVISIONED"' in re.sub(r"\s+", " ", body) or (
                    "read_capacity" in body and "PAY_PER_REQUEST" not in body
                )
                if provisioned and not has_ddb_scaling:
                    hit("cost.dynamodb-provisioned", f.path, t, m.start())
            elif rtype == "aws_cloudwatch_log_group":
                ret = re.search(r"retention_in_days\s*=\s*(\d+)", body)
                if not ret or ret.group(1) == "0":
                    hit("cost.log-retention", f.path, t, m.start())
            elif rtype in ("aws_lambda_function",):
                mem = re.search(r"memory_size\s*=\s*(\d+)", body)
                to = re.search(r"\btimeout\s*=\s*(\d+)", body)
                if (mem and int(mem.group(1)) >= 3008) or (to and int(to.group(1)) >= 600):
                    hit("cost.lambda-extremes", f.path, t, m.start())
            if (
                nonprod
                and rtype
                in (
                    "aws_instance",
                    "aws_db_instance",
                    "aws_rds_cluster",
                    "aws_eks_node_group",
                    "google_compute_instance",
                    "google_sql_database_instance",
                    "azurerm_linux_virtual_machine",
                    "azurerm_windows_virtual_machine",
                )
                and not has_scheduler
            ):
                hit("cost.nonprod-always-on", f.path, t, m.start())
        for m in re.finditer(r"\b(one_nat_gateway_per_az\s*=\s*true|single_nat_gateway\s*=\s*false)", t):
            hit("cost.nat-per-az", f.path, t, m.start())
        if nonprod:
            for m in re.finditer(
                r"\bmulti_az\s*=\s*true|high_availability\s*\{\s*mode\s*=\s*\"ZoneRedundant\"|availability_type\s*=\s*\"REGIONAL\"",
                t,
            ):
                hit("cost.multi-az-nonprod", f.path, t, m.start())
        for m in re.finditer(
            r'(?m)\b(instance_type|instance_class|machine_type|vm_size|size|node_type|instance_types)\s*=\s*\[?\s*"([\w.\-]+)"',
            t,
        ):
            if _large_instance(m.group(2)):
                hit("cost.large-instance", f.path, t, m.start())
    if len(regions) > 1:
        hit(
            "cost.cross-region",
            "",
            "",
            0,
            ev={"type": "config", "path": "terraform", "detail": ", ".join(sorted(regions)[:8])},
        )
    for rtype, label in (
        ("aws_nat_gateway", "NAT gateways (hourly + per-GB processing)"),
        ("aws_lb", "Load balancers (hourly + capacity units)"),
        ("aws_db_instance", "Relational database instances (always-on)"),
        ("aws_instance", "EC2 instances (always-on)"),
        ("aws_eks_cluster", "EKS control plane (hourly per cluster)"),
        ("google_container_cluster", "GKE clusters"),
        ("azurerm_kubernetes_cluster", "AKS clusters"),
    ):
        if counts.get(rtype):
            drivers.append({"driver": label, "count": counts[rtype], "source": "terraform", "level": "fixed"})


def _serverless(snap: Snapshot, hit) -> None:
    for f in snap.files.values():
        if not f.text or posixpath.basename(f.path) not in (
            "serverless.yml",
            "serverless.yaml",
            "template.yaml",
            "template.yml",
        ):
            continue
        for m in re.finditer(r"(?m)^\s*(memorySize|MemorySize|timeout|Timeout):\s*(\d+)", f.text):
            key, val = m.group(1).lower(), int(m.group(2))
            if (key == "memorysize" and val >= 3008) or (key == "timeout" and val >= 600):
                hit("cost.lambda-extremes", f.path, f.text, m.start())


def _containers(snap: Snapshot, hit) -> None:
    for f in snap.files.values():
        t = f.text or ""
        base = posixpath.basename(f.path).lower()
        if base == "dockerfile" or base.startswith("dockerfile.") or base.endswith(".dockerfile"):
            froms = re.findall(r"(?mi)^\s*FROM\s+(\S+)", t)
            if len(froms) == 1 and not SLIM_BASE.search(froms[0]) and BUILD_STEP.search(t):
                hit("cost.docker-single-stage", f.path, t, re.search(r"(?mi)^\s*FROM", t).start())  # type: ignore[union-attr]
        elif base in ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"):
            for m in re.finditer(r"(?m)^\s+(command|entrypoint):\s*(.+)$", t):
                if CRON_CMD.search(m.group(2)):
                    hit("cost.always-on-scheduled", f.path, t, m.start())
        elif f.path.endswith((".yml", ".yaml")):
            for part in YAML_DOC_SPLIT.split(t):
                if re.search(r"(?m)^kind:\s*Deployment\b", part):
                    for m in re.finditer(r"(?m)^\s+(command|args):\s*(.+)$", part):
                        if CRON_CMD.search(m.group(2)):
                            hit("cost.always-on-scheduled", f.path, t, max(0, t.find(m.group(0))))


def _graph(graph: dict[str, Any], snap: Snapshot, hit, drivers: list[dict[str, object]]) -> None:
    nodes: list[dict[str, Any]] = graph.get("nodes") or []

    def paths(ns: list[dict[str, Any]]) -> list[dict[str, object]]:
        return [
            {
                "type": "config",
                "path": str((n.get("evidence") or [{}])[0].get("path") or ""),
                "detail": f"{n['name']} ({n.get('tech')})",
            }
            for n in ns[:10]
        ]

    has_cdn = any(n["kind"] == "cdn" for n in nodes) or any(
        re.search(
            r"aws_cloudfront_distribution|google_compute_backend_bucket|azurerm_cdn|azurerm_frontdoor|cloudflare",
            f.text or "",
        )
        for f in snap.files.values()
        if f.path.endswith((".tf", ".yml", ".yaml", ".json"))
    )
    frontends = [n for n in nodes if n["kind"] == "frontend"]
    if frontends and not has_cdn and any(n.get("origin") != "inferred" for n in frontends):
        from acf.domains.review import cloud_map  # local: cloud_map is a consumer of this module's output

        rendered = cloud_map._with_rendering({"nodes": frontends}, snap)["nodes"]
        server = any(n.get("rendering") == "ssr" for n in rendered)
        for e in paths(frontends):
            hit("cost.cdn-missing@ssr" if server else "cost.cdn-missing", "", "", 0, ev=e)
    for kind in ("cache", "queue"):
        techs = {str(n.get("tech")) for n in nodes if n["kind"] == kind and n.get("tech")}
        if len(techs) > 1:
            for e in paths([n for n in nodes if n["kind"] == kind]):
                hit("cost.duplicate-backing", "", "", 0, ev=e)
    self_hosted = [
        n
        for n in nodes
        if n["kind"] in ("database", "cache", "queue", "search")
        and n.get("origin") in ("compose", "kubernetes", "helm")
    ]
    for e in paths(self_hosted):
        hit("cost.self-hosted-data", "", "", 0, ev=e)
    cron_containers = [n for n in nodes if n["kind"] == "cron" and n.get("origin") in ("compose", "dockerfile")]
    for e in paths(cron_containers):
        hit("cost.always-on-scheduled", "", "", 0, ev=e)
    by_kind: dict[str, int] = {}
    for n in nodes:
        by_kind[n["kind"]] = by_kind.get(n["kind"], 0) + 1
    always_on = sum(by_kind.get(k, 0) for k in ("service", "worker", "database", "cache", "queue", "search"))
    if always_on:
        drivers.append(
            {
                "driver": "Always-on components (services, workers, data stores)",
                "count": always_on,
                "source": "architecture",
                "level": "fixed",
            }
        )
    if by_kind.get("function"):
        drivers.append(
            {
                "driver": "Serverless functions (billed per request and duration)",
                "count": by_kind["function"],
                "source": "architecture",
                "level": "usage",
            }
        )
    if by_kind.get("ai"):
        drivers.append(
            {
                "driver": "AI model APIs (billed per token / request)",
                "count": by_kind["ai"],
                "source": "architecture",
                "level": "usage",
            }
        )


def analyze(
    snap: Snapshot, graph: dict[str, Any] | None, prior: list[RawFinding] | None = None
) -> tuple[list[RawFinding], dict[str, object]]:
    """Cost findings (area ``cost``) and ``profile.cost`` = {drivers, opportunities}."""
    groups: dict[str, list[dict[str, object]]] = {}

    def hit(rule: str, path: str, text: str, idx: int, ev: dict[str, object] | None = None) -> None:
        item = ev or _ev(path, text, idx)
        bucket = groups.setdefault(rule, [])
        if item not in bucket:
            bucket.append(item)

    drivers: list[dict[str, object]] = []
    _k8s(snap, hit)
    _terraform(snap, hit, drivers)
    _serverless(snap, hit)
    _containers(snap, hit)
    _graph(graph or {}, snap, hit, drivers)
    loops = [f for f in prior or [] if f.rule_id == "perf.n-plus-one"]
    for f in loops:
        for e in f.evidence[:10]:
            hit("cost.n-plus-one", "", "", 0, ev=dict(e))

    findings: list[RawFinding] = []
    opportunities: list[dict[str, object]] = []
    for rule, meta in RULES.items():
        ev = groups.get(rule)
        if not ev:
            continue
        title, impact, effort, desc, rec, clouds = meta
        findings.append(
            RawFinding(
                "cost",
                SEVERITY[impact],
                title,
                desc,
                rec + " " + " ".join(f"{c.upper()}: {a}" for c, a in clouds.items()),
                rule.split("@")[0],
                ev[:25],
                effort,
            )
        )
        opportunities.append(
            {
                "rule_id": rule.split("@")[0],
                "title": title,
                "impact": impact,
                "effort": effort,
                "description": desc,
                "recommendation": rec,
                "evidence": ev[:10],
                "occurrences": len(ev),
                "clouds": clouds,
            }
        )
    order = {"high": 0, "medium": 1, "low": 2}
    opportunities.sort(key=lambda o: (order[str(o["impact"])], -int(o["occurrences"])))  # type: ignore[call-overload]
    return findings, {
        "source": "deterministic",
        "note": "Relative cost levels and drivers only; no prices are estimated.",
        "drivers": drivers,
        "opportunities": opportunities,
    }


# Pricing-model guidance per target component kind and cloud. Text only, no prices.
PRICING: dict[str, dict[str, str]] = {
    "compute": {
        "aws": "Fargate: on-demand per vCPU/GB-second; Compute Savings Plans for steady load; Fargate Spot for "
        "interruptible tasks. EKS nodes: Savings Plans/Reserved Instances or Spot via Karpenter.",
        "azure": "Container Apps: consumption billing with a monthly free grant and scale to zero; dedicated workload "
        "profiles for steady load. AKS nodes: Reservations / Savings Plan, Spot node pools.",
        "gcp": "Cloud Run: request- or instance-based billing with a free tier and scale to zero; committed use "
        "discounts for steady load. GKE: Spot VMs / Autopilot per-pod billing.",
    },
    "function": {
        "aws": "Lambda: per request and GB-second, always-free monthly allowance; Compute Savings Plans apply; Arm is "
        "lower cost per GB-second than x86.",
        "azure": "Functions Flex Consumption/Consumption: per execution and GB-second with a monthly free grant; "
        "Premium plan for always-warm instances.",
        "gcp": "Cloud Run functions: per invocation and compute time with a free tier; minimum instances add idle cost.",
    },
    "database": {
        "aws": "RDS/Aurora: on-demand instances or Reserved Instances for steady load; Aurora Serverless v2 for "
        "variable load; Graviton classes cost less than comparable x86. Check the current free tier for small instances.",
        "azure": "Flexible Server: Burstable tier for dev/small; reserved capacity for steady vCores; stop/start for "
        "non-prod. Free account includes limited hours.",
        "gcp": "Cloud SQL: committed use discounts for steady load; shared-core machines for dev; stop instances in "
        "non-prod.",
    },
    "cache": {
        "aws": "ElastiCache: on-demand or reserved nodes; ElastiCache Serverless for variable load; Valkey engine "
        "is priced lower than Redis OSS.",
        "azure": "Azure Cache for Redis: tier choice drives cost (Basic for dev, Standard/Premium for prod); "
        "reservations for steady use.",
        "gcp": "Memorystore: provisioned capacity billed hourly; committed use discounts available.",
    },
    "queue": {
        "aws": "SQS/SNS: per request with a monthly free allowance; MSK is provisioned (or MSK Serverless) and "
        "always-on.",
        "azure": "Service Bus: Basic/Standard per operation, Premium per messaging unit (always-on); Event Hubs per "
        "throughput unit.",
        "gcp": "Pub/Sub: per data volume with a monthly free allowance.",
    },
    "search": {
        "aws": "OpenSearch Service: instance hours (reserved instances available) or OpenSearch Serverless (OCU-based, "
        "has a minimum).",
        "azure": "Azure AI Search: billed per search unit by tier; Free tier for small dev indexes.",
        "gcp": "Elastic Cloud: provisioned deployments; Vertex AI Search: per query.",
    },
    "storage": {
        "aws": "S3: per GB-month by storage class plus requests and egress; lifecycle rules / Intelligent-Tiering.",
        "azure": "Blob Storage: hot/cool/cold/archive tiers plus operations; lifecycle management; reserved capacity.",
        "gcp": "Cloud Storage: Standard/Nearline/Coldline/Archive plus operations; Autoclass; always-free allowance "
        "in some regions.",
    },
    "cdn": {
        "aws": "CloudFront: per GB and request with an always-free monthly allowance; reduces origin compute and egress.",
        "azure": "Static Web Apps has a Free plan; Front Door bills base fee plus transfer.",
        "gcp": "Cloud CDN per GB cache egress and lookups; Firebase Hosting has a free tier.",
    },
    "ai": {
        "aws": "Bedrock: on-demand per token, batch inference at a discount, provisioned throughput for steady load.",
        "azure": "Azure OpenAI: pay-as-you-go per token, provisioned throughput units, batch at a discount.",
        "gcp": "Vertex AI: per token/character, batch prediction at a discount, provisioned throughput.",
    },
    "network": {
        "aws": "Data transfer out and NAT processing are billed per GB; VPC endpoints avoid NAT for AWS services.",
        "azure": "Outbound bandwidth and NAT Gateway processing are billed; Private Endpoints bill per hour and GB.",
        "gcp": "Internet and inter-region egress billed per GB; Cloud NAT billed per gateway and GB.",
    },
    "managed": {
        "aws": "Mostly usage-based (per request, per secret, per GB ingested); check the free tier for small volumes.",
        "azure": "Mostly usage-based (per operation / per GB ingested); several services have free grants.",
        "gcp": "Mostly usage-based; several services include a monthly free allowance.",
    },
}
KIND_PRICING = {
    "service": "compute",
    "worker": "compute",
    "frontend": "cdn",
    "cron": "function",
    "function": "function",
    "database": "database",
    "cache": "cache",
    "queue": "queue",
    "search": "search",
    "storage": "storage",
    "cdn": "cdn",
    "ai": "ai",
    "ingress": "network",
    "network": "network",
    "dns": "managed",
    "secrets": "managed",
    "identity": "managed",
    "config": "managed",
    "iam": "managed",
    "email": "managed",
}


def annotate_targets(targets: dict[str, Any] | None) -> None:
    """Add a ``pricing`` text (pricing model and free-tier relevance, no prices) to each target row."""
    for cloud, block in _target_clouds(targets).items():
        for row in block.get("rows") or []:
            if row.get("kind") == "external":
                continue
            key = KIND_PRICING.get(str(row.get("kind")), "compute")
            row["pricing"] = PRICING[key][cloud]


def _target_clouds(targets: object) -> dict[str, dict[str, Any]]:
    """Per-cloud blocks of target_architectures, new (``clouds``) or old (top-level keys) shape."""
    if not isinstance(targets, dict):
        return {}
    src = targets.get("clouds") if isinstance(targets.get("clouds"), dict) else targets
    return {c: src[c] for c in ("aws", "azure", "gcp") if isinstance(src.get(c), dict)}


# --- relative cost level per cloud --------------------------------------------------------------
# Each driver moves one or more clouds lower or higher than the others for THIS workload. Drivers come
# from pricing models of the mapped services and the workload shape; no prices or percentages.
BURSTY = re.compile(
    r"burst|spik|seasonal|peak|occasional|low traffic|intermittent|unpredictable|scale to zero|event[- ]driven", re.I
)
STEADY = re.compile(r"24/7|always[- ]on|steady|constant load|high throughput|continuous", re.I)
_CLOUDS = ("aws", "azure", "gcp")
_LABEL = {"aws": "AWS", "azure": "Azure", "gcp": "Google Cloud"}


LEVEL_ORDER = ("lower", "similar", "higher")
_STEP = {"lower": -1, "similar": 0, "higher": 1}


def _driver(name: str, per_cloud: dict[str, tuple[str, str]]) -> dict[str, Any]:
    """A cost driver from the shared table: {cloud: (direction, cloud-specific detail)}. Clouds left out are
    not affected by the driver and do not cite it."""
    return {"driver": name, "clouds": per_cloud}


def cost_drivers(
    targets: dict[str, Any] | None,
    invested: list[str] | None = None,
    requirements_text: str = "",
    stage: str | None = None,
) -> list[dict[str, Any]]:
    """The shared driver table for THIS workload: every driver states its direction per cloud."""
    clouds = _target_clouds(targets)
    rows = [r for b in clouds.values() for r in b.get("rows") or []]
    plat = (targets or {}).get("platform") if isinstance(targets, dict) else None
    plat_key = plat.get("key") if isinstance(plat, dict) else None
    kinds = {str(r.get("kind")) for r in rows}
    out: list[dict[str, Any]] = []
    if any("SQL Server" in str(r.get("service")) or str(r.get("current")) == "SQL Server" for r in rows):
        out.append(
            _driver(
                "SQL Server licensing",
                {
                    "azure": ("lower", "Azure Hybrid Benefit lets existing SQL Server licences with Software "
                              "Assurance cover Azure SQL."),
                    "aws": ("higher", "Amazon RDS for SQL Server includes the licence in the instance rate "
                            "(or needs licence mobility)."),
                    "gcp": ("higher", "Cloud SQL for SQL Server includes the licence in the instance rate."),
                },
            )
        )  # fmt: skip
    shape_bursty = bool(BURSTY.search(requirements_text)) or (stage in ("idea", "early"))
    shape_steady = bool(STEADY.search(requirements_text)) or (bool(kinds & {"worker", "queue"}) and not shape_bursty)
    if plat_key == "kubernetes":
        out.append(
            _driver(
                "Kubernetes control plane",
                {
                    "aws": ("higher", "Amazon EKS bills a control-plane fee for every cluster, every hour."),
                    "azure": ("lower", "AKS Free tier has no control-plane fee (the Standard tier with an uptime "
                              "SLA is billed)."),
                    "gcp": ("similar", "GKE bills a per-cluster management fee, but the monthly free-tier credit "
                            "covers one zonal or Autopilot cluster; Autopilot bills per pod request."),
                },
            )
        )  # fmt: skip
    elif plat_key in ("containers", None) and kinds & {"service", "frontend"} and shape_bursty and not shape_steady:
        out.append(
            _driver(
                "Bursty / low-traffic containers",
                {
                    "aws": ("higher", "ECS on Fargate tasks bill while running and do not scale to zero; App "
                            "Runner can pause provisioned instances but keeps a memory charge."),
                    "azure": ("lower", "Azure Container Apps scales to zero and includes a monthly free grant."),
                    "gcp": ("lower", "Cloud Run scales to zero and includes a monthly free grant."),
                },
            )
        )  # fmt: skip
    elif plat_key == "serverless":
        same = "Functions bill per request and duration with a monthly free allowance."
        out.append(_driver("Serverless functions", {c: ("similar", same) for c in _CLOUDS}))
    if shape_steady:
        out.append(
            _driver(
                "Steady always-on load",
                {
                    "aws": ("similar", "Savings Plans / Reserved Instances apply to always-on capacity."),
                    "azure": ("similar", "Reservations and savings plans apply to always-on capacity."),
                    "gcp": ("similar", "Committed use discounts apply to always-on capacity."),
                },
            )
        )
    if any(
        str(r.get("kind")) == "database" and "Cosmos" in str(r.get("service"))
        for r in clouds.get("azure", {}).get("rows") or []
    ):
        out.append(
            _driver(
                "Key-value / document database",
                {
                    "azure": ("higher", "Azure Cosmos DB provisioned throughput bills a minimum RU/s even when idle "
                              "(serverless mode avoids it for small workloads)."),
                    "aws": ("similar", "DynamoDB on-demand bills per request."),
                    "gcp": ("similar", "Firestore bills per operation with a daily free quota."),
                },
            )
        )  # fmt: skip
    if "ai" in kinds:
        same = "Model APIs bill per token; model choice drives cost more than the cloud."
        out.append(_driver("AI model usage", {c: ("similar", same) for c in _CLOUDS}))
    current = [c for c in invested or [] if c in _CLOUDS]
    if current:
        names = " and ".join(_LABEL[c] for c in current)
        per: dict[str, tuple[str, str]] = {}
        for c in _CLOUDS:
            if c in current and len(current) == 1:
                per[c] = ("lower", f"Already on {_LABEL[c]}: staying avoids one-off cross-cloud migration cost.")
            elif c in current:
                others = " and ".join(_LABEL[o] for o in current if o != c)
                per[c] = (
                    "similar",
                    f"Partly on {_LABEL[c]}: consolidating here still moves the {others} parts across clouds.",
                )
            else:
                per[c] = (
                    "higher",
                    f"Moving away from {names} adds one-off migration cost: data transfer out (egress), a period "
                    "of dual running and re-implementing infrastructure as code.",
                )
        out.append(_driver(f"Migration from existing {names} investment", per))
    return out


def relative_costs(
    targets: dict[str, Any] | None,
    profile: dict[str, Any] | None,
    invested: list[str] | None = None,
    requirements_text: str = "",
    stage: str | None = None,
) -> dict[str, dict[str, Any]]:
    """{cloud: {"level": lower|similar|higher, "score", "reasoning", "drivers": [...]}} from rules only.

    One consistent comparison: each cloud's score is the sum of its driver directions (lower -1, similar 0,
    higher +1) from the shared driver table. Levels rank the scores: the unique cheapest cloud is "lower" and
    the unique most expensive "higher"; clouds tied at the bottom (top) are "lower" ("higher") only when one of
    their own drivers says so, otherwise "similar"; all equal is "similar" everywhere. The reasoning of a cloud
    cites only drivers that apply to it, with that cloud's direction."""
    drivers = cost_drivers(targets, invested, requirements_text, stage)
    score = {c: sum(_STEP[d["clouds"][c][0]] for d in drivers if c in d["clouds"]) for c in _CLOUDS}
    lo, hi = min(score.values()), max(score.values())
    out: dict[str, dict[str, Any]] = {}
    for c in _CLOUDS:
        mine = [(d["driver"], *d["clouds"][c]) for d in drivers if c in d["clouds"]]
        own = {direction for _, direction, _ in mine}
        level = "similar"
        if lo < hi and score[c] == lo and (list(score.values()).count(lo) == 1 or "lower" in own):
            level = "lower"
        elif lo < hi and score[c] == hi and (list(score.values()).count(hi) == 1 or "higher" in own):
            level = "higher"
        if mine:
            reasoning = " ".join(f"{name} ({direction}): {detail}" for name, direction, detail in mine)
        else:
            reasoning = NO_DRIVER
        out[c] = {
            "level": level,
            "score": score[c],
            "reasoning": reasoning,
            "drivers": [{"driver": n, "effect": dr, "detail": dt} for n, dr, dt in mine],
        }
    return out


NO_DRIVER = (
    "No pricing-model difference between the clouds for the mapped services; cost depends on usage, sizing and "
    "commitments."
)


USAGE_KINDS = {
    "function": "Serverless functions (billed per request and duration)",
    "ai": "AI model APIs (billed per token / request)",
    "storage": "Object storage (billed per GB stored and requests)",
    "email": "Email delivery (billed per message)",
    "cdn": "CDN / static hosting (billed per GB and request)",
    "frontend": "Static frontend hosting / CDN (billed per GB and request)",
}


def requirements_cost(targets: dict[str, Any] | None, relative: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """``profile.cost`` for a requirements-only review: drivers from the proposed architecture's components
    (always-on vs usage-billed) and, per cloud, the relative level and drivers of the shared driver table
    (the same ``relative_costs`` the cloud options use, so levels agree). No prices."""
    clouds = _target_clouds(targets)
    rows = next((b.get("rows") or [] for b in clouds.values() if b.get("rows")), [])
    by_kind: dict[str, int] = {}
    for r in rows:
        if isinstance(r, dict):
            k = str(r.get("kind"))
            by_kind[k] = by_kind.get(k, 0) + 1
    drivers: list[dict[str, object]] = []
    always_on = sum(by_kind.get(k, 0) for k in ("service", "worker", "database", "cache", "queue", "search"))
    if always_on:
        drivers.append(
            {
                "driver": "Always-on components (services, workers, data stores)",
                "count": always_on,
                "source": "proposed architecture",
                "level": "fixed",
            }
        )
    for kind, label in USAGE_KINDS.items():
        if by_kind.get(kind):
            drivers.append(
                {"driver": label, "count": by_kind[kind], "source": "proposed architecture", "level": "usage"}
            )
    by_cloud = {
        c: {"level": v.get("level"), "drivers": list(v.get("drivers") or []), "reasoning": v.get("reasoning")}
        for c, v in (relative or {}).items()
        if c in _CLOUDS and isinstance(v, dict)
    }
    return {
        "source": "requirements",
        "note": "Relative cost levels and drivers of the proposed architecture only; no prices are estimated.",
        "drivers": drivers,
        "opportunities": [],
        "by_cloud": by_cloud,
    }
