"""QA5 live-run regressions: suggestion dedup, AI secret calibration, partial IaC, suppressed duplicates."""

from __future__ import annotations

from acf.domains.review.analyzers import inventory
from acf.domains.review.analyzers.base import RawFinding
from acf.domains.review.postprocess import NEEDS_VERIFICATION, merge_cross_source, needs_verification, postprocess
from acf.domains.review.suggestions import merge_suggestions


def _ai(title: str, why: str, kind: str = "new", effort: str | None = "S") -> dict[str, object]:
    return {"title": title, "kind": kind, "why": why, "effort": effort, "origin": "ai"}


def _det(title: str, why: str) -> dict[str, object]:
    return {"title": title, "kind": "enhance", "why": why, "effort": None, "origin": "requirements"}


# --- 1. requirements-only review (qa5_reqs.json excerpt) ---------------------------------------------------
REQ_AI = [
    _ai("Missing success metrics", "No quantitative success metrics are specified.", "build"),
    _ai("Managed Queue Service (e.g., Amazon SQS, Azure Service Bus)", "Reliable buffering for bursty jobs"),
    _ai("Serverless Background Workers (e.g., AWS Fargate, Cloud Run)", "Runs scheduled and burst workloads"),
    _ai("PDF Generation Service (e.g., PDFreactor, DocRaptor)", "High-quality branded PDFs"),
    _ai("Email Delivery Platform (e.g., SendGrid, Mailgun) with open/click tracking", "Deliverability"),
    _ai("Idempotent Stripe Webhook Processor", "Exactly-once payment status updates", "enhance", "M"),
    _ai("Audit Trail Service (append-only log)", "Immutable invoice history", effort="M"),
    _ai("Regional Data Store Configuration", "EU and AU data residency", effort="M"),
    _ai("Backup & Disaster Recovery Automation", "Meets RPO/RTO", effort="M"),
    _ai("Metrics & Alerting Dashboard (e.g., CloudWatch, Azure Monitor)", "Visibility for the 99.9% SLA"),
]
REQ_DET = [
    _det("Queue and worker pool for bursty or scheduled jobs", "Durable queue with autoscaled workers."),
    _det("Idempotent, verified payment and webhook handling", "Verify signatures, store event ids."),
    _det("Authoritative tax and FX rate source", "Daily FX rates."),
    _det("PDF generation service", "Render asynchronously in workers."),
    _det("Email deliverability", "SPF, DKIM and DMARC."),
    _det("Append-only audit trail", "Append-only store."),
    _det("Tenant isolation", "Row-level security."),
    _det("Gapless sequential numbering", "Transactional counter."),
    _det("Integration sync with retries and conflict handling", "OAuth refresh."),
    _det("Regional data placement", "Per-region deployments."),
    _det("Backups and tested recovery", "PITR and restore drills."),
    _det("Data export and deletion workflow", "Every store."),
]
REQ_FINDINGS = [
    RawFinding("features", "medium", "Missing: Acceptance criteria", "", "", "req.missing.acceptance"),
    RawFinding("features", "low", "Missing: Success metrics", "", "", "req.missing.metrics"),
]


def test_requirements_suggestions_semantic_dedup() -> None:
    out = merge_suggestions(REQ_AI, REQ_DET, REQ_FINDINGS, None)
    titles = [str(s["title"]) for s in out]
    assert len(out) == len(REQ_DET) + 1  # 22 before; only the dashboard has no deterministic counterpart
    assert "Missing success metrics" not in titles  # equivalent finding exists
    assert not any("e.g." in t or "SQS" in t or "CloudWatch" in t for t in titles)
    queue = next(s for s in out if s["title"] == "Queue and worker pool for bursty or scheduled jobs")
    details = [d["title"] for d in queue["ai_detail"]]  # type: ignore[union-attr]
    assert any("Queue" in t for t in details) and any("Workers" in t for t in details)
    assert queue["effort"] == "S"
    pdf = next(s for s in out if s["title"] == "PDF generation service")
    assert pdf["ai_detail"]
    dash = next(s for s in out if s["origin"] == "ai")
    assert dash["title"] == "Metrics & Alerting Dashboard"
    assert all(p in str(dash["why"]) for p in ("AWS", "Azure", "GCP"))


def test_product_names_kept_when_cloud_decided() -> None:
    out = merge_suggestions([REQ_AI[-1]], [], [], "aws")
    assert out[0]["title"] == REQ_AI[-1]["title"]


def test_neutral_title_lists_all_three_providers() -> None:
    out = merge_suggestions([_ai("Managed Queue Service (e.g., Amazon SQS, Azure Service Bus)", "Buffering")], [], [])
    assert out[0]["title"] == "Managed Queue Service"
    assert "Pub/Sub" in str(out[0]["why"]) and "SQS" in str(out[0]["why"])


# --- 5. Next.js SSR: CDN suggestion aligned with the SSR-aware finding (qa5_nextprisma.json) ----------------
def test_cdn_suggestion_aligned_with_ssr_finding() -> None:
    cdn = RawFinding(
        "cost",
        "low",
        "Web frontend without a CDN for static assets",
        "A server-rendered web frontend is part of the architecture but no CDN is declared.",
        "Put a CDN in front of the app and cache the static asset paths (for Next.js, /_next/static and public/) "
        "with long lifetimes; keep dynamic pages and API routes on the server. AWS: CloudFront.",
        "cost.cdn-missing",
    )
    out = merge_suggestions([_ai("Deploy a CDN for static assets", "Reduces latency", "enhance")], [], [cdn], None)
    assert out[0]["title"] == "Put a CDN in front of the server-rendered app for its static assets"
    assert "keep dynamic pages and API routes on the server" in str(out[0]["why"])


