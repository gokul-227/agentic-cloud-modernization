"""AI findings, suggestions and summary sentences must not contradict the deterministic facts."""

from acf.config import get_settings
from acf.domains.review import ai
from acf.domains.review.analyzers.base import RawFinding, load_zip
from acf.domains.review.postprocess import (
    build_facts,
    contradiction,
    facts_digest,
    new_drop_log,
    scrub_text,
    validate_against_facts,
)
from tests.test_review_analyzers import make_zip

SERVERLESS = {
    "has_iac": True,
    "has_ci": True,
    "has_tests": True,
    "has_observability": True,
    "has_docker": False,
    "has_kubernetes": False,
    "clouds_detected": ["aws"],
    "languages": {"Python": 800},
    "datastores": [],
    "current_architecture": {
        "nodes": [
            {"id": "fn", "kind": "function", "tech": "AWS Lambda"},
            {"id": "db", "kind": "database", "tech": "Amazon DynamoDB"},
            {"id": "idp", "kind": "identity", "tech": "Amazon Cognito"},
        ]
    },
}
BARE = {"has_iac": False, "has_ci": False, "has_tests": False, "has_observability": False, "languages": {"Go": 10}}


def ai_f(title: str, desc: str = "", rule: str = "ai.architecture", area: str = "architecture") -> RawFinding:
    return RawFinding(area, "medium", title, desc, "", rule, [{"type": "ai_reasoning"}], None, "ai", 0.7)


def test_build_facts_from_profile_and_snapshot():
    f = build_facts(SERVERLESS)
    assert f["serverless"] and f["iac"] and f["ci"] and not f["containers"]
    assert f["datastores"] == ["Amazon DynamoDB"] and f["auth"] == ["Amazon Cognito"]
    snap = load_zip(
        make_zip(
            {
                "template.yaml": "AWSTemplateFormatVersion: '2010-09-09'\nTransform: AWS::Serverless-2016-10-31\n"
                "Resources:\n  Fn:\n    Type: AWS::Serverless::Function\n",
                "infra/main.tf": 'resource "aws_s3_bucket" "b" {}\n',
                "cdk.json": "{}",
                "Pulumi.yaml": "name: x\n",
                "main.bicep": "param x string\n",
            }
        )
    )
    tools = build_facts({"has_iac": True}, snap)["iac_tools"]
    assert {"CloudFormation", "SAM", "Terraform", "CDK", "Pulumi", "Bicep"} <= set(tools)  # type: ignore[arg-type]
    assert build_facts({"has_iac": True}, snap)["serverless"]
    d = facts_digest(build_facts(SERVERLESS))
    assert "present: iac, serverless, ci, tests, observability" in d and "absent: containers, kubernetes" in d


def test_iac_rule():
    facts = build_facts(SERVERLESS)
    for t in (
        "No infrastructure as code beyond CloudFormation",
        "Infrastructure not defined as code",
        "Missing IaC",
        "It lacks higher-level IaC tooling like Terraform.",
    ):
        assert contradiction(t, facts) == ("iac_present", "drop"), t
    assert contradiction("No Terraform lockfile", facts) is None  # about a lock file, not IaC absence
    assert contradiction("No infrastructure as code", build_facts(BARE)) is None


def test_ci_tests_observability_rules():
    facts = build_facts(SERVERLESS)
    assert contradiction("No CI/CD pipeline", facts) == ("ci_present", "drop")
    assert contradiction("CI is present without a visible pipeline definition.", facts)[0] == "ci_present"  # type: ignore[index]
    assert contradiction("Vulnerable npm dependencies not addressed in CI", facts) is None
    assert contradiction("Packages are vulnerable but no CI step fails on them.", facts) is None
    assert contradiction("No automated tests", facts) == ("tests_present", "drop")
    assert contradiction("Lack of test coverage", facts) == ("tests_present", "drop")
    assert contradiction("Tests exist but are minimal.", facts) is None
    assert contradiction("No monitoring or alerting", facts) == ("observability_present", "drop")
    assert contradiction("There are no explicit metrics or tracing.", facts)[0] == "observability_present"  # type: ignore[index]
    bare = build_facts(BARE)
    for t in ("No CI/CD pipeline", "No automated tests", "No monitoring or alerting"):
        assert contradiction(t, bare) is None


def test_container_rule_serverless_drops_otherwise_suggests():
    assert contradiction("No Docker or Kubernetes support", build_facts(SERVERLESS)) == (
        "containers_irrelevant_serverless",
        "drop",
    )
    assert contradiction("No Docker or Kubernetes support", build_facts(BARE)) == ("containers_suggestion", "suggest")
    assert contradiction("No Docker support", build_facts({**BARE, "has_docker": True}))[0] == "containers_present"  # type: ignore[index]
    assert contradiction("New feature: Containerise local development", build_facts(SERVERLESS), True)[1] == "drop"  # type: ignore[index]
    assert contradiction("New feature: Containerise local development", build_facts(BARE), True) is None
    # A gap about containers that exist is not an absence claim.
    assert (
        contradiction("Lacks probes for the application containers", build_facts({**BARE, "has_docker": True})) is None
    )


