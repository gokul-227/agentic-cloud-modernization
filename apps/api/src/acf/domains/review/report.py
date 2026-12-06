"""Review report export: one complete, self-contained document per review (JSON, Markdown or HTML).

The report is built only from what the review stored: findings exactly as persisted (secrets were
already redacted by the analyzers, and nothing here re-reads source files), the stored profile and
coverage. AI-produced sections are labelled as such. All text from repositories, documents and AI
output is untrusted and is escaped in HTML; Mermaid diagrams are rendered client-side with
``securityLevel: strict`` and always fall back to their source as a code block.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
from datetime import UTC, datetime
from typing import Any

from acf.domains.review.cloud_map import CLOUD_LABEL, target_clouds
from acf.domains.review.models import AREAS, SEVERITIES
from acf.domains.review.postprocess import NEEDS_VERIFICATION

AREA_LABEL = {
    "requirements": "Requirements",
    "architecture": "Architecture",
    "cloud": "Cloud",
    "features": "Features",
    "bugs": "Bugs",
    "security": "Security",
    "code_quality": "Code quality",
    "performance": "Performance",
    "cost": "Cost",
}
SEV_RANK = {s: i for i, s in enumerate(SEVERITIES)}
DEP_ROLLUP = "dep.rollup"
REPORT_VERSION = 1


def _d(v: object) -> dict[str, Any]:
    return v if isinstance(v, dict) else {}


def _l(v: object) -> list[Any]:
    return v if isinstance(v, list) else []


def _iso(v: datetime | None) -> str | None:
    return v.isoformat() if v else None


def _finding(f: Any) -> dict[str, Any]:
    return {
        "id": str(f.id),
        "area": f.area,
        "severity": f.severity,
        "title": f.title,
        "description": f.description,
        "recommendation": f.recommendation,
        "rule_id": f.rule_id,
        "origin": f.origin,
        "confidence": f.confidence,
        "effort": f.effort,
        "status": f.status,
        "status_reason": f.status_reason,
        "evidence": list(f.evidence or []),  # as stored: analyzers redact secrets before persisting
    }


REQ_TITLE = {
    "requirements": "Refined requirements",
    "inferred_from_code": "Inferred product capabilities (inferred from code)",
}


def finding_counts(items: list[dict[str, Any]]) -> tuple[dict[str, int], dict[str, int]]:
    """Severity counts as the API computes them (reviews._counts_many): per-package dependency findings
    under a roll-up and AI claims awaiting verification are not severity-counted but reported separately."""
    has_rollup = any(f["rule_id"] == DEP_ROLLUP for f in items)
    counts: dict[str, int] = {}
    separate = {"dependencies_rollup": 0, "needs_verification": 0}
    for f in items:
        if any(isinstance(e, dict) and e.get("type") == NEEDS_VERIFICATION for e in f.get("evidence") or []):
            separate["needs_verification"] += 1
        elif has_rollup and f["rule_id"].startswith("dep.") and f["rule_id"] != DEP_ROLLUP:
            separate["dependencies_rollup"] += 1
        else:
            counts[f["severity"]] = counts.get(f["severity"], 0) + 1
    return counts, separate


_SEPARATE_LABEL = (
    ("dependencies_rollup", "grouped dependency advisories"),
    ("needs_verification", "unverified AI claims"),
)


def _separately(h: dict[str, Any]) -> str:
    sep = h.get("counted_separately") or {}
    parts = [f"{sep[k]} {label}" for k, label in _SEPARATE_LABEL if sep.get(k)]
    return f"; not counted: {', '.join(parts)}" if parts else ""


def build(review: Any, project: Any, findings: list[Any]) -> dict[str, Any]:
    """The structured report (also the JSON export)."""
    profile, coverage = _d(review.profile), _d(review.coverage)
    ai = _d(profile.get("ai"))
    targets = _d(profile.get("target_architectures"))
    items = sorted(
        (_finding(f) for f in findings), key=lambda f: (SEV_RANK.get(f["severity"], 9), f["area"], f["title"])
    )
    deps = [f for f in items if f["rule_id"].startswith("dep.") and f["rule_id"] != DEP_ROLLUP]
    rollup = next((f for f in items if f["rule_id"] == DEP_ROLLUP), None)
    main = [f for f in items if not (rollup and f["rule_id"].startswith("dep.") and f["rule_id"] != DEP_ROLLUP)]
    grouped: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for f in main:
        grouped.setdefault(f["area"], {}).setdefault(f["severity"], []).append(f)
    counts, counted_separately = finding_counts(items)
    per_cloud = {
        c: {
            "cloud": t.get("cloud", CLOUD_LABEL[c]),
            "platform": t.get("platform"),
            "rows": _l(t.get("rows")),
            "mermaid": t.get("mermaid"),
        }
        for c, t in target_clouds(targets).items()  # new {clouds: ...} shape and older reviews
    }
    narrative = _d(profile.get("architecture_narrative"))
    ai_cov = _d(coverage.get("ai"))
    return {
        "report_version": REPORT_VERSION,
        "generated_at": datetime.now(UTC).isoformat(),
        "header": {
            "project": getattr(project, "name", None),
            "review_id": str(review.id),
            "status": review.status,
            "created_at": _iso(review.created_at),
            "finished_at": _iso(review.finished_at),
            "product_stage": review.product_stage,
            "preferred_cloud": review.target_cloud or "undecided",
            "overall_score": review.overall_score,
            "scores": {a: _d(review.scores).get(a) for a in AREAS},
            "finding_counts": counts,
            "counted_separately": counted_separately,
        },
        "executive_summary": {
            "summary": review.summary,
            "product_understanding": ai.get("product_understanding"),
            "origin": "ai" if ai_cov.get("used") and review.summary else "none",
        },
        "refined_requirements": {
            "origin": "ai",
            "basis": ai.get("requirements_basis") or "requirements",
            "title": REQ_TITLE.get(str(ai.get("requirements_basis")), REQ_TITLE["requirements"]),
            "items": _l(ai.get("requirements_refined")),
        },
        "current_architecture": {
            "origin": "deterministic",
            "mermaid": targets.get("current_mermaid"),
            "components": _l(_d(profile.get("current_architecture")).get("nodes")),
            "tooling": _l(targets.get("tooling")),
        },
        "cloud_options": {
            "origin": "ai",
            "options": _d(ai.get("cloud_options")),
            "recommended_cloud": ai.get("recommended_cloud")
            or _d(profile.get("cloud_recommendation")).get("recommended"),
            "recommendation_reason": ai.get("recommendation_reason")
            or _d(profile.get("cloud_recommendation")).get("reason"),
            "deterministic": _d(profile.get("cloud_recommendation")) or None,
        },
        "target_architectures": {"origin": "deterministic", "clouds": per_cloud},
        "migration_plan": {
            "origin": "ai",
            "available": bool(narrative.get("phases")),
            "kind": narrative.get("kind") or "migration",
            "title": "Build plan" if narrative.get("kind") == "build_plan" else "Migration plan",
            "phases": _l(narrative.get("phases")),
            "risks": _l(narrative.get("risks")),
            "rationale": narrative.get("rationale"),
            "model": narrative.get("model"),
        },
        "findings": {
            "total": len(items),
            "by_area": {a: grouped[a] for a in AREAS if a in grouped}
            | {a: v for a, v in grouped.items() if a not in AREAS},
        },
        "dependencies": {
            "rollup": rollup,
            "packages": deps,
            "coverage": _d(coverage.get("dependencies")),
        },
        "suggestions": {"origin": "ai", "items": _l(profile.get("suggestions"))},
        "coverage": {
            "not_analysed": _l(coverage.get("not_analysed")),
            "files_analysed": coverage.get("files_analysed"),
            "excluded": coverage.get("excluded"),
            "dependencies": coverage.get("dependencies"),
            "cloud": coverage.get("cloud"),
            "ai": {k: v for k, v in ai_cov.items() if k in ("used", "model", "reason", "partial", "partial_reason")}
            | {
                "retries_pending": sorted(
                    k for k in ("cloud_retry", "narrative_retry", "review_retry") if _d(ai_cov.get(k)).get("pending")
                )
            },
            "limitations": _limitations(coverage),
        },
    }


def _limitations(coverage: dict[str, Any]) -> list[str]:
    out = [
        "Static review: code was read, not executed; reachability of vulnerable dependencies is not analysed.",
        "Secrets found in sources are redacted in evidence and never included in this report.",
    ]
    na = _l(coverage.get("not_analysed"))
    if na:
        out.append("Not analysed: " + ", ".join(AREA_LABEL.get(a, a) for a in na) + ".")
    ai = _d(coverage.get("ai"))
    if not ai.get("used"):
        out.append(f"AI review not used ({ai.get('reason') or 'unavailable'}); AI sections are empty.")
    elif ai.get("partial"):
        out.append(f"AI review partial: {ai.get('partial_reason') or 'some AI sections are missing'}.")
    else:
        out.append("AI-generated sections are labelled; AI findings may need verification.")
    deps = _d(coverage.get("dependencies"))
    if deps and not deps.get("checked", True):
        why = deps.get("reason") or deps.get("error") or "unavailable"
        out.append(f"Dependency vulnerabilities not checked ({why}).")
    cloud = _d(coverage.get("cloud"))
    if cloud and not cloud.get("checked"):
        out.append(f"Cloud account not scanned ({cloud.get('reason') or 'not connected'}).")
    return out


# ---------------------------------------------------------------- Markdown


def _md(v: object) -> str:
    """One-line Markdown-safe text (tables and headings)."""
    return str(v if v is not None else "").replace("\n", " ").replace("|", "\\|").strip()


def _ev_line(e: dict[str, Any]) -> str:
    t = e.get("type")
    if t in ("code", "document"):
        loc = str(e.get("path") or e.get("source") or "")
        if e.get("line"):
            loc += f":{e['line']}"
        snip = f" — `{_md(e['snippet'])[:200].replace('`', "'")}`" if e.get("snippet") else ""
        return f"{loc}{snip}"
    if t == "advisory":
        return f"advisory {e.get('id', '')} {e.get('url', '')}".strip()
    if t == "ai_reasoning":
        return "AI reasoning (no code location)"
    if t == "ai_context":
        return f"AI also noted: {_md(e.get('title'))}"
    if t == "needs_verification":
        return f"Needs verification: {_md(e.get('reason'))}"
    if t == "rollup":
        return f"{e.get('packages')} packages, {e.get('advisories')} advisories"
    return _md(json.dumps({k: v for k, v in e.items() if k != "type"}, default=str))[:200]


def _score(v: object) -> str:
    return "not analysed" if v is None else str(round(float(v)))  # type: ignore[arg-type]


def to_markdown(r: dict[str, Any]) -> str:
    h = r["header"]
    o: list[str] = [f"# Product review report — {_md(h['project'])}", ""]
    o += [
        f"- **Date:** {h['finished_at'] or h['created_at']}",
        f"- **Product stage:** {h['product_stage']}",
        f"- **Preferred cloud:** {h['preferred_cloud']}",
        f"- **Overall score:** {_score(h['overall_score'])}",
        f"- **Findings:** {sum(h['finding_counts'].values())} "
        + "("
        + ", ".join(f"{h['finding_counts'][s]} {s}" for s in SEVERITIES if s in h["finding_counts"])
        + _separately(h)
        + ")",
        "",
        "| Area | Score |",
        "| --- | --- |",
    ]
    o += [f"| {AREA_LABEL[a]} | {_score(v)} |" for a, v in h["scores"].items()]
    es = r["executive_summary"]
    o += ["", "## Executive summary", ""]
    o.append(("_AI-generated._ " if es["origin"] == "ai" else "") + (es["summary"] or "No summary available."))
    if es.get("product_understanding"):
        o += ["", f"**Product understanding (AI):** {es['product_understanding']}"]
    reqs = r["refined_requirements"]["items"]
    o += ["", f"## {r['refined_requirements']['title']} (AI)", ""]
    o += [f"{i}. {_md(x)}" for i, x in enumerate(reqs, 1)] or ["None produced."]
    ca = r["current_architecture"]
    o += ["", "## Current architecture", ""]
    if ca["mermaid"]:
        o += ["```mermaid", str(ca["mermaid"]), "```"]
    else:
        o.append("No architecture was extracted (no code sources).")
    if ca["tooling"]:
        o += ["", "Tooling (not migrated): " + ", ".join(_md(t) for t in ca["tooling"])]
    co = r["cloud_options"]
    o += ["", "## Cloud options (AI)", ""]
    if co["options"]:
        if co["recommended_cloud"]:
            rec = CLOUD_LABEL.get(co["recommended_cloud"], co["recommended_cloud"])
            o += [f"**Recommended:** {rec} — {co['recommendation_reason'] or ''}", ""]
        for key, opt in co["options"].items():
            opt = _d(opt)
            o += [f"### {_md(opt.get('cloud') or CLOUD_LABEL.get(key, key))}", "", str(opt.get("overview") or "")]
            comps = _l(opt.get("components"))
            if comps:
                o += ["", "| Component | Service | Why |", "| --- | --- | --- |"]
                o += [f"| {_md(c.get('name'))} | {_md(c.get('service'))} | {_md(c.get('why'))} |" for c in comps]
            for label, k in (("Strengths", "strengths"), ("Trade-offs", "trade_offs")):
                if _l(opt.get(k)):
                    o += ["", f"**{label}:**"] + [f"- {_md(x)}" for x in opt[k]]
            cost = _d(opt.get("relative_cost"))
            if cost.get("level"):
                o += ["", f"**Relative cost:** {cost['level']} — {_md(cost.get('reasoning'))}"]
            o.append("")
    else:
        o.append("Not available (AI cloud options were not produced).")
    o += ["", "## Target architecture per cloud", ""]
    clouds = r["target_architectures"]["clouds"]
    if not clouds:
        o.append("Not available (no architecture extracted).")
    for c in clouds.values():
        o += [f"### {_md(c['cloud'])}", ""]
        if c.get("platform"):
            o += [f"Platform: {_md(c['platform'])}", ""]
        o += ["| Component | Current | Target service | Strategy |", "| --- | --- | --- | --- |"]
        o += [
            f"| {_md(x.get('name'))} | {_md(x.get('current'))} | {_md(x.get('service'))} | {_md(x.get('strategy'))} |"
            for x in c["rows"]
        ]
        if c.get("mermaid"):
            o += ["", "```mermaid", str(c["mermaid"]), "```"]
        o.append("")
    mp = r["migration_plan"]
    o += ["", f"## {mp['title']} (AI-generated)", ""]
    if mp["available"]:
        if mp["rationale"]:
            o += [str(mp["rationale"]), ""]
        for i, p in enumerate(mp["phases"], 1):
            o.append(f"{i}. **{_md(p.get('name'))}**")
            o += [
                f"   - `{_md(c.get('id'))}` — {c.get('strategy')}: {_md(c.get('why'))}" for c in _l(p.get("components"))
            ]
        if mp["risks"]:
            o += ["", "**Risks:**"] + [f"- {_md(x)}" for x in mp["risks"]]
    else:
        o.append("Not available.")
    fs = r["findings"]
    o += ["", f"## Findings ({fs['total']})", ""]
    for area, by_sev in fs["by_area"].items():
        o += [f"### {AREA_LABEL.get(area, area)}", ""]
        for sev in SEVERITIES:
            for f in by_sev.get(sev, []):
                tags = [sev]
                if f["origin"] == "ai":
                    tags.append(f"AI {round(f['confidence'] * 100)}%")
                if f["status"] != "open":
                    tags.append(f["status"])
                o += [f"#### [{', '.join(tags)}] {_md(f['title'])}", "", f["description"], ""]
                o += [f"**How to fix:** {f['recommendation']}", ""]
                ev = [_ev_line(e) for e in f["evidence"] if isinstance(e, dict)]
                if ev:
                    o += ["Evidence:"] + [f"- {x}" for x in ev[:20]] + [""]
    dp = r["dependencies"]
    o += ["## Dependency roll-up", ""]
    if dp["rollup"]:
        o += [_md(dp["rollup"]["title"]), "", dp["rollup"]["description"], ""]
        o += ["| Package finding | Severity |", "| --- | --- |"]
        o += [f"| {_md(f['title'])} | {f['severity']} |" for f in dp["packages"]]
    else:
        o.append("No vulnerable dependencies reported.")
    sg = r["suggestions"]["items"]
    o += ["", "## Suggestions (AI, not counted in the score)", ""]
    o += [
        f"- **{_md(s.get('title'))}** ({s.get('kind')}, effort {s.get('effort') or '?'}): {_md(s.get('why'))}"
        for s in sg
    ]
    if not sg:
        o.append("None.")
    cv = r["coverage"]
    o += ["", "## Coverage and limitations", ""]
    o.append(f"- Files analysed: {cv['files_analysed'] or 0}")
    ai = cv["ai"]
    o.append(
        f"- AI: {'used' if ai.get('used') else 'not used'}"
        + (f" ({ai['model']})" if ai.get("model") else "")
        + (f" — {ai['reason']}" if ai.get("reason") else "")
        + (f"; retries pending: {', '.join(ai['retries_pending'])}" if ai.get("retries_pending") else "")
    )
    o += [f"- {x}" for x in cv["limitations"]]
    o += ["", f"_Generated {r['generated_at']} · review {h['review_id']}_", ""]
    return "\n".join(o)


# ---------------------------------------------------------------- HTML

MERMAID_SRC = "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs"
MERMAID_INIT = (
    f"import mermaid from '{MERMAID_SRC}';"
    "mermaid.initialize({startOnLoad:false,securityLevel:'strict',theme:'neutral'});"
    "mermaid.run({querySelector:'pre.mermaid'}).catch(()=>{});"
)
MERMAID_HASH = "sha256-" + base64.b64encode(hashlib.sha256(MERMAID_INIT.encode()).digest()).decode()


def csp(diagrams: bool) -> str:
    """Content-Security-Policy for the HTML report: no script except the pinned Mermaid loader."""
    script = f"'{MERMAID_HASH}' https://cdn.jsdelivr.net" if diagrams else "'none'"
    return (
        f"default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; "
        f"script-src {script}; connect-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    )


CSS = """
:root{--fg:#0f172a;--muted:#64748b;--line:#e2e8f0;--brand:#4f46e5}
*{box-sizing:border-box}body{font:14px/1.55 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:var(--fg);
max-width:960px;margin:0 auto;padding:32px 24px}h1{font-size:26px;margin:0 0 4px}h2{font-size:20px;margin:32px 0 8px;
border-bottom:2px solid var(--line);padding-bottom:4px}h3{font-size:16px;margin:20px 0 6px}h4{font-size:14px;margin:0}
.muted{color:var(--muted)}table{border-collapse:collapse;width:100%;margin:8px 0}th,td{border:1px solid var(--line);
padding:4px 8px;text-align:left;vertical-align:top}th{background:#f8fafc}.tag{display:inline-block;font-size:11px;
padding:1px 6px;border-radius:4px;background:#eef2ff;color:#3730a3;margin-right:4px;text-transform:uppercase}
.sev-critical,.sev-high{background:#fee2e2;color:#991b1b}.sev-medium{background:#fef3c7;color:#92400e}
.sev-low{background:#f1f5f9;color:#334155}.ai{background:#ede9fe;color:#5b21b6}
.finding{border:1px solid var(--line);border-radius:6px;padding:10px 12px;margin:8px 0;break-inside:avoid}
.fix{background:#ecfdf5;border-left:3px solid #10b981;padding:6px 10px;margin:6px 0}
pre{background:#f8fafc;border:1px solid var(--line);padding:8px;overflow-x:auto;white-space:pre-wrap;font-size:12px}
code{font-size:12px}.score{font-size:40px;font-weight:700}.grid{display:flex;gap:24px;align-items:center}
@media print{body{padding:0;max-width:none}h2{break-after:avoid}.noprint{display:none}a{color:inherit}}
"""


def _e(v: object) -> str:
    return html.escape(str(v if v is not None else ""))


def _ev_html(e: dict[str, Any]) -> str:
    t = e.get("type")
    if t in ("code", "document"):
        loc = _e(e.get("path") or e.get("source") or "") + (f":{_e(e['line'])}" if e.get("line") else "")
        snip = f" <code>{_e(str(e['snippet'])[:200])}</code>" if e.get("snippet") else ""
        return f"<li><code>{loc}</code>{snip}</li>"
    return f"<li>{_e(_ev_line(e))}</li>"


def _ai(label: str = "AI-generated") -> str:
    return f'<span class="tag ai">{_e(label)}</span>'


def _mermaid(src: object) -> str:
    return f'<pre class="mermaid">{_e(src)}</pre>' if src else ""


def to_html(r: dict[str, Any], diagrams: bool = True) -> str:
    h = r["header"]
    b: list[str] = []
    b.append(f"<h1>Product review report — {_e(h['project'])}</h1>")
    b.append(
        f'<p class="muted">{_e(h["finished_at"] or h["created_at"])} · stage: {_e(h["product_stage"])} · '
        f"preferred cloud: {_e(h['preferred_cloud'])} · review {_e(h['review_id'])}</p>"
    )
    counts = ", ".join(f"{h['finding_counts'][s]} {s}" for s in SEVERITIES if s in h["finding_counts"])
    b.append(
        f'<div class="grid"><div><div class="score">{_e(_score(h["overall_score"]))}</div>'
        f'<div class="muted">overall score</div></div><div>{sum(h["finding_counts"].values())} findings'
        f"{f' ({_e(counts + _separately(h))})' if counts else ''}</div></div>"
    )
    b.append("<table><tr><th>Area</th><th>Score</th></tr>")
    b += [f"<tr><td>{_e(AREA_LABEL[a])}</td><td>{_e(_score(v))}</td></tr>" for a, v in h["scores"].items()]
    b.append("</table>")
    es = r["executive_summary"]
    b.append(f"<h2>Executive summary {_ai() if es['origin'] == 'ai' else ''}</h2>")
    b.append(f"<p>{_e(es['summary'] or 'No summary available.')}</p>")
    if es.get("product_understanding"):
        b.append(f"<p><strong>Product understanding:</strong> {_e(es['product_understanding'])}</p>")
    reqs = r["refined_requirements"]["items"]
    b.append(f"<h2>{_e(r['refined_requirements']['title'])} {_ai()}</h2>")
    b.append("<ol>" + "".join(f"<li>{_e(x)}</li>" for x in reqs) + "</ol>" if reqs else "<p>None produced.</p>")
    ca = r["current_architecture"]
    b.append("<h2>Current architecture</h2>")
    b.append(_mermaid(ca["mermaid"]) or "<p>No architecture was extracted (no code sources).</p>")
    if ca["tooling"]:
        b.append(f"<p class='muted'>Tooling (not migrated): {_e(', '.join(map(str, ca['tooling'])))}</p>")
    co = r["cloud_options"]
    b.append(f"<h2>Cloud options {_ai()}</h2>")
    if co["options"]:
        if co["recommended_cloud"]:
            rec = CLOUD_LABEL.get(co["recommended_cloud"], co["recommended_cloud"])
            b.append(f"<p><strong>Recommended: {_e(rec)}</strong> — {_e(co['recommendation_reason'])}</p>")
        for key, opt in co["options"].items():
            opt = _d(opt)
            b.append(f"<h3>{_e(opt.get('cloud') or CLOUD_LABEL.get(key, key))}</h3><p>{_e(opt.get('overview'))}</p>")
            comps = _l(opt.get("components"))
            if comps:
                b.append("<table><tr><th>Component</th><th>Service</th><th>Why</th></tr>")
                b += [
                    f"<tr><td>{_e(c.get('name'))}</td><td>{_e(c.get('service'))}</td><td>{_e(c.get('why'))}</td></tr>"
                    for c in comps
                ]
                b.append("</table>")
            for label, k in (("Strengths", "strengths"), ("Trade-offs", "trade_offs")):
                if _l(opt.get(k)):
                    b.append(f"<p><strong>{label}:</strong></p><ul>{''.join(f'<li>{_e(x)}</li>' for x in opt[k])}</ul>")
            cost = _d(opt.get("relative_cost"))
            if cost.get("level"):
                b.append(f"<p><strong>Relative cost:</strong> {_e(cost['level'])} — {_e(cost.get('reasoning'))}</p>")
    else:
        b.append("<p>Not available (AI cloud options were not produced).</p>")
    b.append("<h2>Target architecture per cloud</h2>")
    clouds = r["target_architectures"]["clouds"]
    if not clouds:
        b.append("<p>Not available (no architecture extracted).</p>")
    for c in clouds.values():
        b.append(f"<h3>{_e(c['cloud'])}</h3>")
        if c.get("platform"):
            b.append(f"<p class='muted'>Platform: {_e(c['platform'])}</p>")
        b.append("<table><tr><th>Component</th><th>Current</th><th>Target service</th><th>Strategy</th></tr>")
        b += [
            f"<tr><td>{_e(x.get('name'))}</td><td>{_e(x.get('current'))}</td><td>{_e(x.get('service'))}</td>"
            f"<td>{_e(x.get('strategy'))}</td></tr>"
            for x in c["rows"]
        ]
        b.append("</table>" + _mermaid(c.get("mermaid")))
    mp = r["migration_plan"]
    b.append(f"<h2>{_e(mp['title'])} {_ai()}</h2>")
    if mp["available"]:
        if mp["rationale"]:
            b.append(f"<p>{_e(mp['rationale'])}</p>")
        b.append("<ol>")
        for p in mp["phases"]:
            items = "".join(
                f"<li><code>{_e(c.get('id'))}</code> — {_e(c.get('strategy'))}: {_e(c.get('why'))}</li>"
                for c in _l(p.get("components"))
            )
            b.append(f"<li><strong>{_e(p.get('name'))}</strong><ul>{items}</ul></li>")
        b.append("</ol>")
        if mp["risks"]:
            b.append(f"<p><strong>Risks:</strong></p><ul>{''.join(f'<li>{_e(x)}</li>' for x in mp['risks'])}</ul>")
    else:
        b.append("<p>Not available.</p>")
    fs = r["findings"]
    b.append(f"<h2>Findings ({fs['total']})</h2>")
    for area, by_sev in fs["by_area"].items():
        b.append(f"<h3>{_e(AREA_LABEL.get(area, area))}</h3>")
        for sev in SEVERITIES:
            for f in by_sev.get(sev, []):
                tags = f'<span class="tag sev-{_e(sev)}">{_e(sev)}</span>'
                if f["origin"] == "ai":
                    tags += _ai(f"AI {round(f['confidence'] * 100)}%")
                if f["status"] != "open":
                    tags += f'<span class="tag">{_e(f["status"])}</span>'
                ev = [_ev_html(e) for e in f["evidence"] if isinstance(e, dict)][:20]
                b.append(
                    f'<div class="finding"><h4>{tags} {_e(f["title"])}</h4><p>{_e(f["description"])}</p>'
                    f'<div class="fix"><strong>How to fix:</strong> {_e(f["recommendation"])}</div>'
                    + (f"<p class='muted'>Evidence:</p><ul>{''.join(ev)}</ul>" if ev else "")
                    + "</div>"
                )
    dp = r["dependencies"]
    b.append("<h2>Dependency roll-up</h2>")
    if dp["rollup"]:
        b.append(f"<p><strong>{_e(dp['rollup']['title'])}</strong></p><p>{_e(dp['rollup']['description'])}</p>")
        b.append("<table><tr><th>Package finding</th><th>Severity</th></tr>")
        b += [f"<tr><td>{_e(f['title'])}</td><td>{_e(f['severity'])}</td></tr>" for f in dp["packages"]]
        b.append("</table>")
    else:
        b.append("<p>No vulnerable dependencies reported.</p>")
    sg = r["suggestions"]["items"]
    b.append(f"<h2>Suggestions {_ai('AI · not scored')}</h2>")
    b.append(
        "<ul>"
        + "".join(
            f"<li><strong>{_e(s.get('title'))}</strong> ({_e(s.get('kind'))}, effort {_e(s.get('effort') or '?')}): "
            f"{_e(s.get('why'))}</li>"
            for s in sg
        )
        + "</ul>"
        if sg
        else "<p>None.</p>"
    )
    cv, ai = r["coverage"], r["coverage"]["ai"]
    b.append("<h2>Coverage and limitations</h2><ul>")
    b.append(f"<li>Files analysed: {_e(cv['files_analysed'] or 0)}</li>")
    b.append(
        f"<li>AI: {'used' if ai.get('used') else 'not used'}"
        + (f" ({_e(ai['model'])})" if ai.get("model") else "")
        + (f" — {_e(ai['reason'])}" if ai.get("reason") else "")
        + (f"; retries pending: {_e(', '.join(ai['retries_pending']))}" if ai.get("retries_pending") else "")
        + "</li>"
    )
    b += [f"<li>{_e(x)}</li>" for x in cv["limitations"]]
    b.append(f"</ul><p class='muted'>Generated {_e(r['generated_at'])}</p>")
    script = f'<script type="module">{MERMAID_INIT}</script>' if diagrams else ""
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">'
        f"<title>Review report — {_e(h['project'])}</title><style>{CSS}</style></head><body>"
        + "\n".join(b)
        + script
        + "</body></html>"
    )
