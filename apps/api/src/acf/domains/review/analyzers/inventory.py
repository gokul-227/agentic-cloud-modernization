"""Technology inventory: languages, frameworks, cloud usage, delivery and operations signals."""

from __future__ import annotations

import posixpath
import re
from collections import Counter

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
FRAMEWORK_MARKERS = {
    "django": "Django",
    "flask": "Flask",
    "fastapi": "FastAPI",
    "express": "Express",
    "next": "Next.js",
    "react": "React",
    "vue": "Vue",
    "@angular/core": "Angular",
    "nestjs": "NestJS",
    "@nestjs/core": "NestJS",
    "spring-boot": "Spring Boot",
    "rails": "Rails",
    "laravel/framework": "Laravel",
    "gin-gonic/gin": "Gin",
    "svelte": "Svelte",
    "nuxt": "Nuxt",
}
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
    ],
    "gcp": [r"google-cloud-", r"@google-cloud/", r"provider\s+\"google\"", r"resource\s+\"google_", r"firebase"],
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
    return "\n".join((f.text or "") for f in snap.by_name(*names)).lower()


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
        if f.path.endswith((".tf", ".yml", ".yaml", ".json", ".bicep")) and "/.github/" not in f"/{f.path}"
    )
    frameworks = sorted(
        {
            v
            for k, v in FRAMEWORK_MARKERS.items()
            if re.search(rf'(?:^|["\s/=]){re.escape(k)}["\s=<>~^@,]', manifests, re.M)
        }
    )
    clouds = sorted(c for c, pats in CLOUD_MARKERS.items() if any(re.search(p, cloud_text) for p in pats))
    paths = list(snap.files)
    iac_only = bool(langs) and set(langs) <= IAC_LANGS
    return {
        "iac_only": iac_only,
        "files": len(snap.files),
        "lines_of_code": loc,
        "languages": dict(langs.most_common(8)),
        "frameworks": frameworks,
        "clouds_detected": clouds,
        "datastores": sorted(k for k, p in DATASTORES.items() if re.search(p, manifests)),
        "has_tests": any(TEST_PATH.search(p) for p in paths)
        or (iac_only and any(IAC_EXAMPLE.search(p) for p in paths)),
        "test_files": sum(1 for p in paths if TEST_PATH.search(p)),
        "has_ci": has_ci(paths),
        "has_docker": any(posixpath.basename(p).lower().startswith("dockerfile") for p in paths),
        "has_iac": any(
            p.endswith((".tf", ".bicep"))
            or "cdk.json" in p
            or "cloudformation" in p.lower()
            or p.endswith(("template.yaml", "serverless.yml"))
            for p in paths
        ),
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
    if loc > 500 and not prof["has_iac"]:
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
