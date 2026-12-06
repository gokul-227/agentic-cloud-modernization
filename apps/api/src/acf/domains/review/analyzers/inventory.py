"""Technology inventory: languages, frameworks, cloud usage, delivery and operations signals."""

from __future__ import annotations

import posixpath
import re
from collections import Counter

from acf.domains.review.analyzers import dependencies
from acf.domains.review.analyzers.base import LOCKFILES, RawFinding, Snapshot

LANGS = {
    ".py": "Python",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".java": "Java",
    ".kt": "Kotlin",
    ".go": "Go",
    ".rb": "Ruby",
    ".php": "PHP",
    ".cs": "C#",
    ".rs": "Rust",
    ".swift": "Swift",
    ".scala": "Scala",
    ".c": "C",
    ".cpp": "C++",
    ".h": "C/C++",
    ".dart": "Dart",
    ".sql": "SQL",
    ".tf": "Terraform",
    ".bicep": "Bicep",
    ".vue": "Vue",
    ".svelte": "Svelte",
    ".cob": "COBOL",
    ".cbl": "COBOL",
}
# (framework label, ecosystem, regex over a declared package name (lower case)). Ecosystems: pypi, npm,
# maven, nuget, go, gem, composer. The version comes from the lock file when present, else the manifest spec.
FRAMEWORK_PACKAGES: list[tuple[str, str, str]] = [
    ("Django", "pypi", r"^django$"),
    ("Wagtail", "pypi", r"^wagtail$"),
    ("Flask", "pypi", r"^flask$"),
    ("FastAPI", "pypi", r"^fastapi$"),
    ("Starlette", "pypi", r"^starlette$"),
    ("SQLAlchemy", "pypi", r"^sqlalchemy$"),
    ("Celery", "pypi", r"^celery$"),
    ("Next.js", "npm", r"^next$"),
    ("React", "npm", r"^react$"),
    ("Vue", "npm", r"^vue$"),
    ("Angular", "npm", r"^@angular/core$"),
    ("Svelte", "npm", r"^svelte$"),
    ("Nuxt", "npm", r"^nuxt$"),
    ("Express", "npm", r"^express$"),
    ("Fastify", "npm", r"^fastify$"),
    ("NestJS", "npm", r"^@nestjs/core$"),
    ("Koa", "npm", r"^koa$"),
    ("Prisma", "npm", r"^(@prisma/client|prisma)$"),
    ("TypeORM", "npm", r"^typeorm$"),
    ("Sequelize", "npm", r"^sequelize$"),
    ("Drizzle ORM", "npm", r"^drizzle-orm$"),
    ("Mongoose", "npm", r"^mongoose$"),
    ("Spring Boot", "maven", r"^org\.springframework\.boot:spring-boot[\w-]*$|^org\.springframework\.boot$"),
    ("Spring Data JPA", "maven", r"^org\.springframework\.boot:spring-boot-starter-data-jpa$"),
    ("Quarkus", "maven", r"^io\.quarkus[\w.]*:"),
    ("Micronaut", "maven", r"^io\.micronaut[\w.]*:"),
    ("ASP.NET Core", "nuget", r"^microsoft\.aspnetcore\.app$|^sdk:microsoft\.net\.sdk\.web$"),
    (
        "Blazor",
        "nuget",
        r"^microsoft\.aspnetcore\.components\.webassembly$|^sdk:microsoft\.net\.sdk\.blazorwebassembly$",
    ),
    ("Entity Framework Core", "nuget", r"^microsoft\.entityframeworkcore(\.\w+)?$"),
    ("Gin", "go", r"^github\.com/gin-gonic/gin$"),
    ("chi", "go", r"^github\.com/go-chi/chi(/v\d+)?$"),
    ("Echo", "go", r"^github\.com/labstack/echo(/v\d+)?$"),
    ("Fiber", "go", r"^github\.com/gofiber/fiber(/v\d+)?$"),
    ("Gorilla mux", "go", r"^github\.com/gorilla/mux$"),
    ("gRPC", "go", r"^google\.golang\.org/grpc$"),
    ("Rails", "gem", r"^rails$"),
    ("Sinatra", "gem", r"^sinatra$"),
    ("Laravel", "composer", r"^laravel/framework$"),
    ("Symfony", "composer", r"^symfony/framework-bundle$"),
]
CLOUD_MARKERS = {
    "aws": [
        r"boto3",
        r"aws-sdk",
        r"@aws-sdk/",
        r"provider\s+\"aws\"",
        r"resource\s+\"aws_",
        r"AWS::",
        r"aws-cdk",
        r"serverless",
    ],
    # Specific SDK/provider markers only: a bare "azure-" also matched CI cleanup steps such as
    # `apt-get remove 'azure-.*'` in GitHub workflows (false positive on terraform-aws-vpc).
    "azure": [
        r"(?<![\w.-])azure-(?:identity|storage|mgmt|core|cosmos|keyvault|servicebus|eventhub|functions|"
        r"monitor|ai|search|data|appconfiguration|containerregistry)[\w-]*",
        r"@azure/",
        r"provider\s+\"azurerm\"",
        r"resource\s+\"azurerm_",
        r"\"type\"\s*:\s*\"Microsoft\.\w+/",
        # Bicep resource declarations and .NET Azure SDK packages (manifests are lower-cased).
        r"\bresource\s+\w+\s+'Microsoft\.\w+/[\w/]+@",
        r"(?<![\w-])azure\.(?:identity|storage|security|messaging|data|ai|search|monitor|extensions|core|cosmos|resourcemanager)\b",
        r"microsoft\.azure\.\w+",
    ],
    "gcp": [r"google-cloud-", r"@google-cloud/", r"provider\s+\"google\"", r"resource\s+\"google_", r"firebase"],
}
# Cloud deployment descriptors whose presence alone shows the cloud (azd, SAM/CDK, App Engine/Firebase).
CLOUD_FILES = {
    "azure": re.compile(r"(^|/)azure\.ya?ml$"),
    "aws": re.compile(r"(^|/)(samconfig\.toml|cdk\.json)$"),
    "gcp": re.compile(r"(^|/)(firebase\.json|\.firebaserc|cloudbuild\.ya?ml)$"),
}
DATASTORES = {
    "PostgreSQL": r"psycopg|asyncpg|\bpg\b|postgres",
    "MySQL": r"mysql",
    "MongoDB": r"mongo",
    "Redis": r"redis",
    "DynamoDB": r"dynamodb",
    "SQLite": r"sqlite",
    "Elasticsearch": r"elasticsearch",
}
OBSERVABILITY = re.compile(
    r"opentelemetry|@opentelemetry/|go\.opentelemetry\.io|otel[-_]?(collector|exporter|sdk)|\botlp\b"
    r"|sentry|datadog|dd-trace|ddtrace|newrelic|new_relic|@newrelic/|honeycomb|structlog|\bpino\b|winston"
    r"|prometheus|prom-client|micrometer"
    r"|aws-lambda-powertools|@aws-lambda-powertools/|aws_lambda_powertools|aws-xray-sdk|aws_xray_sdk"
    r"|tracing:\s*active|tracingconfig|amazon-cloudwatch-agent|cloudwatchagent"
    r"|cloudwatch[-_]?agent|applicationinsights|application ?insights|azure-monitor-opentelemetry"
    r"|google-cloud-logging|google-cloud-trace|@google-cloud/(logging|trace-agent|opentelemetry)"
    r"|cloud\.google\.com/go/(logging|trace)|elastic-apm|elasticapm|dynatrace|appdynamics|grafana|loki|jaeger"
    r"|zipkin|bugsnag|rollbar|honeybadger|splunk",
    re.I,
)
# CI/CD configuration: paths (prefix match) and file names anywhere in the tree.
CI_PREFIXES = (
    ".github/workflows/",
    ".gitlab-ci",
    ".circleci/",
    "azure-pipelines",
    ".azure-pipelines/",
    "jenkinsfile",
    "bitbucket-pipelines",
    ".drone.yml",
    ".drone.yaml",
    ".travis.yml",
    "amplify.yml",
    "amplify-ci/",
    "buildspec",
    "cloudbuild.",
    "skaffold.",
    ".buildkite/",
    "codemagic.yaml",
    "appveyor.yml",
    ".woodpecker",
    ".tekton/",
    "tekton/",
    "wercker.yml",
    "codefresh.yml",
    ".harness/",
    "earthfile",
)
CI_NAMES = re.compile(
    r"(^|/)(\.gitlab-ci\.ya?ml|jenkinsfile[^/]*|azure-pipelines[^/]*\.ya?ml|buildspec[^/]*\.ya?ml|cloudbuild[^/]*\.ya?ml"
    r"|amplify\.ya?ml|bitbucket-pipelines\.yml|\.drone\.ya?ml|skaffold[^/]*\.ya?ml|\.travis\.yml|appspec\.ya?ml)$"
    r"|(^|/)(\.circleci|\.github/workflows|amplify-ci|\.buildkite|\.tekton)/",
    re.I,
)