# --- 2. Spring: speculative AI secret claim in a dev profile file (qa5_spring.json) -------------------------
def test_ai_secret_in_dev_profile_is_low_and_needs_verification() -> None:
    f = RawFinding(
        "security",
        "medium",
        "Potential hard-coded database credentials",
        "Application property files (e.g., src/main/resources/application-mysql.properties) may contain "
        "plaintext credentials for local development.",
        "",
        "ai.security",
        [{"line": 8, "path": "src/main/resources/application-mysql.properties", "type": "code"}],
        origin="ai",
    )
    (out,) = merge_cross_source([f])
    assert needs_verification(out) and out.severity == "info"
    nv = next(e for e in out.evidence if e["type"] == NEEDS_VERIFICATION)
    assert nv["claimed_severity"] == "low"


def test_ai_secret_concrete_in_dev_profile_is_low() -> None:
    f = RawFinding(
        "security",
        "high",
        "Hard-coded database password",
        "spring.datasource.password is set in the mysql profile.",
        "",
        "ai.security",
        [{"line": 8, "path": "src/main/resources/application-mysql.properties", "type": "code", "verified": True}],
        origin="ai",
    )
    (out,) = merge_cross_source([f])
    assert out.severity == "low" and not needs_verification(out)


# --- 3. Spring: Kubernetes manifests are partial IaC ---------------------------------------------------------
def _prof(**kw: object) -> dict[str, object]:
    base: dict[str, object] = {
        "lines_of_code": 5000, "has_tests": True, "has_ci": True, "has_iac": False, "iac_tools": [],
        "has_observability": True, "has_readme": True, "has_lockfile": True, "has_kubernetes": False,
        "has_compose": False,
    }  # fmt: skip
    return {**base, **kw}


def test_k8s_without_cloud_iac_is_low_partial_finding() -> None:
    rules = {f.rule_id: f for f in inventory.findings(_prof(has_kubernetes=True))}
    assert "inv.no-iac" not in rules
    assert rules["inv.no-cloud-iac"].severity == "low"
    assert rules["inv.no-cloud-iac"].title == "Cloud resources (DB, networking) not provisioned as code"


def test_compose_only_or_cloud_iac_has_no_iac_finding() -> None:
    for prof in (_prof(has_compose=True), _prof(has_kubernetes=True, has_iac=True, iac_tools=["Helm", "Terraform"])):
        rules = {f.rule_id for f in inventory.findings(prof)}
        assert not rules & {"inv.no-iac", "inv.no-cloud-iac"}
    assert "inv.no-iac" in {f.rule_id for f in inventory.findings(_prof())}


def test_ai_iac_missing_folds_into_partial_finding() -> None:
    (det,) = [f for f in inventory.findings(_prof(has_kubernetes=True)) if f.rule_id == "inv.no-cloud-iac"]
    ai = RawFinding("cloud", "medium", "Infrastructure is not defined as code", "", "", "ai.cloud", origin="ai")
    out = merge_cross_source([det, ai])
    assert out == [det] and det.severity == "low"


# --- 4. podinfo: stacked suppressed duplicates (qa5_gohelm.json) ---------------------------------------------
def _sup(rule: str, title: str) -> RawFinding:
    return RawFinding(
        "security",
        "info",
        title,
        "All locations are suppressed by annotation.",
        "",
        rule,
        [
            {"line": 229, "note": "suppressed by annotation", "path": "cmd/podcli/check.go", "type": "code"},
            {"line": 82, "note": "suppressed by annotation", "path": "cmd/podcli/echo_http.go", "type": "code"},
        ],
    )


def test_suppressed_duplicates_collapse_and_ai_inherits_suppression() -> None:
    pattern = _sup("sec.tls-verify-off-suppressed", "TLS certificate verification disabled (suppressed by annotation)")
    flow = _sup(
        "flow.tls-unverified-suppressed", "TLS certificate/hostname verification disabled (suppressed by annotation)"
    )
    ai = RawFinding(
        "security",
        "info",
        "TLS certificate verification disabled",
        "The gRPC server configuration disables TLS certificate and hostname verification.",
        "",
        "ai.security",
        [
            {"line": 42, "path": "pkg/api/grpc/server.go", "type": "code"},
            {"type": NEEDS_VERIFICATION, "reason": "not shown", "claimed_severity": "info"},
        ],
        origin="ai",
    )
    out, _ = postprocess([pattern, flow, ai], None)
    assert len(out) == 1
    (f,) = out
    assert f.rule_id == "flow.tls-unverified-suppressed"
    assert next(e for e in f.evidence if e["type"] == "occurrences")["count"] == 2
    assert any(e["type"] == "ai_context" for e in f.evidence)


def test_ai_secret_folds_into_suppressed_secret() -> None:
    sup = RawFinding(
        "security",
        "info",
        "Hard-coded secret in configuration (suppressed by annotation)",
        "",
        "",
        "flow.hardcoded-secret-suppressed",
        [
            {
                "cwe": "CWE-798",
                "line": 23,
                "path": "pkg/token/key.go",
                "type": "code",
                "note": "suppressed by annotation",
            }
        ],
    )
    ai = RawFinding(
        "security",
        "high",
        "Hard-coded secret in source",
        "A secret value is embedded directly in source code.",
        "",
        "ai.security",
        [{"line": 27, "path": "pkg/api/grpc/token.go", "type": "code"}],
        origin="ai",
    )
    out = merge_cross_source([sup, ai])
    assert out == [sup] and sup.severity == "info"
