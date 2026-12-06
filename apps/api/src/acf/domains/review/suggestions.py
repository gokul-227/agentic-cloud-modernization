"""Suggestion merge and de-duplication.

AI suggestions often restate a deterministic (requirements-derived) suggestion under a product name
("Managed Queue Service (e.g., Amazon SQS, Azure Service Bus)" vs "Queue and worker pool for bursty or
scheduled jobs"), or restate a finding ("Missing success metrics" vs finding "Missing: Success metrics").

- An AI suggestion that shares a concept (queue, PDF, email, ...) or most title tokens with a deterministic
  suggestion is folded into it: the deterministic one is kept and the AI text is added as ``ai_detail``.
- An AI suggestion equivalent to a finding is dropped (the finding already says it); one that restates a
  finding with more specific wording (CDN vs server-rendered app) is aligned with the finding's wording.
- Without a decided cloud, product names are removed from AI suggestion titles; the body lists the
  equivalent services of all three providers (or the original examples when the concept has none).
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
}
_CONCEPT_RX = {k: re.compile(p, re.I) for k, p in CONCEPTS.items()}

# Provider-neutral options per concept (AWS / Azure / GCP).
PROVIDER_OPTIONS: dict[str, str] = {
    "queue": "AWS: Amazon SQS; Azure: Service Bus or Storage Queues; GCP: Pub/Sub or Cloud Tasks",
    "workers": "AWS: ECS on Fargate or Lambda; Azure: Container Apps jobs or Functions; GCP: Cloud Run jobs",
    "email": "AWS: Amazon SES; Azure: Communication Services Email; GCP: a marketplace provider such as SendGrid",
    "observability": "AWS: CloudWatch; Azure: Azure Monitor; GCP: Cloud Monitoring",
    "cdn": "AWS: CloudFront; Azure: Front Door; GCP: Cloud CDN",
    "backup": "AWS: RDS automated backups/PITR; Azure: Database for PostgreSQL PITR; GCP: Cloud SQL PITR",
}
_EXAMPLES = re.compile(r"\s*\((?:e\.g\.|eg\.|for example|such as)[,:]?\s*([^)]*)\)", re.I)
_PRODUCT = re.compile(
    r"\b(?:Amazon|AWS|Azure|Google Cloud|GCP|Cloud Run|Fargate|Lambda|CloudWatch|CloudFront|SQS|SNS|SES"
    r"|Pub/Sub|Service Bus|Front Door|Cloud SQL|RDS|DynamoDB|Cosmos DB)\b[\w /-]*",
)
_WORKERS = re.compile(r"\bworkers?\b|serverless|background", re.I)
# Finding rules whose wording should replace an AI suggestion on the same concept.
ALIGN_RULES = {"cost.cdn-missing": "cdn"}


def concepts(text: str) -> set[str]:
    return {k for k, rx in _CONCEPT_RX.items() if rx.search(text)}


def _jaccard(a: Iterable[str], b: Iterable[str]) -> float:
    sa, sb = set(a), set(b)
    return len(sa & sb) / len(sa | sb) if sa and sb else 0.0


def _neutral(s: dict[str, object]) -> dict[str, object]:
    """Remove product names from the title; list each provider's option (or the original examples) in why."""
    title = str(s.get("title") or "")
    examples = [m.group(1).strip() for m in _EXAMPLES.finditer(title)]
    clean = _EXAMPLES.sub("", title).strip()
    if _PRODUCT.search(clean):
        clean = _PRODUCT.sub("", clean).replace("  ", " ").strip(" -,:")
    if clean == title:
        return s
    cs = concepts(title)
    keys = [k for k in ("queue", "email", "observability", "cdn", "backup") if k in cs]
    if "queue" in cs and _WORKERS.search(title) and not re.search(r"\bqueue", title, re.I):
        keys = ["workers"]
    opts = "; ".join(PROVIDER_OPTIONS[k] for k in keys)
    why = str(s.get("why") or "").rstrip()
    if opts:
        why = f"{why} Options by provider: {opts}." if why else f"Options by provider: {opts}."
    elif examples:
        why = f"{why} Examples: {'; '.join(examples)}." if why else f"Examples: {'; '.join(examples)}."
    return {**s, "title": clean[:1].upper() + clean[1:] if clean else title, "why": why.strip()}


def _first_sentence(text: str) -> str:
    m = re.match(r"(.+?[.!?])(\s|$)", text.strip())
    return m.group(1) if m else text.strip()


def merge_suggestions(
    ai: list[dict[str, object]],
    deterministic: list[dict[str, object]],
    findings: list[RawFinding] | None = None,
    cloud: str | None = None,
) -> list[dict[str, object]]:
    """AI suggestions followed by deterministic ones, with AI duplicates folded into deterministic ones,
    AI suggestions equivalent to a finding dropped and (no cloud decided) product names neutralised."""
    findings = findings or []
    det = [dict(d) for d in deterministic]
    det_keys = [(concepts(str(d.get("title", ""))), norm_tokens(str(d.get("title", "")))) for d in det]
    finding_toks = [norm_tokens(f.title) for f in findings]
    align = {ALIGN_RULES[f.rule_id]: f for f in findings if f.rule_id in ALIGN_RULES}
    out: list[dict[str, object]] = []
    seen: set[str] = set()
    for s in ai:
        title = str(s.get("title") or "")
        toks, cs = norm_tokens(title), concepts(title)
        if any(_jaccard(toks, ft) >= 0.75 for ft in finding_toks):
            continue  # the finding already says this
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
        if not cloud:
            s = _neutral(s)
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