def test_datastore_auth_and_suggestion_rules():
    facts = build_facts(SERVERLESS)
    assert contradiction("No persistent database", facts) == ("datastore_present", "drop")
    assert contradiction("No database backup configuration", facts) is None
    assert contradiction("No authentication on the API", facts) == ("auth_present", "drop")
    assert contradiction("New feature: Add CI pipeline definition", facts, True) == ("ci_present", "drop")
    assert contradiction("New feature: Add Terraform module for infrastructure", facts, True)[0] == "iac_present"  # type: ignore[index]
    assert contradiction("Enhance: Add Terraform provider lockfile", facts, True) is None
    assert contradiction("Enhance: Expand unit test suite", facts, True) is None
    assert contradiction("New feature: Add automated tests", facts, True)[0] == "tests_present"  # type: ignore[index]
    assert contradiction("New feature: Add automated tests", build_facts(BARE), True) is None


def test_validate_drops_downgrades_and_logs():
    log = new_drop_log()
    rule = RawFinding("architecture", "medium", "No infrastructure as code", "", "", "inv.no-iac")
    findings = [
        ai_f("No infrastructure as code beyond CloudFormation"),
        ai_f("Missing API throttling", "No throttling is set. CI is missing. Add a usage plan."),
        ai_f("New feature: Add CI pipeline", rule="ai.feature", area="features"),
        rule,
    ]
    out = validate_against_facts(findings, build_facts(SERVERLESS), log)
    assert [f.title for f in out] == ["Missing API throttling", "No infrastructure as code"]  # analyzer untouched
    assert out[0].description == "No throttling is set. Add a usage plan."
    assert log["findings"] == 1 and log["suggestions"] == 1 and log["sentences"] == 1
    assert log["reasons"] == {"iac_present": 1, "ci_present": 2}

    log2 = new_drop_log()
    (f,) = validate_against_facts([ai_f("No Docker or Kubernetes support")], build_facts(BARE), log2)
    assert (f.rule_id, f.severity, f.area) == ("ai.feature", "info", "features") and log2["downgraded"] == 1


def test_scrub_summary():
    s = (
        "A serverless cart on AWS. It includes CloudFormation but lacks higher-level IaC tooling like Terraform. "
        "CI is present without a visible pipeline definition. Key gaps include backups."
    )
    log = new_drop_log()
    assert scrub_text(s, build_facts(SERVERLESS), log) == "A serverless cart on AWS. Key gaps include backups."
    assert log["sentences"] == 2


async def test_ai_review_applies_facts(monkeypatch):
    calls = []
    first = {
        "summary": "A cart. It has no automated tests.",
        "findings": [
            {"area": "architecture", "severity": "medium", "title": "No infrastructure as code beyond CloudFormation"},
            {"area": "cloud", "severity": "low", "title": "No Docker or Kubernetes support"},
            {"area": "security", "severity": "medium", "title": "Missing API throttling"},
        ],
        "feature_suggestions": [{"title": "Add CI pipeline definition", "kind": "new"}],
    }

    async def fake(settings, system, user, *, max_tokens=6000):
        calls.append((system, user))
        if len(calls) == 1:
            return first, "groq:test"
        raise ai.NoModelAvailable("groq: HTTP 429")

    monkeypatch.setattr(ai, "complete_json", fake)
    out, extra, _ = await ai.review(get_settings(), None, [("PRD", "x")], SERVERLESS, [], "early", None, [])
    assert "Ground truth" in calls[0][1] and "present: iac, serverless" in calls[0][1]
    assert "NEVER claim something listed as present is missing" in calls[0][0]
    assert [f.title for f in out] == ["Missing API throttling"]
    assert extra["summary"] == "A cart."
    dropped = extra["dropped_ai"]
    assert dropped["findings"] == 2 and dropped["suggestions"] == 1 and dropped["sentences"] == 1  # type: ignore[index]


def test_facts_include_profile_iac_tools_and_framework_versions():
    from acf.domains.review.postprocess import build_facts, facts_digest

    facts = build_facts(
        {"has_iac": True, "iac_tools": ["Helm", "Kustomize"], "framework_versions": {"Rails": "8.1.4.1"}}
    )
    assert facts["iac_tools"] == ["Helm", "Kustomize"]
    d = facts_digest(facts)
    assert "Helm" in d and "Rails 8.1.4.1" in d
