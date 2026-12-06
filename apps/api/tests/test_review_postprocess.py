"""Finding post-processing: cross-source dedup, AI evidence verification, dependency roll-up, suggestions."""

from acf.domains.review.analyzers.base import RawFinding, Snapshot, dedup, load_zip
from acf.domains.review.engine import score
from acf.domains.review.postprocess import (
    AI_CONTEXT,
    DEP_ROLLUP,
    merge_cross_source,
    needs_verification,
    norm_title,
    postprocess,
    rollup_dependencies,
    verify_ai_claims,
)
from tests.test_review_analyzers import make_zip


def rule(area, sev, title, rule_id, *paths, line=None):
    ev = [{"type": "code", "path": p, **({"line": line} if line else {})} for p in paths]
    return RawFinding(area, sev, title, "d", "r", rule_id, ev)


def ai(area, sev, title, *paths, line=None, rule_id=None):
    ev = [{"type": "code", "path": p, **({"line": line} if line else {})} for p in paths] or [{"type": "ai_reasoning"}]
    return RawFinding(area, sev, title, "ai text", "ai rec", rule_id or f"ai.{area}", ev, None, "ai", 0.7)


def test_norm_title_handles_hyphens_stopwords_and_synonyms():
    assert norm_title("Hard‑coded secret in configuration") == norm_title("Hard-coded secret in configuration")
    assert norm_title("No database backup configuration") == norm_title("No database backup configuration found")
    assert norm_title("Unpinned base images") == norm_title("Unpinned base image")


def test_ai_duplicates_fold_into_rule_finding_rule_wins():
    key = rule("security", "critical", "Private key committed", "sec.private-key", "certs/server.key", line=1)
    debug = rule("security", "medium", "Debug mode enabled", "sec.debug-on", "vote/app.py", line=51)
    backup = rule("architecture", "high", "No database backup configuration found", "arch.no-db-backup", "compose.yml")
    replica = rule("architecture", "medium", "Single replica for application workloads", "arch.spof-replicas", "k.yaml")
    eol = rule("security", "high", "End-of-life Node.js runtime", "iac.eol-node", "result/Dockerfile", line=1)
    eol_py = rule("security", "high", "End-of-life Python runtime", "iac.eol-python", "seed/Dockerfile", line=1)
    loop = rule("performance", "medium", "Database query inside a loop", "perf.n-plus-one", "a.py", line=8)
    dupes = [
        ai("security", "critical", "Private key committed in source", "certs/server.key"),
        ai("security", "medium", "Flask debug mode enabled in production", "vote/app.py", line=51),
        ai("cloud", "high", "DynamoDB backup not configured", "template.yaml"),
        ai("architecture", "high", "Single replica deployments", "k.yaml"),
        ai("security", "high", "Out‑of‑date runtime images", "result/Dockerfile"),
        ai("performance", "medium", "Database query inside a loop", "b.py"),
    ]
    rules = [key, debug, backup, replica, eol, eol_py, loop]
    out = merge_cross_source(
        verify_ai_claims(rules + dupes, load_zip(make_zip({"vote/app.py": "x\n" * 50 + "app.run(debug=True)\n"})))
    )
    assert out == rules
    assert replica.severity == "medium" and backup.area == "architecture"  # rule severity and area win
    for f in (key, debug, backup, replica, eol, loop):
        ctx = [e for e in f.evidence if e["type"] == AI_CONTEXT]
        assert len(ctx) == 1 and ctx[0]["text"] == "ai text"
    assert not any(e["type"] == AI_CONTEXT for e in eol_py.evidence)  # paired by overlapping path


def test_ai_ai_and_rule_rule_exact_titles_merge():
    a = rule("security", "medium", "CSRF protection disabled", "flow.csrf-disabled", "server.js", line=7)
    b = rule("security", "medium", "CSRF protection disabled", "flow.csrf-disabled", "app.js", line=3)
    x = ai("cost", "medium", "Oversized instances for steady load")
    y = ai("cost", "low", "Oversized instances for steady load")
    out = merge_cross_source([a, b, x, y])
    assert out == [a, x]
    assert {e.get("path") for e in a.evidence} == {"server.js", "app.js"}
    assert x.severity == "medium" and any(e["type"] == AI_CONTEXT for e in x.evidence)


