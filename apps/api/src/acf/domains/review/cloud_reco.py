"""Deterministic cloud recommendation: ranks AWS, Azure and Google Cloud from evidence before any AI.

Signals: existing cloud investment (IaC resources, cloud SDKs, cloud config files, CI deploy targets),
stack affinity (.NET / SQL Server / Active Directory, BigQuery / Firebase, DynamoDB / Lambda, ...),
the customer's preference, requirement constraints (regions, compliance, budget, ecosystem) and team
skill hints. Each signal has an id, a cloud, a weight and a human-readable detail; the AI may only
change the pick by citing signal ids. Rules only: no prices, no network, no code execution.
"""

from __future__ import annotations

import re
from typing import Any

from acf.domains.review.analyzers.base import Snapshot
from acf.domains.review.cloud_map import CLOUD_LABEL, CLOUDS, sqlserver_evidence

# A cloud with at least this much investment weight counts as "already invested in".
INVESTED = 4
# Another cloud must beat an invested cloud by this much before it is recommended instead.
STRONG_MARGIN = 6

MANIFESTS = (
    "package.json",
    "requirements.txt",
    "pyproject.toml",
    "pipfile",
    "go.mod",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "gemfile",
    "composer.json",
    "cargo.toml",
)
SDK = {
    "aws": re.compile(
        r"@aws-sdk/[\w-]+|\baws-sdk\b|\bboto3\b|\bbotocore\b|github\.com/aws/aws-sdk-go[\w/-]*|software\.amazon\.awssdk"
        r"|com\.amazonaws|\bAWSSDK\.\w+|\baws-cdk-lib\b|\baws-amplify\b"
    ),
    "azure": re.compile(
        r"@azure/[\w-]+|\bazure-(?:storage|identity|keyvault|servicebus|cosmos|functions|monitor|mgmt)[\w-]*"
        r"|\bAzure\.[A-Z]\w+(?:\.\w+)*|com\.azure|github\.com/Azure/azure-sdk-for-go|Microsoft\.Azure\.\w+"
    ),
    "gcp": re.compile(
        r"@google-cloud/[\w-]+|\bgoogle-cloud-[\w-]+|\bfirebase(?:-admin)?\b|cloud\.google\.com/go[\w/-]*"
        r"|com\.google\.cloud|\bGoogle\.Cloud\.\w+"
    ),
}
CLOUD_FILES = {
    "aws": re.compile(
        r"(^|/)(serverless\.ya?ml|samconfig\.toml|template\.ya?ml|cdk\.json|buildspec\.ya?ml|amplify\.yml)$"
    ),
    "azure": re.compile(r"(^|/)(azure\.yaml|host\.json|azure-pipelines\.ya?ml|staticwebapp\.config\.json)$"),
    "gcp": re.compile(r"(^|/)(app\.yaml|cloudbuild\.ya?ml|firebase\.json|\.firebaserc)$"),
}
CI_FILE = re.compile(
    r"(^|/)(\.github/workflows/[^/]+\.ya?ml|\.gitlab-ci\.yml|azure-pipelines\.ya?ml|cloudbuild\.ya?ml|bitbucket-pipelines\.yml|buildspec\.ya?ml)$"
)
CI_DEPLOY = {
    "aws": re.compile(
        r"aws-actions/[\w-]+|\baws (?:ecs|s3|lambda|cloudformation|deploy)\b|\bsam deploy\b|\bcdk deploy\b"
        r"|\bserverless deploy\b|\bcopilot deploy\b"
    ),
    "azure": re.compile(
        r"azure/(?:login|webapps-deploy|functions-action|container-apps-deploy-action|static-web-apps-deploy)"
        r"|\baz (?:webapp|containerapp|functionapp|acr|deployment)\b|AzureWebApp@|AzureRmWebAppDeployment@|AzureCLI@"
    ),
    "gcp": re.compile(
        r"google-github-actions/[\w-]+|\bgcloud (?:run|app|functions|builds|container|deploy)\b|\bfirebase deploy\b"
    ),
}
STACK_CODE = (
    # (id, cloud, weight, regex over manifests/config/code, detail)
    (
        "stack.active_directory",
        "azure",
        2,
        re.compile(
            r"Microsoft\.Identity\.Web|\"AzureAd\"|\bmsal[\w-]*|ActiveDirectory|\bEntra\b|System\.DirectoryServices"
        ),
        "Microsoft identity (Active Directory / Entra ID / MSAL) is used; Entra ID is native on Azure",
    ),
    (
        "stack.gcp_data",
        "gcp",
        3,
        re.compile(r"bigquery|firestore|firebase|@google-cloud/spanner|google-cloud-spanner|vertexai|vertex_ai", re.I),
        "BigQuery / Firebase / Firestore / Vertex AI usage; these are Google Cloud services",
    ),
    (
        "stack.aws_native",
        "aws",
        3,
        re.compile(r"dynamodb|aws-lambda|@aws-sdk/client-(?:sqs|sns|kinesis|cognito)|amazon-cognito|aws_lambda", re.I),
        "DynamoDB / Lambda / Cognito / SQS usage; these are AWS services",
    ),
    (
        "stack.azure_native",
        "azure",
        3,
        re.compile(
            r"cosmosdb|@azure/cosmos|Microsoft\.Azure\.Cosmos|servicebus|azure-functions|Microsoft\.Azure\.Functions",
            re.I,
        ),
        "Cosmos DB / Service Bus / Azure Functions usage; these are Azure services",
    ),
    (
        "stack.data_ml",
        "gcp",
        1,
        re.compile(r"\b(pandas|numpy|scikit-learn|tensorflow|torch|pyspark|apache-beam)\b"),
        "Data / ML libraries (pandas, TensorFlow, PyTorch, Beam); BigQuery and Vertex AI fit analytics workloads",
    ),
)
REGIONS = re.compile(
    r"\b(australia|new zealand|united kingdom|\buk\b|\beu\b|europe|germany|france|india|japan|singapore|brazil|"
    r"canada|south africa|middle east|uae|china|us gov|govcloud|united states|\busa?\b)\b",
    re.I,
)
COMPLIANCE = re.compile(r"\b(hipaa|pci(?:[- ]dss)?|soc ?2|iso ?27001|gdpr|fedramp|irap|hitrust|data residency)\b", re.I)
BUDGET = re.compile(
    r"low budget|tight budget|limited budget|cost[- ]sensitive|minimi[sz]e (?:cost|spend)|keep costs? low|"
    r"bootstrap|free tier|scale to zero|pay[- ]per[- ]use|low traffic|occasional",
    re.I,
)
ECOSYSTEM = (
    (
        "req.microsoft365",
        "azure",
        2,
        re.compile(r"microsoft 365|office 365|\bteams\b|sharepoint|power bi|dynamics 365|outlook", re.I),
        "Requirements reference Microsoft 365 / Teams / Power BI / Dynamics; integration is native on Azure",
    ),
    (
        "req.google_workspace",
        "gcp",
        2,
        re.compile(r"google workspace|gmail|google sheets|looker|bigquery|android|firebase", re.I),
        "Requirements reference Google Workspace / BigQuery / Looker / Firebase; integration is native on Google Cloud",
    ),
    (
        "req.aws_ecosystem",
        "aws",
        2,
        re.compile(r"aws marketplace|amazon connect|alexa|amazon seller|amazon pay", re.I),
        "Requirements reference AWS Marketplace / Amazon Connect / Alexa; integration is native on AWS",
    ),
)
CLOUD_WORD = {
    "aws": r"aws|amazon web services",
    "azure": r"azure|microsoft cloud",
    "gcp": r"gcp|google cloud(?: platform)?",
}
SKILL_AFTER = r"[^.\n]{0,40}\b(experience|experienced|skills?|expertise|certified|certifications?|familiar|knowledge)\b"
SKILL_BEFORE = r"\b(experience|experienced|skills?|expertise|certified|familiar|knowledge|know|knows)\b[^.\n]{0,40}"
NEGATION = re.compile(r"\b(no|not|without|lack|lacks|never|little)\b[^.\n]{0,25}$", re.I)
COMMITTED = (
    r"\b(already (?:on|use|using|run|running|in)|currently (?:on|use|using|run|running|hosted)|existing"
    r"|must (?:use|run on|be on|stay on)|standardi[sz]ed on|enterprise agreement|committed spend)\b[^.\n]{0,30}"
)


