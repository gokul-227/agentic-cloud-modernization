"""Replay exported review JSON ({"review": ..., "findings": [...]}) through the finding post-processing and
print before/after counts and scores. Usage: uv run python -m tests.replay_findings [-v] FILE..."""

import copy
import json
import sys

from acf.domains.review.analyzers.base import RawFinding, dedup
from acf.domains.review.engine import score
from acf.domains.review.postprocess import (
    AI_CONTEXT,
    DEP_ROLLUP,
    build_facts,
    needs_verification,
    new_drop_log,
    postprocess,
    scrub_text,
    validate_against_facts,
)


def scored(findings: list[RawFinding]) -> int:
    """Findings that carry weight in the score; dependency children count once via their roll-up."""
    rollup = any(f.rule_id == DEP_ROLLUP for f in findings)
    return sum(
        1
        for f in findings
        if f.severity != "info"
        and not needs_verification(f)
        and not (rollup and f.rule_id.startswith("dep.") and f.rule_id != DEP_ROLLUP)
    )


def replay(path: str, verbose: bool = False) -> dict[str, object]:
    with open(path) as fh:
        d = json.load(fh)
    r = d["review"]
    raws = [
        RawFinding(
            f["area"], f["severity"], f["title"], f["description"], f["recommendation"], f["rule_id"],
            copy.deepcopy(f["evidence"]), f["effort"], f["origin"], f["confidence"] or 1.0,
        )
        for f in d["findings"]
    ]  # fmt: skip
    analysed = {a for a, v in r["scores"].items() if v is not None}
    before = {"findings": len(raws), "scored": scored(raws), "overall": r["overall_score"]}
    # Stored AI suggestions live in profile.suggestions: replay them as ai.feature findings too.
    stored = [] if any(f.rule_id == "ai.feature" for f in raws) else r["profile"].get("suggestions") or []
    for sg in stored:
        prefix = "New feature: " if sg.get("kind") == "new" else "Enhance: "
        raws.append(RawFinding("features", "info", prefix + sg["title"], sg.get("why") or "", "", "ai.feature", [],
                               sg.get("effort"), "ai", 0.6))  # fmt: skip
    facts = build_facts(r["profile"])
    dropped = new_drop_log()
    titles = {id(f): f.title for f in raws}
    kept_raws = validate_against_facts(raws, facts, dropped)
    kept_ids = {id(f) for f in kept_raws}
    dropped_titles = [t for i, t in titles.items() if i not in kept_ids]
    summary = scrub_text(r.get("summary"), facts, dropped)
    out, suggestions = postprocess(dedup(kept_raws), None)
    scores, overall = score(out, analysed)
    after = {
        "findings": len(out),
        "scored": scored(out),
        "suggestions": len(suggestions),
        "needs_verification": sum(1 for f in out if needs_verification(f)),
        "overall": overall,
        "dropped_ai": dropped,
    }
    if verbose:
        print(f"   facts {facts}\n   dropped {dropped_titles}\n   summary {summary}")
        print(f"== {d.get('repo')}\n   before {r['scores']}\n   after  {scores}")
        for f in out:
            ctx = [e["title"] for e in f.evidence if e.get("type") == AI_CONTEXT]
            print(f"   {f.area[:5]:5} {f.severity[:4]:4} {f.origin[:2]} {f.rule_id[:20]:20} {f.title[:58]:58} {ctx}")
    return {"repo": d.get("repo"), "before": before, "after": after}


if __name__ == "__main__":
    verbose = "-v" in sys.argv
    for p in [a for a in sys.argv[1:] if a != "-v"]:
        print(json.dumps(replay(p, verbose)))