def test_unverified_code_claims_are_downgraded_and_not_scored():
    snap = load_zip(make_zip({"svc/email.py": "import os\nprint('hi')\n", "svc/fetch.py": "requests.get(url)\n"}))
    no_line = ai("security", "high", "Server-side request forgery (SSRF) vulnerability", "svc/email.py")
    wrong_line = ai("security", "high", "Server-side request forgery in email", "svc/email.py", line=2)
    good = ai("security", "high", "SSRF in fetcher", "svc/fetch.py", line=1)
    config = ai("architecture", "medium", "No message queue between services")
    verify_ai_claims([no_line, wrong_line, good, config], snap)
    assert needs_verification(no_line) and no_line.severity == "info"
    assert needs_verification(wrong_line)
    assert not needs_verification(good) and good.severity == "high" and good.evidence[0]["snippet"]
    assert not needs_verification(config) and config.severity == "medium"
    # An unverified claim at another place than the rule finding is not folded into it.
    ssrf = rule("security", "high", "Server-side request forgery", "flow.ssrf", "web/handlers.go", line=465)
    assert merge_cross_source([ssrf, no_line]) == [ssrf, no_line]
    scores, _ = score([ssrf, no_line], {"security"})
    assert scores["security"] == score([ssrf], {"security"})[0]["security"]


def test_dependency_rollup_parent_and_ai_rollup_dropped():
    deps = [
        RawFinding("security", sev, f"Vulnerable dependency: p{i}", "d", "r", "dep.osv",
                   [{"type": "code", "path": "package-lock.json"}, {"type": "advisory", "id": f"GHSA-{i}"}])
        for i, sev in enumerate(["critical", "high", "medium"])
    ]  # fmt: skip
    ai_roll = ai("security", "critical", "Multiple vulnerable third‑party dependencies", "package.json")
    out, _ = postprocess([*deps, ai_roll], None)
    parent = out[0]
    assert parent.rule_id == DEP_ROLLUP and parent.severity == "critical"
    assert parent.title == "Vulnerable dependencies (3 packages, 3 advisories)"
    assert out[1:] == deps and any(e["type"] == AI_CONTEXT for e in parent.evidence)
    assert rollup_dependencies(out) == out  # idempotent
    assert score(out, {"security"}) == score(deps, {"security"})  # one capped contribution, parent adds nothing


def test_suggestions_split_from_findings():
    feat = ai("features", "info", "New feature: Pod autoscaling", rule_id="ai.feature")
    keep = ai("cost", "medium", "Idle staging environment")
    out, sugg = postprocess([feat, keep], None)
    assert out == [keep]
    assert sugg == [{"title": "Pod autoscaling", "kind": "new", "why": "ai text", "effort": None, "origin": "ai"}]


def test_merged_findings_score_once():
    base = [rule("security", "high", "Template auto-escaping disabled", "flow.autoescape-off", "server.js", line=9)]
    dup = ai("security", "high", "Template auto‑escaping disabled", "views/layout.html")
    out, _ = postprocess([*base, dup], Snapshot())
    assert score(out, {"security"}) == score(base, {"security"})


def test_root_mitigated_keeps_info_and_drops_covered_root_duplicates():
    root = rule("security", "medium", "Container runs as root", "iac.docker-root", "a/Dockerfile", "b/Dockerfile")
    mit = rule("security", "info", "Image defaults to root (non-root enforced in Kubernetes)",
               "iac.docker-root-mitigated", "a/Dockerfile")  # fmt: skip
    ai_root = ai("security", "medium", "Containers run as root", "a/Dockerfile")
    out = dedup([root, mit, ai_root])
    assert mit in out and ai_root not in out
    assert [e["path"] for e in root.evidence] == ["b/Dockerfile"] and root in out
    only = rule("security", "medium", "Container runs as root", "iac.docker-root", "a/Dockerfile")
    assert dedup([only, mit]) == [mit]
