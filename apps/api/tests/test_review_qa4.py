"""QA round 4: grounded requirements (no invented NFRs for code-only repos), requirements-only finding
calibration, coverage-aware features/cloud scores, build-plan narrative for requirements-only reviews,
narrative strategies aligned with the target table, and export counts matching the API."""

from __future__ import annotations

from types import SimpleNamespace

from acf.domains.review import ai, report
from acf.domains.review.analyzers.base import FileEntry, RawFinding, Snapshot
from acf.domains.review.engine import ai_areas, score
from acf.domains.review.postprocess import (
    ground_requirements,
    new_drop_log,
    requirements_only_findings,
    split_suggestions,
)

INVENTED = [
    "Availability >= 99.9%",
    "Latency <= 200 ms for API calls",
    "RPO <= 5 minutes, RTO <= 15 minutes",
    "Data residency in EU and US regions",
    "Compliance with GDPR and PCI DSS as applicable",
    "Monthly cloud budget <= $5,000",
    "Scale to support 10,000 concurrent users",
]
TODOS = [
    "Implement automated test suite covering at least 80% of code.",
    "Establish a CI pipeline that runs linting, tests, and builds on each commit.",
    "Upgrade or replace vulnerable dependencies: next, next-auth.",
]
CAPABILITIES = [
    "Users can browse blog pages and bakery locations.",
    "Editors can publish recipes through the CMS admin.",
    "The system stores posts and users in PostgreSQL.",
]


def _snap(files: dict[str, str]) -> Snapshot:
    return Snapshot(files={k: FileEntry(k, len(v), v) for k, v in files.items()})


def test_code_only_repo_drops_invented_nfrs_and_moves_todos():
    log = new_drop_log()
    kept, todos = ground_requirements(INVENTED + TODOS + CAPABILITIES, "DEBUG = False", False, log)
    assert kept == CAPABILITIES
    assert todos == TODOS
    assert log["reasons"]["unsupported_target"] == len(INVENTED)
    assert log["reasons"]["engineering_todo"] == len(TODOS)


def test_claims_kept_when_the_requirements_or_config_state_them():
    spec = "99.9% availability. EU tenants' data stored in the EU. PCI DSS SAQ A. Budget under USD 1,500/month."
    reqs = ["Availability: 99.9% for the payment page", "Data residency: EU tenant data stays in the EU",
            "Compliance: PCI DSS SAQ A", "Budget: infrastructure under USD 1,500 per month"]  # fmt: skip
    kept, todos = ground_requirements(reqs, spec, True, None)
    assert kept == reqs and todos == []
    # a number the spec never states is still dropped
    assert ground_requirements(["Availability: 99.99%"], spec, True, None)[0] == []
    # with a requirements doc an imperative requirement is a requirement, not a to-do
    assert ground_requirements(["Implement SSO with Google"], spec, True, None) == (["Implement SSO with Google"], [])


def test_pronoun_us_is_not_a_region():
    kept, _ = ground_requirements(["Visitors can contact us through a form"], "", False, None)
    assert kept == ["Visitors can contact us through a form"]


def test_grounding_evidence_includes_config_files():
    snap = _snap({"config/settings.py": "DATA_REGION = 'eu-west-1'  # 30 days log retention", "app.py": "x"})
    ev = ai.grounding_evidence(snap, [])
    assert ground_requirements(["Logs retained for 30 days"], ev, False, None)[0] == ["Logs retained for 30 days"]


def test_capability_paths_and_prompt_without_requirements():
    snap = _snap({"app/page.tsx": "", "app/api/posts/route.ts": "", "prisma/schema.prisma": "", "tests/x.test.ts": ""})
    assert set(ai.capability_paths(snap)) == {"app/page.tsx", "app/api/posts/route.ts", "prisma/schema.prisma"}
    prompt = ai.system_prompt(False)
    assert "inferred product capabilities" in prompt and "NEVER invent non-functional targets" in prompt
    assert "MUST keep every listed non-functional requirement" in ai.system_prompt(True)
    text = ai.digest(snap, [], {}, [], "growth", None)
    assert "Code evidence for product capabilities: app/api/posts/route.ts" in text


