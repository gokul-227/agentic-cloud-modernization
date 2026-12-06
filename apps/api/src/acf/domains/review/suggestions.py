"""Suggestion merge and de-duplication.

AI suggestions often restate a deterministic (requirements-derived) suggestion under a product name
("Managed Queue Service (e.g., Amazon SQS, Azure Service Bus)" vs "Queue and worker pool for bursty or
scheduled jobs"), or restate a finding ("Missing success metrics" vs finding "Missing: Success metrics").

- An AI suggestion that shares a concept (queue, PDF, email, ...) or most title tokens with a deterministic
  suggestion is folded into it: the deterministic one is kept and the AI text is added as ``ai_detail``.
- An AI suggestion equivalent to a finding is dropped (the finding already says it); one that restates a
  finding with more specific wording (CDN vs server-rendered app) is aligned with the finding's wording.
- Without a decided cloud, product names are removed from AI suggestion titles (a dangling preposition takes
  a generic category or is dropped); the body lists the equivalent services of all three providers (or the
  original examples when the concept has none). With a decided cloud only that cloud's service is named.
  Backup options follow the detected datastore (SQL Server -> Azure SQL / RDS / Cloud SQL for SQL Server).
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from acf.domains.review.analyzers.base import RawFinding
from acf.domains.review.postprocess import norm_tokens

# concept -> title/body keywords (regex, matched case-insensitively against the title)
CONCEPTS: dict[str, str] = {
    "queue": r"\bqueues?\b|\bsqs\b|pub\s*/\s*sub|service bus|\bworkers?\b|background (jobs?|workers?)|\bkafka\b"
    r"|rabbitmq|bursty|scheduled jobs?",
    "pdf": r"\bpdf\b|docraptor|pdfreactor|document render",
    "email": r"\be-?mail|sendgrid|mailgun|\bses\b|postmark|deliverab",
    "payments": r"webhook|stripe|payment",
    "audit": r"\baudit|append.only|immutable (log|history)",
    "residency": r"residen|\bregion(al)?\b|data placement",
    "backup": r"backup|disaster recovery|restore|\bpitr\b|point.in.time",
    "tenancy": r"tenan",
    "numbering": r"gapless|sequential number",
    "fx": r"\bfx\b|exchange rate|\btax\b",
    "sync": r"\bsync|integration",
    "deletion": r"export and deletion|data deletion|right to (erasure|be forgotten)|\bgdpr\b",
    "observability": r"monitoring|alerting|observability|dashboards?|metrics &|cloudwatch|azure monitor",
    "cdn": r"\bcdn\b|cloudfront|front door|edge cache",
    "iac": r"infrastructure as code|\biac\b|terraform",
    "ci": r"\bci\b|ci/cd|continuous integration|pipeline",
    "tests": r"\btests?\b|test suite",
    "secrets": r"\bsecrets?\b|key vault|secrets? manager|credentials?",
    "health": r"health.?checks?|health probes?|liveness|readiness",
}
_CONCEPT_RX = {k: re.compile(p, re.I) for k, p in CONCEPTS.items()}

# Provider-neutral options per concept (AWS / Azure / GCP).
PROVIDER_OPTIONS: dict[str, str] = {
    "queue": "AWS: Amazon SQS; Azure: Service Bus or Storage Queues; GCP: Pub/Sub or Cloud Tasks",
    "workers": "AWS: ECS on Fargate or Lambda; Azure: Container Apps jobs or Functions; GCP: Cloud Run jobs",
    "email": "AWS: Amazon SES; Azure: Communication Services Email; GCP: a marketplace provider such as SendGrid",
    "observability": "AWS: CloudWatch; Azure: Azure Monitor; GCP: Cloud Monitoring",
    "cdn": "AWS: CloudFront; Azure: Front Door; GCP: Cloud CDN",
    "secrets": "AWS: Secrets Manager; Azure: Key Vault; GCP: Secret Manager",
}
# Managed database backup service per detected datastore engine and cloud.
BACKUP_BY_ENGINE: dict[str, dict[str, str]] = {
    "sqlserver": {
        "aws": "Amazon RDS for SQL Server automated backups",
        "azure": "Azure SQL automated backups and point-in-time restore",
        "gcp": "Cloud SQL for SQL Server automated backups",
    },
    "mysql": {
        "aws": "Amazon RDS for MySQL automated backups/PITR",
        "azure": "Azure Database for MySQL PITR",
        "gcp": "Cloud SQL for MySQL PITR",
    },
    "postgres": {
        "aws": "RDS automated backups/PITR",
        "azure": "Database for PostgreSQL PITR",
        "gcp": "Cloud SQL PITR",
    },
    "mongodb": {
        "aws": "Amazon DocumentDB automated backups",
        "azure": "Azure Cosmos DB for MongoDB continuous backup",
        "gcp": "MongoDB Atlas on Google Cloud backups",
    },
    "generic": {
        "aws": "AWS Backup for the managed datastore",
        "azure": "Azure Backup for the managed datastore",
        "gcp": "Backup and DR for the managed datastore",
    },
}
CLOUD_LABEL = {"aws": "AWS", "azure": "Azure", "gcp": "GCP"}
# Generic category that replaces a stripped product name after a preposition ("via Azure Backup").
GENERIC: dict[str, str] = {
    "secrets": "a managed secrets store",
    "backup": "managed database backups",
    "queue": "a managed queue",
    "email": "a managed email service",
    "observability": "a managed monitoring service",
    "cdn": "a CDN",
    "workers": "managed background workers",
}
_EXAMPLES = re.compile(r"\s*\((?:e\.g\.|eg\.|for example|such as)[,:]?\s*([^)]*)\)", re.I)
_PRODUCT = re.compile(
    r"\b(?:Amazon|AWS|Azure|Google Cloud|GCP|Cloud Run|Fargate|Lambda|CloudWatch|CloudFront|SQS|SNS|SES"
    r"|Pub/Sub|Service Bus|Front Door|Cloud SQL|RDS|DynamoDB|Cosmos DB|Key Vault|Secrets? Manager"
    r"|Application Insights|App Insights)\b[\w /-]*",
)
_WORKERS = re.compile(r"\bworkers?\b|serverless|background", re.I)
# Words a title must not end with (a product name stripped after them leaves them dangling).
PREPOSITIONS = {"with", "via", "to", "using", "on", "in", "into", "through", "by", "from", "for", "at", "of", "onto"}
TRAILING_STOP = PREPOSITIONS | {"and", "or", "the", "a", "an", "as", "its", "their", "your", "&"}
# Finding rules whose wording should replace an AI suggestion on the same concept.
ALIGN_RULES = {"cost.cdn-missing": "cdn"}
# Operational concepts on which an AI finding and an AI suggestion say the same thing.
OPERATIONAL = {"health", "backup", "observability"}


def concepts(text: str) -> set[str]:
    return {k for k, rx in _CONCEPT_RX.items() if rx.search(text)}


def _jaccard(a: Iterable[str], b: Iterable[str]) -> float:
    sa, sb = set(a), set(b)
    return len(sa & sb) / len(sa | sb) if sa and sb else 0.0


def db_engine(datastores: Iterable[str] | None) -> str:
    """Backup engine key for the detected datastores (first match wins; none detected -> postgres)."""
    names = " ".join(str(d) for d in datastores or []).lower()
    for key, rx in (
        ("sqlserver", r"sql ?server|mssql"),
        ("mysql", r"mysql|mariadb"),
        ("postgres", r"postgres"),
        ("mongodb", r"mongo"),
    ):
        if re.search(rx, names):
            return key
    return "generic" if names.strip() else "postgres"


def _keys(title: str) -> list[str]:
    cs = concepts(title)
    keys = [k for k in ("queue", "email", "observability", "cdn", "backup", "secrets") if k in cs]
    if "queue" in cs and _WORKERS.search(title) and not re.search(r"\bqueue", title, re.I):
        keys = ["workers"]
    return keys


def _options(key: str, engine: str) -> str:
    if key == "backup":
        return "; ".join(f"{CLOUD_LABEL[c]}: {v}" for c, v in BACKUP_BY_ENGINE[engine].items())
    return PROVIDER_OPTIONS[key]


def _cloud_service(key: str, engine: str, cloud: str) -> str | None:
    if key == "backup":
        return BACKUP_BY_ENGINE[engine][cloud]
    for part in PROVIDER_OPTIONS.get(key, "").split("; "):
        label, _, svc = part.partition(": ")
        if label == CLOUD_LABEL[cloud]:
            return svc
    return None


def tidy_title(text: str, generic: str | None = None) -> str:
    """Collapse whitespace/punctuation left by removals; a preposition left dangling (at the end or before
    another preposition/conjunction) takes the generic category when there is one, otherwise is dropped;
    trailing stopwords are dropped."""
    words = [w for w in re.sub(r"\s+", " ", text).strip(" -,:;").split(" ") if w]
    out: list[str] = []
    for i, w in enumerate(words):
        nxt = words[i + 1].lower() if i + 1 < len(words) else None
        if w.lower() in PREPOSITIONS and (nxt is None or nxt in PREPOSITIONS or nxt in {"and", "or", "&"}):
            if generic and w.lower() not in {"of", "at"}:
                out += [w, generic]
                generic = None
            continue
        out.append(w)
    while out and out[-1].lower().strip(",;:-") in TRAILING_STOP:
        out.pop()
    clean = " ".join(out).strip(" -,:;")
    return clean[:1].upper() + clean[1:] if clean else clean


def _neutral(s: dict[str, object], engine: str = "postgres") -> dict[str, object]:
    """Remove product names from the title; list each provider's option (or the original examples) in why."""
    title = str(s.get("title") or "")
    examples = [m.group(1).strip() for m in _EXAMPLES.finditer(title)]
    clean = _EXAMPLES.sub("", title).strip()
    keys = _keys(title)
    if _PRODUCT.search(clean):
        clean = tidy_title(_PRODUCT.sub(" ", clean), GENERIC.get(keys[0]) if keys else None)
    if clean == title:
        return s
    opts = "; ".join(_options(k, engine) for k in keys)
    why = str(s.get("why") or "").rstrip()
    if opts:
        why = f"{why} Options by provider: {opts}." if why else f"Options by provider: {opts}."
    elif examples:
        why = f"{why} Examples: {'; '.join(examples)}." if why else f"Examples: {'; '.join(examples)}."
    return {**s, "title": clean or title, "why": why.strip()}


