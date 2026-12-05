"""AI-assisted review areas: requirements refinement, architecture and cloud design, features,
performance and cost. The model sees a bounded digest of the sources plus analyzer results and
must cite evidence; findings citing files that do not exist are dropped, and AI findings are
labelled with origin='ai' and a confidence no higher than 0.8."""

from __future__ import annotations

import json
import posixpath

from acf.config import Settings
from acf.domains.review.analyzers.base import RawFinding, Snapshot
from acf.domains.review.gateway import complete_json
from acf.domains.review.models import AREAS, SEVERITIES

BUDGET = 16_000
KEY_FILES = (
    "readme.md",
    "package.json",
    "pyproject.toml",
    "requirements.txt",
    "go.mod",
    "pom.xml",
    "dockerfile",
    "docker-compose.yml",
    "compose.yml",
    "serverless.yml",
    "main.tf",
    "app.py",
    "main.py",
    "server.js",
    "index.ts",
    "server.ts",
    "settings.py",
    "application.yml",
    "application.properties",
)

SYSTEM = """You are a principal product engineer and cloud architect reviewing a customer's product.
Return ONLY a JSON object:
{"summary": str (4-6 sentences, plain language, for a CTO),
 "product_understanding": str,
 "requirements_refined": [str] (rewritten, testable requirements; max 10),
 "target_architecture": {"cloud": str, "overview": str, "components": [{"name": str, "service": str, "why": str}], "migration_steps": [str]},
 "feature_suggestions": [{"title": str, "kind": "new"|"enhance", "why": str, "effort": "S"|"M"|"L"}],
 "findings": [{"area": one of AREAS, "severity": "critical"|"high"|"medium"|"low"|"info", "title": str, "description": str,
   "recommendation": str, "effort": "S"|"M"|"L", "confidence": number 0-1, "evidence_paths": [str]}]}
Rules: only claim what the provided material supports; cite file paths exactly as given; do not repeat
the analyzer findings listed; prefer fewer, high-value findings (max 15); name concrete managed services
for the target cloud; costs as relative guidance, never invented prices."""


def digest(
    snap: Snapshot | None,
    requirements: list[tuple[str, str]],
    profile: dict,
    prior: list[RawFinding],
    stage: str,
    cloud: str | None,
) -> str:
    parts = [
        f"Product stage: {stage}. Preferred cloud: {cloud or 'undecided'}.",
        "Profile: " + json.dumps(profile, default=str)[:1500],
    ]
    for name, text in requirements:
        parts.append(f"## Requirements document: {name}\n{text[:5000]}")
    if prior:
        parts.append(
            "Analyzer findings already reported: " + "; ".join(f"[{f.area}/{f.severity}] {f.title}" for f in prior[:40])
        )
    if snap:
        tree = sorted(snap.files)
        parts.append("## File tree (partial)\n" + "\n".join(tree[:250]))
        used = sum(len(p) for p in parts)
        for f in sorted(
            snap.text_files(), key=lambda f: (posixpath.basename(f.path).lower() not in KEY_FILES, f.path.count("/"))
        ):
            if posixpath.basename(f.path).lower() not in KEY_FILES:
                continue
            chunk = f"## {f.path}\n{(f.text or '')[:2500]}"
            if used + len(chunk) > BUDGET:
                break
            parts.append(chunk)
            used += len(chunk)
    return "\n\n".join(parts)[: BUDGET + 2000]


async def review(
    settings: Settings,
    snap: Snapshot | None,
    requirements: list[tuple[str, str]],
    profile: dict,
    prior: list[RawFinding],
    stage: str,
    cloud: str | None,
) -> tuple[list[RawFinding], dict, str]:
    data, model = await complete_json(
        settings,
        SYSTEM.replace("AREAS", "|".join(AREAS)),
        digest(snap, requirements, profile, prior, stage, cloud),
        max_tokens=3500,
    )
    known = set(snap.files) if snap else set()
    out = []
    for f in data.get("findings") or []:
        if not isinstance(f, dict) or f.get("area") not in AREAS:
            continue
        paths = [p for p in f.get("evidence_paths") or [] if isinstance(p, str) and p in known]
        if snap and f.get("evidence_paths") and not paths and not requirements:
            continue  # cited files that do not exist: drop as unsupported
        ev = [{"type": "code", "path": p} for p in paths] or [{"type": "ai_reasoning"}]
        out.append(
            RawFinding(
                f["area"],
                f.get("severity") if f.get("severity") in SEVERITIES else "info",
                str(f.get("title", ""))[:300] or "Untitled",
                str(f.get("description", "")),
                str(f.get("recommendation", "")),
                "ai." + str(f["area"]),
                ev,
                f.get("effort") if f.get("effort") in ("S", "M", "L") else None,
                "ai",
                min(0.8, float(f.get("confidence", 0.6) or 0.6)),
            )
        )
    for s in (data.get("feature_suggestions") or [])[:10]:
        if isinstance(s, dict) and s.get("title"):
            out.append(
                RawFinding(
                    "features",
                    "info",
                    ("New feature: " if s.get("kind") == "new" else "Enhance: ") + str(s["title"])[:250],
                    str(s.get("why", "")),
                    "Validate with users, then plan it in the roadmap.",
                    "ai.feature",
                    [{"type": "ai_reasoning"}],
                    s.get("effort") if s.get("effort") in ("S", "M", "L") else None,
                    "ai",
                    0.6,
                )
            )
    extra = {
        k: data.get(k) for k in ("summary", "product_understanding", "requirements_refined", "target_architecture")
    }
    return out, extra, model