async def test_review_without_requirements_is_inferred_and_grounded(monkeypatch):
    async def fake(settings, system, user, max_tokens=0):
        if "cloud_options" in system:
            raise ai.NoModelAvailable("no cloud call in this test")
        return {
            "summary": "A Next.js blog.",
            "requirements_refined": INVENTED + TODOS + CAPABILITIES,
            "findings": [],
        }, "m"

    monkeypatch.setattr(ai, "complete_json", fake)
    snap = _snap({"app/page.tsx": "export default function Page() {}", "package.json": "{}"})
    out, extra, _ = await ai.review(SimpleNamespace(), snap, [], {}, [], "growth", None, [])
    assert extra["requirements_basis"] == "inferred_from_code"
    assert extra["requirements_refined"] == CAPABILITIES
    _, suggestions = split_suggestions(out)
    assert [s["title"] for s in suggestions] == TODOS


SPEC = "Payments via Stripe Checkout (hosted); we never store card numbers (PCI DSS SAQ A). EU data in the EU."


def _ai(area, sev, title, desc=""):
    return RawFinding(
        area, sev, title, desc, "r", "ai." + area, [{"type": "ai_reasoning"}], origin="ai", confidence=0.7
    )


def test_requirements_only_code_absence_becomes_build_plan_and_pci_is_calibrated():
    fs = [
        _ai("architecture", "high", "No Infrastructure-as-Code (IaC) Detected"),
        _ai("architecture", "medium", "Missing CI/CD pipeline"),
        _ai("security", "high", "PCI DSS Scope Not Fully Addressed", "Card data handling must be scoped."),
        _ai("performance", "medium", "Burst Capacity Planning Needed"),
    ]
    log = new_drop_log()
    requirements_only_findings(fs, SPEC, log)
    kept, suggestions = split_suggestions(fs)
    assert [(f.title, f.severity) for f in kept] == [
        ("PCI DSS Scope Not Fully Addressed", "low"),
        ("Burst Capacity Planning Needed", "medium"),
    ]
    assert [(s["title"], s["kind"]) for s in suggestions] == [
        ("No Infrastructure-as-Code (IaC) Detected", "build"),
        ("Missing CI/CD pipeline", "build"),
    ]
    # without a hosted-payments statement, PCI keeps its severity
    other = [_ai("security", "high", "PCI DSS scope not addressed")]
    requirements_only_findings(other, "We process card payments in our own vault.", None)
    assert other[0].severity == "high"


def test_features_and_cloud_scored_only_with_real_analysis():
    suggestion = RawFinding("features", "info", "New feature: x", "d", "r", "ai.feature", [], origin="ai")
    undecided = _ai("cloud", "info", "Cloud Provider Undecided")
    # code repo, no requirements doc, only suggestions: features is not analysed (was 100)
    assert "features" not in ai_areas(True, [suggestion])
    # requirements-only: an info "undecided" note is not cloud analysis (was 100)
    areas = ai_areas(False, [undecided, suggestion], has_requirements=True)
    assert "cloud" not in areas and "features" in areas
    scores, _ = score([], {"requirements"} | areas)
    assert scores["cloud"] is None
    # an AI feature finding that cites code counts
    feat = RawFinding("features", "medium", "Checkout lacks retries", "d", "r", "ai.features",
                      [{"type": "code", "path": "app/checkout.ts"}], origin="ai", confidence=0.7)  # fmt: skip
    assert "features" in ai_areas(True, [feat])
    assert "cloud" in ai_areas(False, [_ai("cloud", "medium", "Multi-region failover needed")])


PROPOSED = {
    "nodes": [
        {"id": "web", "kind": "frontend", "tech": "Web app"},
        {"id": "api", "kind": "service", "tech": "API"},
        {"id": "db", "kind": "database", "tech": "PostgreSQL"},
    ],
    "edges": [{"source": "web", "target": "api", "kind": "calls"}, {"source": "api", "target": "db", "kind": "calls"}],
}