def _sig(sid: str, cloud: str, category: str, weight: int, detail: str) -> dict[str, Any]:
    return {"id": sid, "cloud": cloud, "category": category, "weight": weight, "detail": detail}


def _manifest_text(snap: Snapshot | None) -> list[tuple[str, str]]:
    if snap is None:
        return []
    out = []
    for f in snap.text_files():
        low = f.path.lower()
        name = low.rsplit("/", 1)[-1]
        if name in MANIFESTS or low.endswith((".csproj", ".fsproj", ".vbproj", "packages.config")):
            out.append((f.path, (f.text or "")[:200_000]))
    return out


def _investment(profile: dict, graph: dict, snap: Snapshot | None) -> list[dict[str, Any]]:
    sigs: list[dict[str, Any]] = []
    iac: dict[str, list[dict]] = {c: [] for c in CLOUDS}
    for n in graph.get("nodes") or []:
        if n.get("provider") in CLOUDS and n.get("iac"):
            iac[str(n["provider"])].append(n)
    for c, nodes in iac.items():
        if nodes:
            count = sum(int(n.get("resource_count") or 1) for n in nodes)
            names = ", ".join(sorted({str(n.get("tech") or n.get("name")) for n in nodes})[:4])
            sigs.append(
                _sig(
                    f"invest.iac_{c}",
                    c,
                    "investment",
                    4 + min(count, 6),
                    f"{count} {CLOUD_LABEL[c]} resource(s) declared in infrastructure as code ({names})",
                )
            )
    detected = profile.get("clouds_detected") if isinstance(profile.get("clouds_detected"), list) else []
    for c in detected:
        if c in CLOUDS and not iac.get(c):
            sigs.append(
                _sig(f"invest.detected_{c}", c, "investment", 4, f"{CLOUD_LABEL[c]} usage detected in the sources")
            )
    manifests = _manifest_text(snap)
    for c, rx in SDK.items():
        pkgs: list[str] = []
        for _, text in manifests:
            for m in rx.finditer(text):
                if m.group(0) not in pkgs:
                    pkgs.append(m.group(0))
        if pkgs:
            sigs.append(
                _sig(
                    f"invest.sdk_{c}",
                    c,
                    "investment",
                    3,
                    f"{CLOUD_LABEL[c]} SDKs in dependency manifests: {', '.join(pkgs[:4])}",
                )
            )
    if snap is not None:
        for c, rx in CLOUD_FILES.items():
            files = [p for p in snap.files if rx.search(p.lower())]
            if c == "aws":  # template.yaml is only AWS SAM when it says so
                files = [
                    p
                    for p in files
                    if not p.lower().endswith(("template.yaml", "template.yml"))
                    or "AWS::" in (snap.files[p].text or "")
                ]
            if c == "gcp":  # app.yaml is App Engine only with a runtime key
                files = [
                    p for p in files if not p.lower().endswith("app.yaml") or "runtime:" in (snap.files[p].text or "")
                ]
            if files:
                sigs.append(
                    _sig(
                        f"invest.config_{c}",
                        c,
                        "investment",
                        3,
                        f"{CLOUD_LABEL[c]} deployment configuration: {', '.join(sorted(files)[:3])}",
                    )
                )
        ci_files = [f for f in snap.text_files() if CI_FILE.search(f.path)]
        for c, rx in CI_DEPLOY.items():
            hits = [f.path for f in ci_files if rx.search(f.text or "")]
            if hits:
                sigs.append(
                    _sig(
                        f"invest.ci_{c}",
                        c,
                        "investment",
                        4,
                        f"CI deploys to {CLOUD_LABEL[c]}: {', '.join(sorted(hits)[:3])}",
                    )
                )
    return sigs