def has_ci(paths: list[str]) -> bool:
    return any(p.lower().startswith(CI_PREFIXES) or CI_NAMES.search(p) for p in paths)


def terraform_profile(snap: Snapshot) -> dict[str, object]:
    """Terraform layout signals. A reusable module (no backend, declares variables and outputs, and ships
    examples/ or configures no provider itself) has no lock file by convention and pins providers via
    required_providers, usually in versions.tf."""
    tf = [f for f in snap.text_files() if f.path.endswith(".tf")]
    if not tf:
        return {"present": False, "is_module": False, "version_constraints": False}
    text = "\n".join(f.text or "" for f in tf)
    root = [f for f in tf if "/" not in f.path]
    root_text = "\n".join(f.text or "" for f in root)
    has_backend = bool(re.search(r"(?m)^\s*backend\s+\"\w+\"|^\s*cloud\s*\{", text))
    has_vars = bool(re.search(r"(?m)^\s*variable\s+\"", root_text or text))
    has_outputs = bool(re.search(r"(?m)^\s*output\s+\"", root_text or text))
    examples = any(re.match(r"(examples?|test|tests)/", f.path) for f in tf)
    configures_provider = bool(re.search(r"(?m)^\s*provider\s+\"", root_text))
    return {
        "present": True,
        "is_module": not has_backend and has_vars and has_outputs and (examples or not configures_provider),
        "version_constraints": bool(
            re.search(r"(?m)^\s*required_version\s*=", text)
            or re.search(r"required_providers\s*\{[^}]*version\s*=", text, re.S)
        ),
        "lockfile": any(posixpath.basename(p) == ".terraform.lock.hcl" for p in snap.files),
    }


