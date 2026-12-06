"""Replay exported review JSON ({"review": ..., "findings": [...]}) through the finding post-processing and
print before/after counts and scores. Usage: uv run python -m tests.replay_findings [-v] FILE..."""

import copy
import json
import sys

from acf.domains.review.analyzers.base import RawFinding, dedup
from acf.domains.review.engine import score
from acf.domains.review.postprocess import AI_CONTEXT, DEP_ROLLUP, needs_verification, postprocess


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
    out, suggestions = postprocess(dedup(raws), None)
    scores, overall = score(out, analysed)
    after = {
        "findings": len(out),
        "scored": scored(out),
        "suggestions": len(suggestions),
        "needs_verification": sum(1 for f in out if needs_verification(f)),
        "overall": overall,
    }
    if verbose:
        print(f"== {d.get('repo')}\n   before {r['scores']}\n   after  {scores}")
        for f in out:
            ctx = [e["title"] for e in f.evidence if e.get("type") == AI_CONTEXT]
            print(f"   {f.area[:5]:5} {f.severity[:4]:4} {f.origin[:2]} {f.rule_id[:20]:20} {f.title[:58]:58} {ctx}")
    return {"repo": d.get("repo"), "before": before, "after": after}


if __name__ == "__main__":
    verbose = "-v" in sys.argv
    for p in [a for a in sys.argv[1:] if a != "-v"]:
        print(json.dumps(replay(p, verbose)))