def _decided(s: dict[str, object], cloud: str, engine: str) -> dict[str, object]:
    """Decided cloud: keep the title's product names (tidied) and name only that cloud's service for the
    concept (backup follows the detected datastore engine), never a by-provider list."""
    raw = str(s.get("title") or "")
    title = tidy_title(raw) or raw
    why = str(s.get("why") or "").rstrip()
    svc = next((v for k in _keys(raw) if (v := _cloud_service(k, engine, cloud))), None)
    if svc and svc.lower() not in why.lower():
        why = f"{why} On {CLOUD_LABEL[cloud]}: {svc}." if why else f"On {CLOUD_LABEL[cloud]}: {svc}."
    return {**s, "title": title, "why": why.strip()}


def _first_sentence(text: str) -> str:
    m = re.match(r"(.+?[.!?])(\s|$)", text.strip())
    return m.group(1) if m else text.strip()


def merge_suggestions(
    ai: list[dict[str, object]],
    deterministic: list[dict[str, object]],
    findings: list[RawFinding] | None = None,
    cloud: str | None = None,
    datastores: Iterable[str] | None = None,
) -> list[dict[str, object]]:
    """AI suggestions followed by deterministic ones, with AI duplicates folded into deterministic ones,
    AI suggestions equivalent to a finding dropped and (no cloud decided) product names neutralised."""
    findings = findings or []
    det = [dict(d) for d in deterministic]
    det_keys = [(concepts(str(d.get("title", ""))), norm_tokens(str(d.get("title", "")))) for d in det]
    finding_toks = [norm_tokens(f.title) for f in findings]
    finding_ops: set[str] = set()
    for f in findings:
        if f.origin == "ai":
            finding_ops |= concepts(f.title) & OPERATIONAL
    engine = db_engine(datastores)
    align = {ALIGN_RULES[f.rule_id]: f for f in findings if f.rule_id in ALIGN_RULES}
    out: list[dict[str, object]] = []
    seen: set[str] = set()
    for s in ai:
        title = str(s.get("title") or "")
        toks, cs = norm_tokens(title), concepts(title)
        if any(_jaccard(toks, ft) >= 0.75 for ft in finding_toks):
            continue  # the finding already says this
        if cs & finding_ops and not cs - OPERATIONAL:
            continue  # an AI operational finding (health checks, backups, monitoring) already says this
        target = next(
            (d for d, (dc, dt) in zip(det, det_keys, strict=True) if (cs & dc) or _jaccard(toks, dt) >= 0.5),
            None,
        )
        if target is not None:
            details = list(target.get("ai_detail") or [])  # type: ignore[call-overload]
            details.append({"title": title, "why": s.get("why"), "effort": s.get("effort")})
            target["ai_detail"] = details
            if not target.get("effort") and s.get("effort"):
                target["effort"] = s["effort"]
            continue
        f = next((align[c] for c in cs if c in align), None)
        if f is not None:
            s = {**s, "title": _aligned_title(f), "why": _first_sentence(f.recommendation) or s.get("why")}
        s = _decided(s, cloud, engine) if cloud in CLOUD_LABEL else _neutral(s, engine)
        key = " ".join(norm_tokens(str(s.get("title") or "")))
        if key in seen:
            continue
        seen.add(key)
        out.append(s)
    return out + det


def _aligned_title(f: RawFinding) -> str:
    if f.rule_id == "cost.cdn-missing" and "server-rendered" in f.description:
        return "Put a CDN in front of the server-rendered app for its static assets"
    return f.title