TEST_PATH = re.compile(
    r"(^|/)(tests?|__tests__|spec)/|(_test|\.test|\.spec|_spec)\.\w+$|(^|/)test_[^/]+\.py$|\.tftest\.hcl$"
)
# Infrastructure-as-code only repos: examples/ (planned/applied in CI) act as the module's tests.
IAC_LANGS = {"Terraform", "Bicep"}
IAC_EXAMPLE = re.compile(r"(^|/)examples?/.+\.(tf|bicep)$")


def _manifests(snap: Snapshot) -> str:
    names = (
        "requirements.txt",
        "pyproject.toml",
        "package.json",
        "go.mod",
        "pom.xml",
        "build.gradle",
        "Gemfile",
        "composer.json",
        "Cargo.toml",
        "pipfile",
    )
    lower = {n.lower() for n in names}
    return "\n".join(
        (f.text or "")
        for f in snap.text_files()
        if posixpath.basename(f.path).lower() in lower
        or dependencies.is_requirements(f.path)
        or f.path.lower().endswith(".csproj")
    ).lower()


GO_NET_HTTP = re.compile(r"\bhttp\.(ListenAndServe(TLS)?|Server\s*\{)")


def detect_frameworks(snap: Snapshot) -> tuple[list[str], dict[str, str]]:
    """Frameworks and ORMs from declared packages in manifests and lock files (requirements, pyproject,
    package.json, pom.xml, build.gradle, *.csproj PackageReference / Sdk, go.mod, Gemfile(.lock), composer).
    Versions prefer a lock file's exact version over the version a manifest range names."""
    decl = dependencies.declared(snap)
    eco_of = {
        dependencies.PYPI: "pypi",
        dependencies.NPM: "npm",
        dependencies.MAVEN: "maven",
        dependencies.NUGET: "nuget",
        dependencies.GO: "go",
        dependencies.GEMS: "gem",
        dependencies.PACKAGIST: "composer",
    }
    found: dict[str, tuple[bool, str]] = {}
    for d in decl:
        eco = eco_of.get(d.eco)
        name = d.name.lower()
        for label, feco, pat in FRAMEWORK_PACKAGES:
            if feco != eco or not re.search(pat, name):
                continue
            best = found.get(label)
            cand = (d.exact, d.version)
            if best is None or (cand[1] and (not best[1] or (cand[0] and not best[0]))):
                found[label] = cand
    go_files = [f for f in snap.code_files() if f.path.endswith(".go") and not f.path.endswith("_test.go")]
    if any('"net/http"' in (f.text or "") and GO_NET_HTTP.search(f.text or "") for f in go_files[:2000]):
        found.setdefault("net/http", (False, ""))
    versions = {k: v for k, (_exact, v) in found.items() if v}
    return sorted(found), dict(sorted(versions.items()))


