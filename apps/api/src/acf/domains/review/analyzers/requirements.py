"""Requirements document checks: completeness of essential sections and ambiguous wording."""

from __future__ import annotations

import re

from acf.domains.review.analyzers.base import RawFinding

SECTIONS = {
    "users": (
        r"\b(persona|target (users?|customers?|audience)|user types?|actors?|who (is|are) (it|this) for)\b",
        "Target users and personas",
        "high",
    ),
    "problem": (r"\b(problem|pain points?|goals?|objectives?|vision|why)\b", "Problem statement and goals", "high"),
    "scope": (r"\b(scope|out of scope|non-goals?|mvp|phase \d|milestones?)\b", "Scope and non-goals", "medium"),
    "acceptance": (
        r"\b(acceptance criteria|given .{1,80} when .{1,80} then|definition of done)\b",
        "Acceptance criteria",
        "medium",
    ),
    "metrics": (r"\b(kpis?|metrics?|success (criteria|measures?)|okrs?|north star)\b", "Success metrics", "medium"),
    "nfr_perf": (
        r"\b(latency|response time|throughput|p9[59]|requests per second|rps|concurren)",
        "Performance targets",
        "medium",
    ),
    "nfr_avail": (
        r"\b(availability|uptime|sla|slo|rto|rpo|disaster recovery|backup)\b",
        "Availability and recovery targets",
        "medium",
    ),
    "nfr_security": (
        r"\b(security|authentication|authori[sz]ation|encryption|gdpr|hipaa|pci|soc ?2|privacy)\b",
        "Security, privacy and compliance requirements",
        "high",
    ),
    "nfr_scale": (r"\b(scal(e|ability)|number of users|growth|peak|load)\b", "Scale and growth assumptions", "low"),
}
VAGUE = re.compile(
    r"\b(fast|quick(ly)?|user[- ]friendly|easy to use|intuitive|robust|scalable|secure|seamless|flexible|"
    r"efficient|modern|as soon as possible|asap|etc\.?|and so on|tbd|tbc|to be decided|some|many|several)\b",
    re.I,
)


def scan(name: str, text: str) -> list[RawFinding]:
    out: list[RawFinding] = []
    low = text.lower()
    ev = [{"type": "document", "source": name}]
    for key, (pat, label, sev) in SECTIONS.items():
        if not re.search(pat, low):
            out.append(
                RawFinding(
                    "requirements",
                    sev,
                    f"Missing: {label}",
                    f"The document does not describe {label.lower()}. Teams then make these decisions implicitly while "
                    "building, which causes rework and surprises late in delivery.",
                    f"Add a section on {label.lower()} with concrete, testable statements.",
                    f"req.missing.{key}",
                    ev,
                    "S",
                )
            )
    vague = [(m.group(0), text.count("\n", 0, m.start()) + 1) for m in VAGUE.finditer(text)]
    if vague:
        words = sorted({w.lower() for w, _ in vague})
        out.append(
            RawFinding(
                "requirements",
                "low" if len(vague) < 5 else "medium",
                "Ambiguous, untestable wording",
                f"{len(vague)} vague terms ({', '.join(words[:10])}) cannot be verified as done or not done.",
                "Replace each with a measurable statement, e.g. 'fast' → 'p95 page load under 2 s on 4G'.",
                "req.vague",
                [{"type": "document", "source": name, "line": ln, "snippet": w} for w, ln in vague[:25]],
                "S",
            )
        )
    return out
