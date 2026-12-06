"""Technology inventory: languages, frameworks, cloud usage, delivery and operations signals."""

from __future__ import annotations

import posixpath
import re
from collections import Counter

from acf.domains.review.analyzers.base import RawFinding, Snapshot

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
OBSERVABILITY = r"opentelemetry|sentry|datadog|prometheus|newrelic|honeycomb|structlog|pino|winston"
TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|spec)/|(_test|\.test|\.spec|_spec)\.\w+$|(^|/)test_[^/]+\.py$")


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
    for f in snap.text_files():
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
    return {
        "files": len(snap.files),
        "lines_of_code": loc,
        "languages": dict(langs.most_common(8)),
        "frameworks": frameworks,
        "clouds_detected": clouds,
        "datastores": sorted(k for k, p in DATASTORES.items() if re.search(p, manifests)),
        "has_tests": any(TEST_PATH.search(p) for p in paths),
        "test_files": sum(1 for p in paths if TEST_PATH.search(p)),
        "has_ci": any(
            p.startswith(
                (
                    ".github/workflows/",
                    ".gitlab-ci",
                    ".circleci/",
                    "azure-pipelines",
                    "Jenkinsfile",
                    "bitbucket-pipelines",
                )
            )
            for p in paths
        ),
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
        "has_observability": bool(re.search(OBSERVABILITY, manifests)),
        "has_readme": any(posixpath.basename(p).lower().startswith("readme") for p in paths),
        "has_license": any(posixpath.basename(p).lower().startswith(("license", "licence")) for p in paths),
        "has_lockfile": any(
            posixpath.basename(p)
            in ("package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "uv.lock", "Pipfile.lock", "go.sum")
            for p in paths
        ),
    }


def findings(prof: dict[str, object]) -> list[RawFinding]:
    out: list[RawFinding] = []
    loc = int(prof.get("lines_of_code", 0) or 0)

    def add(area: str, sev: str, rule: str, title: str, desc: str, rec: str, effort: str) -> None:
        out.append(RawFinding(area, sev, title, desc, rec, rule, [{"type": "profile"}], effort))

    if loc > 200 and not prof["has_tests"]:
        add(
            "bugs",
            "high",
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
            "No CI configuration (GitHub Actions, GitLab CI, CircleCI, Azure Pipelines, Jenkins) was found.",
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
    if loc > 200 and not prof["has_lockfile"]:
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