# (tool, path pattern) for infrastructure / deployment as code.
IAC_TOOL_PATHS: list[tuple[str, re.Pattern[str]]] = [
    ("Terraform", re.compile(r"\.tf$|\.tf\.json$|(^|/)\.terraform\.lock\.hcl$")),
    ("Bicep", re.compile(r"\.bicep$")),
    ("CDK", re.compile(r"(^|/)cdk\.json$")),
    ("Pulumi", re.compile(r"(^|/)Pulumi(\.[\w-]+)?\.ya?ml$")),
    ("Serverless Framework", re.compile(r"(^|/)serverless\.ya?ml$")),
    ("SAM", re.compile(r"(^|/)(template\.ya?ml|samconfig\.toml)$")),
    ("CloudFormation", re.compile(r"cloudformation|\.cfn\.(ya?ml|json)$", re.I)),
    ("Helm", re.compile(r"(^|/)Chart\.ya?ml$")),
    ("Kustomize", re.compile(r"(^|/)kustomization\.ya?ml$")),
]


DEPLOY_ONLY_IAC = {"Helm", "Kustomize"}  # workload deployment, not cloud resources
COMPOSE_FILE = re.compile(r"(^|/)(docker-)?compose[\w.-]*\.ya?ml$")


def iac_tools(paths: list[str]) -> list[str]:
    return sorted({tool for tool, pat in IAC_TOOL_PATHS for p in paths if pat.search(p)})


def merge_graph(prof: dict[str, object], graph: dict[str, object]) -> None:
    """Fold the architecture graph's data stores (Compose / Kubernetes / IaC / code) into ``datastores``
    and the clouds of its infrastructure-as-code nodes (Terraform / Bicep / CloudFormation) into
    ``clouds_detected``."""
    nodes = graph.get("nodes") if isinstance(graph, dict) else None
    found = set(prof.get("datastores") or [])  # type: ignore[call-overload]
    clouds = set(prof.get("clouds_detected") or [])  # type: ignore[call-overload]
    for n in nodes if isinstance(nodes, list) else []:
        if isinstance(n, dict) and n.get("kind") in ("database", "cache", "search") and n.get("tech"):
            found.add(str(n["tech"]))
        if isinstance(n, dict) and n.get("iac") and n.get("provider") in CLOUD_MARKERS:
            paths = [str(e.get("path") or "") for e in n.get("evidence") or [] if isinstance(e, dict)]
            if not paths or any("/.github/" not in f"/{p}" for p in paths):
                clouds.add(str(n["provider"]))
    prof["datastores"] = sorted(found)
    prof["clouds_detected"] = sorted(clouds)