def test_narrative_input_uses_proposed_graph_for_requirements_only():
    assert ai.narrative_input({"target_architectures": {"basis": "requirements", "proposed": PROPOSED}}) == (
        PROPOSED,
        "build",
    )
    cur = {"nodes": [{"id": "app", "kind": "frontend", "tech": "Next.js"}]}
    assert ai.narrative_input({"current_architecture": cur}) == (cur, "migrate")
    assert ai.narrative_input({}) == (None, "migrate")


async def test_build_plan_narrative(monkeypatch):
    seen = {}

    async def fake(settings, system, user, max_tokens=0):
        seen["system"] = system
        return {
            "phases": [
                {"name": "Foundations", "components": [{"id": "db", "strategy": "replatform", "why": "Data first."}]},
                {"name": "Core flows", "components": [{"id": "api", "strategy": "build", "why": "Invoices."}]},
            ],
            "risks": [],
            "rationale": "Build data and identity first.",
        }, "m"

    monkeypatch.setattr(ai, "complete_json", fake)
    out = await ai.architecture_narrative(SimpleNamespace(), PROPOSED, set(), "build")
    assert "BUILD a new product" in seen["system"]
    assert out["kind"] == "build_plan"
    assert out["strategies"] == {"db": "build", "api": "build"}


NEXT_TARGETS = {
    "clouds": {
        c: {
            "rows": [
                {"component": "app", "strategy": "replatform"},
                {"component": "postgresql", "strategy": "replatform"},
            ]
        }
        for c in ("aws", "azure", "gcp")
    }
}
NEXT_GRAPH = {
    "nodes": [
        {"id": "app", "kind": "frontend", "tech": "Next.js"},
        {"id": "postgresql", "kind": "database", "tech": "PostgreSQL"},
    ]
}


LIFT = "Lift-and-shift the Next.js frontend onto container or VM instances"


async def test_narrative_strategy_follows_target_table(monkeypatch):
    async def fake(settings, system, user, max_tokens=0):
        return {
            "phases": [
                {"name": "Data", "components": [{"id": "postgresql", "strategy": "replatform", "why": "Managed DB."}]},
                {"name": "App", "components": [
                    {"id": "app", "strategy": "rehost", "why": LIFT}
                ]},
            ],
            "risks": [],
            "rationale": "Data first.",
        }, "m"  # fmt: skip

    monkeypatch.setattr(ai, "complete_json", fake)
    out = await ai.architecture_narrative(SimpleNamespace(), NEXT_GRAPH, set(), "migrate", NEXT_TARGETS)
    assert out["strategies"] == {"postgresql": "replatform", "app": "replatform"}
    assert out["aligned_with_table"] == 1
    assert "Lift-and-shift" not in out["phases"][1]["components"][0]["why"]
    assert ai.normalize_strategy("rehost", "run on AWS App Runner") == "replatform"
    mixed = {"aws": {"rows": [{"component": "x", "strategy": "rehost"}]}}
    mixed["gcp"] = {"rows": [{"component": "x", "strategy": "replatform"}]}
    assert ai.table_strategies({"clouds": mixed}) == {}


def test_alignment_table_wins_for_every_strategy():
    nar = {"phases": [{"name": "p", "components": [{"id": "a", "strategy": "retain", "why": "Already on target."}]}]}
    out = ai._align(nar, {"a": "replatform"})
    assert out["strategies"] == {"a": "replatform"} and out["aligned_with_table"] == 1
    assert out["phases"][0]["components"][0]["why"] == ai.STRATEGY_LINE["replatform"]


def _row(sev, rule, evidence=None):
    return {"severity": sev, "rule_id": rule, "evidence": evidence or [], "area": "security", "title": rule}


def test_export_counts_match_api_semantics():
    items = [
        _row("high", "dep.rollup"),
        _row("high", "dep.a"),
        _row("high", "dep.b"),
        _row("high", "sec.x"),
        _row("info", "ai.security", [{"type": "needs_verification"}]),
        _row("medium", "q.y"),
    ]
    counts, sep = report.finding_counts(items)
    assert counts == {"high": 2, "medium": 1}
    assert sep == {"dependencies_rollup": 2, "needs_verification": 1}
    # without a roll-up parent, dep findings count by severity
    assert report.finding_counts([_row("high", "dep.a")])[0] == {"high": 1}