def _stack(profile: dict, graph: dict, snap: Snapshot | None) -> list[dict[str, Any]]:
    sigs: list[dict[str, Any]] = []
    langs = profile.get("languages") if isinstance(profile.get("languages"), dict) else {}
    frameworks = set(profile.get("frameworks") or [])
    nodes = graph.get("nodes") or []
    dotnet = (
        any(k in langs for k in ("C#", "F#", "VB.NET"))
        or any("ASP.NET" in str(n.get("tech")) or ".NET" in str(n.get("language")) for n in nodes)
        or any("ASP.NET" in f for f in frameworks)
    )
    if dotnet:
        sigs.append(
            _sig(
                "stack.dotnet",
                "azure",
                "stack",
                3,
                ".NET / ASP.NET Core stack; Azure has first-party .NET tooling, App Service and Entra ID integration",
            )
        )
    sql = sqlserver_evidence(snap, graph)
    if sql:
        sigs.append(
            _sig(
                "stack.sqlserver",
                "azure",
                "stack",
                3,
                f"SQL Server ({', '.join(sql[:2])}); Azure SQL Managed Instance compatibility and Azure Hybrid Benefit "
                "for existing licences",
            )
        )
    texts = _manifest_text(snap)
    if snap is not None:
        texts += [
            (f.path, (f.text or "")[:50_000])
            for f in snap.text_files()
            if f.path.lower().endswith(("appsettings.json", ".cs", "settings.py", ".env.example", "application.yml"))
        ][:400]
    for sid, cloud, weight, rx, detail in STACK_CODE:
        where = next((p for p, t in texts if rx.search(t)), None)
        if where:
            sigs.append(_sig(sid, cloud, "stack", weight, f"{detail} ({where})"))
    datastores = set(profile.get("datastores") or [])
    if "DynamoDB" in datastores and not any(s["id"] == "stack.aws_native" for s in sigs):
        sigs.append(_sig("stack.aws_native", "aws", "stack", 3, "DynamoDB client detected; DynamoDB is an AWS service"))
    kinds = {str(n.get("kind")) for n in nodes}
    origins = {str(n.get("origin")) for n in nodes}
    if profile.get("has_kubernetes") or origins & {"kubernetes", "helm"}:
        sigs.append(
            _sig(
                "workload.kubernetes",
                "gcp",
                "workload",
                1,
                "Kubernetes workloads; GKE Autopilot bills per pod and tracks upstream Kubernetes closely",
            )
        )
    elif "function" in kinds and not kinds & {"service", "worker"}:
        sigs.append(
            _sig(
                "workload.functions",
                "aws",
                "workload",
                1,
                "Function-based workload; AWS Lambda has the widest event-source integrations",
            )
        )
    elif kinds & {"service", "frontend"} or profile.get("has_docker"):
        sigs.append(
            _sig(
                "workload.scale_to_zero",
                "gcp",
                "workload",
                1,
                "Stateless HTTP containers; Cloud Run scales to zero and bills per request",
            )
        )
    return sigs