def profile(snap: Snapshot) -> dict[str, object]:
    langs: Counter[str] = Counter()
    loc = 0
    tf = terraform_profile(snap)
    for f in snap.code_files():  # vendored/generated/minified code is not the product's own LOC
        lang = LANGS.get(posixpath.splitext(f.path)[1].lower())
        if lang and f.text:
            n = f.text.count("\n") + 1
            langs[lang] += n
            loc += n
    manifests = _manifests(snap)
    # Cloud evidence excludes CI runner housekeeping (.github/): runner images mention every cloud.
    cloud_text = manifests + "\n".join(
        (f.text or "")[:20000]
        for f in snap.text_files()
        if f.path.endswith((".tf", ".yml", ".yaml", ".json", ".bicep", ".props")) and "/.github/" not in f"/{f.path}"
    )
    frameworks, versions = detect_frameworks(snap)
    clouds = {c for c, pats in CLOUD_MARKERS.items() if any(re.search(p, cloud_text) for p in pats)}
    clouds |= {
        c for c, rx in CLOUD_FILES.items() if any(rx.search(p) and "/.github/" not in f"/{p}" for p in snap.files)
    }
    clouds = sorted(clouds)
    paths = list(snap.files)
    iac = iac_tools(paths)
    iac_only = bool(langs) and set(langs) <= IAC_LANGS
    return {
        "iac_only": iac_only,
        "files": len(snap.files),
        "lines_of_code": loc,
        "languages": dict(langs.most_common(8)),
        "frameworks": frameworks,
        "framework_versions": versions,
        "clouds_detected": clouds,
        "datastores": sorted(k for k, p in DATASTORES.items() if re.search(p, manifests)),
        "has_tests": any(TEST_PATH.search(p) for p in paths)
        or (iac_only and any(IAC_EXAMPLE.search(p) for p in paths)),
        "test_files": sum(1 for p in paths if TEST_PATH.search(p)),
        "has_ci": has_ci(paths),
        "has_docker": any(posixpath.basename(p).lower().startswith("dockerfile") for p in paths),
        "has_iac": bool(iac),
        "has_compose": any(COMPOSE_FILE.search(p) for p in paths),
        "iac_tools": iac,
        "has_kubernetes": any(
            re.search(r"^\s*kind:\s*(Deployment|StatefulSet|Service)\b", f.text or "", re.M)
            for f in snap.text_files()
            if f.path.endswith((".yml", ".yaml"))
        ),
        "has_observability": has_observability(snap, manifests),
        "has_readme": any(posixpath.basename(p).lower().startswith("readme") for p in paths),
        "has_license": any(posixpath.basename(p).lower().startswith(("license", "licence")) for p in paths),
        "has_lockfile": any(posixpath.basename(p).lower() in LOCKFILES for p in paths),
        "needs_lockfile": needs_lockfile(snap, tf),
        "terraform": tf,
    }


# Manifests whose resolved versions are only reproducible with a lock file.
LOCKABLE = {
    "package.json",
    "pyproject.toml",
    "pipfile",
    "go.mod",
    "gemfile",
    "composer.json",
    "cargo.toml",
    "pubspec.yaml",
    "podfile",
}


def needs_lockfile(snap: Snapshot, tf: dict[str, object]) -> bool:
    """True when the repo declares dependencies that a lock file would pin. Fully ``==``-pinned
    requirements files are already locked; a reusable Terraform module has no lock file by convention."""
    for f in snap.code_files():
        base = posixpath.basename(f.path).lower()
        if base in LOCKABLE:
            return True
        if base.startswith("requirements") and base.endswith(".txt"):
            reqs = [
                ln.strip() for ln in (f.text or "").splitlines() if ln.strip() and not ln.strip().startswith(("#", "-"))
            ]
            if any("==" not in ln and "@" not in ln for ln in reqs):
                return True
    return bool(tf.get("present") and not tf.get("is_module"))


def has_observability(snap: Snapshot, manifests: str) -> bool:
    """Tracing/metrics/error-tracking libraries in manifests, or platform tracing/agents in IaC and code
    (X-Ray ``Tracing: Active``, Powertools, OpenTelemetry, CloudWatch agent, Application Insights, ...)."""
    if OBSERVABILITY.search(manifests):
        return True
    budget = 5_000_000
    for f in snap.code_files():
        text = (f.text or "")[:200_000]
        if OBSERVABILITY.search(text):
            return True
        budget -= len(text)
        if budget <= 0:
            break
    return False


def findings(prof: dict[str, object]) -> list[RawFinding]:
    out: list[RawFinding] = []
    loc = int(prof.get("lines_of_code", 0) or 0)

    def add(area: str, sev: str, rule: str, title: str, desc: str, rec: str, effort: str) -> None:
        out.append(RawFinding(area, sev, title, desc, rec, rule, [{"type": "profile"}], effort))

    if loc > 200 and not prof["has_tests"]:
        add(
            "bugs",
            "low" if prof.get("iac_only") else "medium",
            "inv.no-tests",
            "No automated tests found",
            "No test files or test directories were found, so regressions are only caught in production.",
            "Add unit tests for core business logic and an end-to-end smoke test; run them in CI on every pull request.",
            "M",
        )
    if loc > 200 and not prof["has_ci"]:
        add(
            "architecture",
            "medium",
            "inv.no-ci",
            "No continuous integration pipeline",
            "No CI configuration (GitHub Actions, GitLab CI, CircleCI, Azure Pipelines, Jenkins, CodeBuild, Amplify, "
            "Cloud Build, Bitbucket, Drone, ...) was found.",
            "Add a pipeline that lints, tests and builds on every pull request before merge.",
            "S",
        )
    # Kubernetes manifests, Helm, Kustomize and Compose describe the deployment as code (partial IaC): no
    # "not defined as code" finding. With Kubernetes but no cloud IaC, the cloud resources around the
    # cluster (managed database, networking) are still unprovisioned as code: one low finding.
    tools = set(prof.get("iac_tools") or [])  # type: ignore[call-overload]
    cloud_iac = bool(tools - DEPLOY_ONLY_IAC)
    k8s = bool(prof.get("has_kubernetes")) or bool(tools & {"Helm", "Kustomize"})
    compose = bool(prof.get("has_compose"))
    if loc > 500 and k8s and not cloud_iac:
        add(
            "cloud",
            "low",
            "inv.no-cloud-iac",
            "Cloud resources (DB, networking) not provisioned as code",
            "The workloads are deployed with Kubernetes manifests"
            + (" / Helm / Kustomize" if tools & {"Helm", "Kustomize"} else "")
            + ", but no Terraform, Bicep, CloudFormation, CDK or Pulumi definitions were found for the cluster "
            "itself, managed databases, networking or IAM.",
            "Provision the cluster, managed data stores and networking with Terraform (multi-cloud) or the cloud's "
            "native IaC, and keep the Kubernetes manifests for the workloads.",
            "M",
        )
    elif loc > 500 and not prof["has_iac"] and not k8s and not compose:
        add(
            "cloud",
            "medium",
            "inv.no-iac",
            "Infrastructure is not defined as code",
            "No Terraform, Bicep, CloudFormation, CDK or Serverless definitions were found. Environments are likely "
            "created by hand, which makes them hard to reproduce, review and cost-control.",
            "Describe environments with Terraform (multi-cloud) or the cloud's native IaC and deploy them from CI.",
            "L",
        )
    if loc > 500 and not prof["has_observability"]:
        add(
            "architecture",
            "medium",
            "inv.no-observability",
            "No observability tooling detected",
            "No tracing, error tracking or metrics library (OpenTelemetry, Sentry, Prometheus, Datadog, …) was found "
            "in the dependencies.",
            "Adopt OpenTelemetry for traces and metrics and an error tracker; define health checks and alerts.",
            "M",
        )
    if not prof["has_readme"]:
        add(
            "code_quality",
            "low",
            "inv.no-readme",
            "No README",
            "There is no README describing how to build, run and deploy the product.",
            "Add a README with setup, configuration, architecture overview and deployment steps.",
            "S",
        )
    if loc > 200 and not prof["has_lockfile"] and prof.get("needs_lockfile", True):
        add(
            "security",
            "medium",
            "inv.no-lockfile",
            "Dependencies are not locked",
            "No lock file was found, so builds can pull different (possibly compromised) dependency versions.",
            "Commit a lock file (package-lock.json, poetry.lock, uv.lock, go.sum) and install from it in CI.",
            "S",
        )
    return out