def _requirements(requirements: list[tuple[str, str]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(scored signals, neutral notes) from requirement documents."""
    sigs: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    text = "\n".join(t for _, t in requirements)[:100_000]
    if not text.strip():
        return sigs, notes
    regions = sorted({m.group(1).lower() for m in REGIONS.finditer(text)})
    if regions:
        notes.append(
            {
                "id": "req.regions",
                "detail": f"Regions mentioned: {', '.join(regions[:8])}"
                + (
                    "; AWS and Azure operate in China through local partners, Google Cloud has no China region"
                    if "china" in regions
                    else "; all three clouds have regions there"
                ),
            }
        )
        if "china" in regions:
            for c in ("aws", "azure"):
                sigs.append(_sig(f"req.china_{c}", c, "requirements", 2, "China region required by the requirements"))
        if {"us gov", "govcloud"} & set(regions):
            for c in ("aws", "azure"):
                sigs.append(_sig(f"req.usgov_{c}", c, "requirements", 1, "US government cloud regions required"))
    comp = sorted({m.group(1).upper() for m in COMPLIANCE.finditer(text)})
    if comp:
        notes.append(
            {
                "id": "req.compliance",
                "detail": f"Compliance named: {', '.join(comp[:6])}; all three clouds publish "
                "attestations and shared-responsibility guidance, so it does not decide the cloud",
            }
        )
    if BUDGET.search(text):
        for c in ("gcp", "azure"):
            sigs.append(
                _sig(
                    f"req.budget_{c}",
                    c,
                    "requirements",
                    1,
                    "Cost-sensitive / low or bursty traffic in the requirements; "
                    f"{'Cloud Run' if c == 'gcp' else 'Container Apps'} scales to zero between requests",
                )
            )
    for sid, cloud, weight, rx, detail in ECOSYSTEM:
        if rx.search(text):
            sigs.append(_sig(sid, cloud, "requirements", weight, detail))
    for c, word in CLOUD_WORD.items():
        skilled = False
        for rx in (
            re.compile(rf"\b(?:{word})\b{SKILL_AFTER}", re.I),
            re.compile(rf"{SKILL_BEFORE}\b(?:{word})\b", re.I),
        ):
            for m in rx.finditer(text):
                if not NEGATION.search(text[max(0, m.start() - 30) : m.start()] + m.group(0)[:20]):
                    skilled = True
        if skilled:
            sigs.append(_sig(f"skills.{c}", c, "skills", 3, f"Team has {CLOUD_LABEL[c]} skills or experience"))
        if re.search(rf"{COMMITTED}\b(?:{word})\b", text, re.I):
            sigs.append(
                _sig(
                    f"invest.req_{c}",
                    c,
                    "investment",
                    4,
                    f"Requirements state an existing commitment to {CLOUD_LABEL[c]}",
                )
            )
    return sigs, notes


def recommend(
    profile: dict,
    graph: dict | None,
    snap: Snapshot | None,
    requirements: list[tuple[str, str]],
    preferred: str | None,
) -> dict[str, Any]:
    """Ranked clouds with the signals behind each, the recommended cloud and why."""
    graph = graph or {}
    signals = _investment(profile, graph, snap) + _stack(profile, graph, snap)
    req_sigs, notes = _requirements(requirements)
    signals += req_sigs
    if preferred in CLOUDS:
        signals.append(
            _sig(
                f"pref.{preferred}", str(preferred), "preference", 4, f"Customer prefers {CLOUD_LABEL[str(preferred)]}"
            )
        )
    score = {c: sum(s["weight"] for s in signals if s["cloud"] == c) for c in CLOUDS}
    invest = {c: sum(s["weight"] for s in signals if s["cloud"] == c and s["category"] == "investment") for c in CLOUDS}
    invested = sorted((c for c in CLOUDS if invest[c] >= INVESTED), key=lambda c: -invest[c])
    order = sorted(CLOUDS, key=lambda c: (-score[c], -invest[c], c != preferred, CLOUDS.index(c)))
    top = order[0]
    overridden_investment = False
    if invested and top not in invested:
        home = max(invested, key=lambda c: (score[c], invest[c]))
        if score[top] - score[home] < STRONG_MARGIN:
            top = home
        else:
            overridden_investment = True
    order = [top] + [c for c in order if c != top]
    runner = order[1]
    margin = score[top] - score[runner]
    confidence = (
        "strong" if margin >= 4 or (top in invested and invest[top] >= 6) else "moderate" if margin >= 2 else "weak"
    )
    ranked = [
        {
            "cloud": c,
            "label": CLOUD_LABEL[c],
            "score": score[c],
            "signals": sorted((s for s in signals if s["cloud"] == c), key=lambda s: -s["weight"]),
        }
        for c in order
    ]
    top_sigs = ranked[0]["signals"][:3]
    if top_sigs:
        reason = f"{CLOUD_LABEL[top]} ranks first on the evidence: " + "; ".join(s["detail"] for s in top_sigs) + "."
    else:
        reason = (
            "No cloud-specific signal in the sources or requirements; the three clouds fit equally and the order "
            "is a tie-break. Choose on team skills and existing commercial agreements."
        )
    if top in invested:
        reason += f" The product already invests in {CLOUD_LABEL[top]}, so staying avoids a cross-cloud migration."
    if overridden_investment:
        reason += (
            f" Existing investment in {', '.join(CLOUD_LABEL[c] for c in invested)} is outweighed by stronger signals "
            f"for {CLOUD_LABEL[top]}."
        )
    return {
        "source": "deterministic",
        "recommended": top,
        "confidence": confidence,
        "invested": invested,
        "ranked": ranked,
        "notes": notes,
        "reason": reason,
    }


def digest(reco: dict) -> str:
    """Compact text of the ranking for the AI prompt: signal ids the model must cite to change the pick."""
    lines = [
        f"Deterministic recommendation: {reco.get('recommended')} (confidence {reco.get('confidence')}; "
        f"already invested: {', '.join(reco.get('invested') or []) or 'none'})"
    ]
    for r in reco.get("ranked") or []:
        sigs = "; ".join(f"[{s['id']}] {s['detail'][:140]} (+{s['weight']})" for s in r.get("signals") or [])
        lines.append(f"- {r['cloud']} score {r['score']}: {sigs or 'no signals'}")
    for n in reco.get("notes") or []:
        lines.append(f"- note [{n['id']}]: {n['detail'][:200]}")
    return "\n".join(lines)
