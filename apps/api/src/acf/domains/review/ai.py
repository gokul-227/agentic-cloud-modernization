"""AI-assisted review areas: requirements refinement, architecture and cloud design, features,
performance and cost. The model sees a bounded digest of the sources plus analyzer results and
must cite evidence; findings citing files that do not exist are dropped, and AI findings are
labelled with origin='ai' and a confidence no higher than 0.8."""

from __future__ import annotations

import json
import posixpath
import re

from acf.config import Settings
from acf.domains.review import cloud_reco
from acf.domains.review.analyzers import requirements as req_analyzer
from acf.domains.review.analyzers.base import RawFinding, Snapshot
from acf.domains.review.cloud_map import CLOUD_LABEL, CLOUDS, graph_digest, mapping_digest, target_clouds
from acf.domains.review.gateway import NoModelAvailable, complete_json
from acf.domains.review.models import AREAS, SEVERITIES
from acf.domains.review.postprocess import (
    build_facts,
    enforce_target_cloud,
    facts_digest,
    ground_requirements,
    guard_cloud_options,
    guard_service_claims,
    neutralise_cloud_subset,
    new_drop_log,
    requirements_only_findings,
    scrub_text,
    validate_against_facts,
    verify_ai_claims,
)

# Groq's free tier allows roughly 8k tokens per minute for large models, so the review is split in
# two calls with compact inputs: findings/summary first, then the three-cloud options.
BUDGET = 12_000
# A rate-limited (or invalid-output) AI call is not waited on inline: the review finishes as partial
# and the engine retries in the background after these delays (seconds), then gives up. Groq's token
# window is one minute, so the first retry comes after a little more than that.
CLOUD_RETRY_DELAYS: tuple[float, ...] = (75.0, 240.0, 600.0)
# The architecture narrative (third call) and the summary/findings call use the same backoff.
NARRATIVE_RETRY_DELAYS: tuple[float, ...] = CLOUD_RETRY_DELAYS
REVIEW_RETRY_DELAYS: tuple[float, ...] = CLOUD_RETRY_DELAYS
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
 "requirements_refined": [str] (REQ_SHAPE; max 10),
 "feature_suggestions": [{"title": str, "kind": "new"|"enhance", "why": str, "effort": "S"|"M"|"L"}],
 "findings": [{"area": one of AREAS, "severity": "critical"|"high"|"medium"|"low"|"info", "title": str, "description": str,
   "recommendation": str, "effort": "S"|"M"|"L", "confidence": number 0-1, "evidence": [{"path": str, "line": int}]}]}
Rules: only claim what the provided material supports; cite file paths exactly as given; do not repeat
the analyzer findings listed; a finding about a specific code defect (injection, SSRF, XSS, hard-coded secret, ...)
MUST cite the exact file path and 1-based line that shows it, otherwise it is discarded as unverified; the customer currently uses ONLY the clouds in the profile's clouds_detected
(none if empty) — never claim they use, deploy to or depend on any other cloud; the "Ground truth" line lists
what the analyzers detected deterministically (IaC tools, containers, serverless, CI, tests, observability,
datastores, auth): NEVER claim something listed as present is missing (e.g. no "No infrastructure as code" or
"beyond CloudFormation" when IaC exists, no "No CI" when CI exists), and do not suggest containers for a
serverless workload unless the material shows a need; prefer fewer, high-value findings (max 15); costs as relative guidance, never invented prices.
REQ_RULES never assert that
a cloud service holds a compliance certification (PCI DSS, HIPAA, SOC 2, ISO 27001, ...) — say "verify that X is
in scope for Y" instead."""

CLOUD_SYSTEM = """You are a principal cloud architect. Propose a target architecture for the product on ALL
THREE clouds (AWS, Azure, Google Cloud), even if the customer uses none of them today.
Return ONLY a JSON object:
{"cloud_options": {"aws": OPTION, "azure": OPTION, "gcp": OPTION},
 "recommended_cloud": "aws"|"azure"|"gcp",
 "recommendation_reason": str (2-4 sentences),
 "override_justification": str (only when recommended_cloud differs from the deterministic recommendation)}
OPTION = {"overview": str (2-3 sentences), "components": [{"name": str, "service": str, "why": str}] (max 8),
 "migration_steps": [str] (max 6), "strengths": [str] (max 4), "trade_offs": [str] (max 4),
 "relative_cost": {"level": "lower"|"similar"|"higher", "reasoning": str}}
Rules: use the deterministic service mapping as the starting point and name concrete managed services;
relative_cost compares this cloud with the other two for THIS workload; the customer currently uses only
the clouds listed in clouds_detected (none if empty) — never claim otherwise; NEVER state prices, currency
amounts or percentages of savings; only claim what the provided material supports. If the customer has a
preferred cloud, still fill all three options. A deterministic recommendation ranks the clouds from
evidence signals with ids in [brackets]: recommended_cloud MUST equal its pick unless override_justification
cites at least one signal id (e.g. [stack.dotnet]) of the cloud you pick and explains why it outweighs the
ranking; if the customer is already invested in a cloud, keep it unless the evidence is strong. When the
deterministic recommendation is "undecided" (low confidence), set recommended_cloud to null and say in
recommendation_reason that the evidence does not favour one cloud and any of the three fits, so the choice
depends on team skills and commercial agreements; never present a single cloud as clearly best then, and
never name a subset of the clouds ("AWS or GCP") as the target: describe the target as provider-neutral
service categories (the capabilities in the deterministic service mapping) that each map to a managed
service on all three clouds. Relative
cost levels are also computed deterministically from pricing models: use the given level per cloud and explain
its drivers; do not invent different levels and never compare two clouds in a way that contradicts their
levels (e.g. "higher than AWS" when AWS is higher)."""

# requirements_refined depends on whether a requirements source exists: without one it lists product
# capabilities inferred from the code only (never invented NFRs, compliance, budgets or regions).
REQ_SHAPE = {True: "rewritten, testable requirements", False: "inferred product capabilities, from code evidence only"}
REQ_RULES = {
    True: """requirements_refined MUST keep every listed non-functional requirement with its exact numbers (availability,
latency, burst, RPO/RTO, residency, compliance, retention, budget, scale); for requirements-only input also
consider the listed engineering considerations (queues for bursty jobs, idempotent webhooks, tax/FX sources,
PDF generation, email deliverability, audit trail) and raise the important ones as findings; engineering
to-dos belong in findings or feature_suggestions, not in requirements_refined; for requirements-only input
there is no code yet, so never report missing IaC, CI, tests, Docker or observability as findings (they are
part of the build plan: put them in feature_suggestions); if the requirements scope card handling to a hosted
provider (e.g. PCI DSS SAQ A via Stripe Checkout) treat PCI scope as low risk;""",
    False: """there is NO requirements document: requirements_refined lists the product capabilities observed in the
code (routes, data models, UI pages, jobs listed under "Code evidence for product capabilities"), each phrased
as "Users can ..." or "The system ..."; NEVER invent non-functional targets (availability %, latency, RPO/RTO,
concurrent users, budgets, regions, data residency, compliance frameworks such as PCI DSS or GDPR) that the
code does not state; engineering to-dos (add CI, implement tests, upgrade dependencies, add IaC) belong in
findings or feature_suggestions, never in requirements_refined;""",
}
REQUIREMENTS_BASIS = {True: "requirements", False: "inferred_from_code"}


def system_prompt(has_requirements: bool) -> str:
    return (
        SYSTEM.replace("AREAS", "|".join(AREAS))
        .replace("REQ_SHAPE", REQ_SHAPE[has_requirements])
        .replace("REQ_RULES", REQ_RULES[has_requirements])
    )


# Paths that show what the product does: routes/controllers, data models, UI pages and jobs.
_CAPABILITY_PATH = re.compile(
    r"(^|/)(routes?|controllers?|views?|api|pages|app|handlers?|endpoints?|resources|models?|entities|domain|"
    r"schema|migrations|jobs|workers|tasks|graphql)(/|\.)|(^|/)(page|route|views|models|urls|schema)\.\w+$|"
    r"schema\.prisma$|controller\.\w+$",
    re.I,
)
_CONFIG_PATH = re.compile(
    r"(^|/)(application[\w-]*\.(ya?ml|properties)|settings[\w-]*\.py|appsettings[\w.-]*\.json|\.env\.example|"
    r"(docker-)?compose[\w.-]*\.ya?ml|[\w-]+\.tf|values[\w-]*\.ya?ml|serverless\.ya?ml|config/[\w/.-]+\.(ya?ml|json|rb))$",
    re.I,
)


def capability_paths(snap: Snapshot | None, limit: int = 60) -> list[str]:
    """File paths that evidence product capabilities (routes, models, pages, jobs), tests excluded."""
    if snap is None:
        return []
    return [p for p in sorted(snap.files) if _CAPABILITY_PATH.search(p) and "test" not in p.lower()][:limit]


def grounding_evidence(snap: Snapshot | None, requirements: list[tuple[str, str]], limit: int = 200_000) -> str:
    """Text that may support specific requirement claims: requirement sources plus configuration files."""
    parts = [t for _, t in requirements]
    if snap is not None:
        parts += [f.text or "" for f in snap.text_files() if _CONFIG_PATH.search(f.path)]
    return "\n".join(parts)[:limit]


LEVELS = ("lower", "similar", "higher")
# Deterministic ranking and cost levels travel inside the cloud digest (the background retry rebuilds
# the digest from the stored profile), so validation can enforce them without extra state.
DET_MARK = "Deterministic decision data (JSON): "
_SIG_ID = re.compile(r"\[([a-z_]+\.[a-z0-9_]+)\]")
_MONEY = re.compile(r"[$€£¥]\s?\d|\d[\d,.]*\s?(?:usd|eur|gbp|dollars?|euros?)\b|\d+(?:\.\d+)?\s?%", re.I)


class InvalidCloudOptions(ValueError):
    pass


def _clean(text: object, limit: int = 600) -> str:
    """Drop sentences that state prices or savings figures (never invented prices)."""
    s = str(text or "").strip()
    if _MONEY.search(s):
        s = " ".join(p for p in re.split(r"(?<=[.!?])\s+", s) if not _MONEY.search(p))
    return s[:limit]


def _strs(v: object, n: int) -> list[str]:
    return [c for c in (_clean(x, 400) for x in (v if isinstance(v, list) else [])[:n]) if c]


def det_payload(reco: object) -> dict | None:
    """Compact deterministic data (pick, signal ids per cloud, cost levels) from profile.cloud_recommendation."""
    if not isinstance(reco, dict) or (reco.get("recommended") not in CLOUDS and not reco.get("undecided")):
        return None
    signals = {
        str(s.get("id")): str(s.get("cloud"))
        for r in reco.get("ranked") or []
        if isinstance(r, dict)
        for s in r.get("signals") or []
        if isinstance(s, dict)
    }
    costs = reco.get("relative_cost") if isinstance(reco.get("relative_cost"), dict) else {}
    return {
        "recommended": reco["recommended"] if reco.get("recommended") in CLOUDS else None,
        "undecided": bool(reco.get("undecided")),
        "leading": reco.get("leading") if reco.get("leading") in CLOUDS else None,
        "invested": [c for c in reco.get("invested") or [] if c in CLOUDS],
        "confidence": reco.get("confidence"),
        "reason": str(reco.get("reason") or "")[:600],
        "signals": signals,
        "costs": {
            c: {"level": v.get("level"), "reasoning": str(v.get("reasoning") or "")[:900]}
            for c, v in costs.items()
            if c in CLOUDS and isinstance(v, dict) and v.get("level") in LEVELS
        },
    }


def parse_det(digest_text: str) -> dict | None:
    i = digest_text.rfind(DET_MARK)
    if i < 0:
        return None
    try:
        out = json.loads(digest_text[i + len(DET_MARK) :].strip().splitlines()[0])
    except (ValueError, IndexError):
        return None
    ok = isinstance(out, dict) and (out.get("recommended") in CLOUDS or out.get("undecided") is True)
    return out if ok else None


def _apply_det(out: dict, data: dict, det: dict) -> dict:
    """Enforce the deterministic pick (unless a justified override) and the deterministic cost levels."""
    rec = out["recommended_cloud"]
    det_rec = det["recommended"]
    signals = det.get("signals") if isinstance(det.get("signals"), dict) else {}
    out["deterministic_recommendation"] = det_rec
    out["confidence"] = det.get("confidence")
    if det.get("undecided"):
        # Low confidence and no preference: no single pick, and the reason must say so.
        out["recommended_cloud"] = None
        out["undecided"] = True
        out["recommendation_reason"] = str(det.get("reason") or "")
        out["recommendation_source"] = "deterministic"
    elif rec != det_rec:
        why = _clean(data.get("override_justification"), 600)
        cited = [s for s in _SIG_ID.findall(why) if signals.get(s) == rec]
        invested = det.get("invested") or []
        keeps_investment = det_rec in invested and rec not in invested
        if cited and not keeps_investment:
            out["recommendation_source"] = "ai_override"
            out["override_justification"] = why
        else:
            out["recommended_cloud"] = det_rec
            out["recommendation_reason"] = str(det.get("reason") or "") or out["recommendation_reason"]
            out["recommendation_source"] = "deterministic"
            out["override_rejected"] = (
                f"AI suggested {CLOUD_LABEL[rec]} without citing evidence signals"
                if not cited
                else f"AI suggested {CLOUD_LABEL[rec]} but the product is already invested in {CLOUD_LABEL[det_rec]}"
            )
    else:
        out["recommendation_source"] = "deterministic+ai"
    for c, cost in (det.get("costs") or {}).items():
        opt = out["cloud_options"].get(c)
        if opt is None or not isinstance(cost, dict) or cost.get("level") not in LEVELS:
            continue
        ai_cost = opt.get("relative_cost") or {}
        ai_note = ai_cost.get("reasoning") if ai_cost.get("level") == cost["level"] else ""
        if ai_note and not cost_note_consistent(c, str(ai_note), det):
            ai_note = ""
        opt["relative_cost"] = {
            "level": cost["level"],
            "reasoning": _clean(cost.get("reasoning"), 900),
            "source": "deterministic",
            **({"ai_note": ai_note} if ai_note else {}),
        }
    return out


_RANK = {"lower": 0, "similar": 1, "higher": 2}
_CLOUD_NAMES = (
    ("aws", r"aws|amazon|eks|ecs|fargate|lambda"),
    ("azure", r"azure|aks|microsoft"),
    ("gcp", r"gcp|google(?: cloud)?|gke|cloud run"),
)
_CMP = re.compile(
    r"\b(higher|lower|cheaper|costlier|more expensive|less expensive|comparable|similar|on par)\b"
    r"[^.;]{0,60}?\b(?:than|to|with)\s+(?:those of\s+|that of\s+)?(?:the\s+)?([A-Za-z][\w ]{1,20})",
    re.I,
)
_INVEST_CLAIM = re.compile(r"\b(existing|current|already)\b[^.;]{0,30}\b(investment|footprint|usage|on)\b", re.I)


def cost_note_consistent(cloud: str, note: str, det: dict) -> bool:
    """False when an AI cost note contradicts the deterministic levels: a comparison with another cloud
    whose level orders the other way (e.g. "higher than AWS" while AWS is higher), or an existing-investment
    claim for a cloud the customer is not on."""
    costs = det.get("costs") or {}
    mine = (costs.get(cloud) or {}).get("level")
    if mine not in _RANK:
        return True
    for m in _CMP.finditer(note):
        word, target = m.group(1).lower(), m.group(2).lower()
        other = next((c for c, rx in _CLOUD_NAMES if c != cloud and re.match(rf"(?:{rx})\b", target)), None)
        theirs = (costs.get(other) or {}).get("level") if other else None
        if theirs not in _RANK:
            continue
        want = {"higher": 1, "costlier": 1, "more expensive": 1, "lower": -1, "cheaper": -1, "less expensive": -1}
        diff = _RANK[mine] - _RANK[theirs]
        sign = want.get(word, 0)
        if (sign == 0 and diff != 0) or (sign != 0 and (diff == 0 or (diff > 0) != (sign > 0))):
            return False
    if _INVEST_CLAIM.search(note) and cloud not in (det.get("invested") or []):
        named = [c for c, rx in _CLOUD_NAMES if re.search(rf"\b(?:{rx})\b", note, re.I)]
        if cloud in named or not named:
            return False
    return True


def validate_cloud_options(data: dict, preferred: str | None, det: dict | None = None) -> dict:
    """Normalise the model's cloud-options output. Raises InvalidCloudOptions if unusable. ``det`` (the
    deterministic ranking and cost levels) overrides an unjustified pick and the cost levels."""
    raw = data.get("cloud_options")
    if not isinstance(raw, dict):
        raise InvalidCloudOptions("cloud_options missing")
    options: dict[str, dict] = {}
    for c in CLOUDS:
        o = raw.get(c)
        if not isinstance(o, dict) or not str(o.get("overview") or "").strip():
            raise InvalidCloudOptions(f"option for {c} missing")
        comps = [
            {
                "name": _clean(x.get("name"), 120),
                "service": _clean(x.get("service"), 160),
                "why": _clean(x.get("why"), 400),
            }
            for x in (o.get("components") if isinstance(o.get("components"), list) else [])[:8]
            if isinstance(x, dict) and x.get("name") and x.get("service")
        ]
        rc = o.get("relative_cost")
        level, reasoning = (rc.get("level"), rc.get("reasoning")) if isinstance(rc, dict) else (rc, "")
        level = str(level or "").lower()
        options[c] = {
            "cloud": CLOUD_LABEL[c],
            "overview": _clean(o.get("overview")),
            "components": comps,
            "migration_steps": _strs(o.get("migration_steps"), 6),
            "strengths": _strs(o.get("strengths"), 4),
            "trade_offs": _strs(o.get("trade_offs"), 4),
            "relative_cost": {"level": level if level in LEVELS else None, "reasoning": _clean(reasoning, 400)},
        }
    rec = str(data.get("recommended_cloud") or "").lower()
    if rec not in CLOUDS:
        if det is not None:
            rec = det["recommended"] or det.get("leading") or "aws"
        elif preferred in CLOUDS:
            rec = preferred
        else:
            raise InvalidCloudOptions("recommended_cloud missing")
    out: dict = {
        "cloud_options": options,
        "recommended_cloud": rec,
        "recommendation_reason": _clean(data.get("recommendation_reason")),
    }
    if det is not None:
        out = _apply_det(out, data, det)
    # Backward compatibility for older report views: the option for the recommended cloud, or a
    # cloud-neutral target when the recommendation is undecided (the AI never picks the cloud then).
    return enforce_target_cloud(out)


def cloud_digest(
    profile: dict,
    mapping: list[dict[str, object]],
    requirements: list[tuple[str, str]],
    summary: str | None,
    prior: list[RawFinding],
    stage: str,
    cloud: str | None,
) -> str:
    keep = (
        "languages",
        "frameworks",
        "clouds_detected",
        "datastores",
        "has_docker",
        "has_kubernetes",
        "has_ci",
        "has_iac",
    )
    reco = profile.get("cloud_recommendation")
    parts = [
        f"Product stage: {stage}. Customer's preferred cloud: {cloud or 'undecided'}.",
        "Stack: " + json.dumps({k: profile.get(k) for k in keep if k in profile}, default=str)[:800],
        "Deterministic service mapping:\n" + mapping_digest(mapping),
    ]
    if isinstance(reco, dict):
        parts.append(cloud_reco.digest(reco)[:1500])
        costs = reco.get("relative_cost") if isinstance(reco.get("relative_cost"), dict) else {}
        if costs:
            parts.append(
                "Deterministic relative cost: "
                + "; ".join(f"{c}={costs[c].get('level')}" for c in CLOUDS if isinstance(costs.get(c), dict))
            )
    if summary:
        parts.append("Review summary: " + str(summary)[:1200])
    for name, text in requirements[:2]:
        parts.append(f"Requirements ({name}): {text[:1200]}")
    rel = [f for f in prior if f.area in ("architecture", "cloud", "cost", "performance")][:15]
    if rel:
        parts.append("Relevant findings: " + "; ".join(f"[{f.severity}] {f.title}" for f in rel))
    text = "\n\n".join(parts)[:6000]
    det = det_payload(reco)
    return text + ("\n\n" + DET_MARK + json.dumps(det, separators=(",", ":"), sort_keys=True) if det else "")


ARCH_SYSTEM = """You are a principal cloud architect planning a migration of the customer's CURRENT
architecture (given as a component graph: id | kind | tech, then edges) to managed cloud services.
Return ONLY a JSON object:
{"phases": [{"name": str, "components": [{"id": component id from the graph, "strategy":
"rehost"|"replatform"|"refactor"|"retain"|"retire", "why": str (1 sentence)}]}] (2-4 phases, in order),
 "risks": [str] (max 5), "rationale": str (2-4 sentences)}
Rules: use ONLY component ids that appear in the graph; never state prices, currency amounts or
percentages; data stores usually move before or with the services that use them. Strategy vocabulary:
rehost = the same component lifted-and-shifted onto VMs or containers; replatform = moved onto a managed
service (e.g. a self-run database to RDS / Cloud SQL / Azure Database is replatform, not rehost)."""
BUILD_SYSTEM = """You are a principal cloud architect planning how to BUILD a new product on managed cloud
services. There is no existing code: the PROPOSED architecture (derived from the requirements) is given as a
component graph: id | kind | tech, then edges.
Return ONLY a JSON object:
{"phases": [{"name": str, "components": [{"id": component id from the graph, "strategy": "build",
"why": str (1 sentence)}]}] (2-4 phases, in build order, e.g. foundations, core flows, scale and hardening),
 "risks": [str] (max 5), "rationale": str (2-4 sentences)}
Rules: use ONLY component ids that appear in the graph; never state prices, currency amounts or
percentages; build data stores and identity before the services that use them."""
STRATEGIES = ("rehost", "replatform", "refactor", "retain", "retire", "build")


class InvalidNarrative(ValueError):
    pass


_STRATEGY_SYNONYMS = {
    "rehost": "rehost",
    "liftandshift": "rehost",
    "lift": "rehost",
    "replatform": "replatform",
    "liftandreshape": "replatform",
    "liftandoptimize": "replatform",
    "liftandoptimise": "replatform",
    "migratetomanaged": "replatform",
    "managed": "replatform",
    "refactor": "refactor",
    "rearchitect": "refactor",
    "rebuild": "refactor",
    "rewrite": "refactor",
    "retain": "retain",
    "keep": "retain",
    "revisit": "retain",
    "retire": "retire",
    "decommission": "retire",
    "remove": "retire",
    "build": "build",
    "new": "build",
    "greenfield": "build",
}
# "why" text that shows the component lands on a managed service (so it is a replatform, not a rehost) ...
_MANAGED = re.compile(
    r"\b(managed|rds|aurora|cloud sql|alloydb|azure (database|sql|cache)|sql database|cosmos|elasticache|memorystore|"
    r"dynamodb|firestore|spanner|sqs|sns|pub/?sub|service bus|event hubs?|msk|opensearch|cloud storage|s3|blob storage|"
    r"amazon mq|cloud run|app service|container apps|app engine|elastic beanstalk|lambda|cloud functions|"
    r"app runner|fargate|amplify)\b",
    re.I,
)
# ... or is lifted unchanged onto VMs/containers (a rehost).
_LIFT = re.compile(
    r"\b(lift[- ]and[- ]shift|as[- ]is|unchanged|same (image|container|binary)|on (a )?vms?|ec2|"
    r"compute engine|virtual machines?)\b",
    re.I,
)


def _key(s: object) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def normalize_strategy(raw: object, why: str = "") -> str:
    """Map the model's strategy wording onto the mapping table's vocabulary and fix mislabels:
    a move onto a managed service is a replatform; an unchanged move onto VMs/containers is a rehost."""
    k = _key(raw)
    strategy = _STRATEGY_SYNONYMS.get(k) or next(
        (v for syn, v in _STRATEGY_SYNONYMS.items() if len(syn) > 4 and syn in k), "replatform"
    )
    if strategy == "rehost" and _MANAGED.search(why) and not _LIFT.search(why):
        return "replatform"
    if strategy == "replatform" and _LIFT.search(why) and not _MANAGED.search(why):
        return "rehost"
    return strategy


def _node_index(graph: dict) -> dict[str, str]:
    """Separator/case-insensitive lookup of graph ids by id and display name (demo_db == demo-db == Demo DB)."""
    idx: dict[str, str] = {}
    for n in graph.get("nodes") or []:
        nid = str(n["id"])
        idx.setdefault(_key(nid), nid)
    for n in graph.get("nodes") or []:
        if n.get("name"):
            idx.setdefault(_key(n["name"]), str(n["id"]))
    return idx


def table_strategies(targets: object) -> dict[str, str]:
    """Default strategy per component from the deterministic target tables, when all clouds agree.
    The proposed (requirements-only) table's legacy "new" is the narrative's "build"."""
    seen: dict[str, set[str]] = {}
    for block in target_clouds(targets).values():
        for row in block.get("rows") or []:
            strategy = "build" if isinstance(row, dict) and row.get("strategy") == "new" else None
            strategy = strategy or (row.get("strategy") if isinstance(row, dict) else None)
            if isinstance(row, dict) and row.get("component") and strategy in STRATEGIES:
                seen.setdefault(str(row["component"]), set()).add(str(strategy))
    return {c: next(iter(v)) for c, v in seen.items() if len(v) == 1}


STRATEGY_LINE = {
    "rehost": "Lift the component onto VMs or containers unchanged (see the target architecture table).",
    "replatform": "Move onto a managed platform service (see the target architecture table).",
    "refactor": "Rework the component for the target platform (see the target architecture table).",
    "retain": "Keep the component as it is for now (see the target architecture table).",
    "retire": "Decommission the component (see the target architecture table).",
    "build": "Build the component on a managed service (see the target architecture table).",
}


def _align(narrative: dict, table: dict[str, str], graph: dict | None = None) -> dict:
    """The target table is the source of truth for each component's strategy: where all clouds agree,
    the narrative's strategy is overwritten (with a deterministic explanation when the AI's no longer
    fits), and table components the narrative left out are added to the last phase. Requirements-only
    plans use "build" in both the table and the narrative."""
    aligned = added = 0
    names = {str(n["id"]): str(n.get("name") or n["id"]) for n in (graph or {}).get("nodes") or []}
    seen: set[str] = set()
    for p in narrative["phases"]:
        for c in p["components"]:
            seen.add(c["id"])
            want = table.get(c["id"])
            if want and want != c["strategy"]:
                aligned += 1
                keep_why = {want, c["strategy"]} <= {"rehost", "replatform"} and not (
                    want == "replatform" and _LIFT.search(c["why"])
                )
                if not keep_why:
                    c["why"] = STRATEGY_LINE[want]
                c["strategy"] = want
    missing = [cid for cid in table if cid not in seen and (not names or cid in names)]
    if missing and narrative["phases"]:
        last = narrative["phases"][-1]["components"]
        for cid in missing:
            last.append({"id": cid, "strategy": table[cid], "why": STRATEGY_LINE[table[cid]], "added_from_table": True})
            added += 1
    narrative["strategies"] = {}
    for p in narrative["phases"]:
        for c in p["components"]:
            narrative["strategies"].setdefault(c["id"], c["strategy"])
    if aligned:
        narrative["aligned_with_table"] = aligned
    if added:
        narrative["added_from_table"] = added
    return narrative


def validate_narrative(data: dict, graph: dict, mode: str = "migrate") -> dict:
    """Keep only phases/components that reference components in the graph. Raises when nothing is left.
    ``mode`` "build" (requirements only: no current system) forces the "build" strategy."""
    known = {str(n["id"]) for n in graph.get("nodes") or []}
    index = _node_index(graph)
    phases = []
    for p in (data.get("phases") if isinstance(data.get("phases"), list) else [])[:4]:
        if not isinstance(p, dict):
            continue
        comps = []
        for c in (p.get("components") if isinstance(p.get("components"), list) else [])[:20]:
            if not isinstance(c, dict):
                continue
            nid = str(c.get("id")) if str(c.get("id")) in known else index.get(_key(c.get("id") or c.get("name")))
            if nid is None:
                continue  # unknown component: dropped as unsupported
            why = guard_service_claims(_clean(c.get("why"), 300))
            strategy = "build" if mode == "build" else normalize_strategy(c.get("strategy"), why)
            if strategy == "build" and mode != "build":
                strategy = "refactor"  # an existing component is not built from scratch
            comps.append({"id": nid, "strategy": strategy, "why": why})
        if comps:
            phases.append({"name": _clean(p.get("name"), 120) or f"Phase {len(phases) + 1}", "components": comps})
    if not phases:
        raise InvalidNarrative("no phases reference known components")
    # Free-text risks may mention a component id that is not in the graph; drop such sentences.
    ids_like = re.compile(r"`([a-z0-9_]+)`")
    risks = [
        guard_service_claims(r)
        for r in _strs(data.get("risks"), 5)
        if all(m in known or _key(m) in index for m in ids_like.findall(r))
    ]
    # Per-component suggestion (first phase that mentions a component wins), keyed by graph id.
    strategies: dict[str, str] = {}
    for p in phases:
        for c in p["components"]:
            strategies.setdefault(c["id"], c["strategy"])
    return {
        "origin": "ai",
        "kind": "build_plan" if mode == "build" else "migration",
        "phases": phases,
        "strategies": strategies,
        "risks": risks,
        "rationale": guard_service_claims(_clean(data.get("rationale"))),
    }


def narrative_input(profile: dict) -> tuple[dict | None, str]:
    """(graph, mode) for the narrative call: the current architecture (migration plan) or, for a
    requirements-only review, the proposed architecture from the requirements (phased build plan)."""
    graph = profile.get("current_architecture") if isinstance(profile, dict) else None
    if isinstance(graph, dict) and graph.get("nodes"):
        return graph, "migrate"
    targets = profile.get("target_architectures") if isinstance(profile, dict) else None
    proposed = targets.get("proposed") if isinstance(targets, dict) else None
    if isinstance(proposed, dict) and proposed.get("nodes"):
        return proposed, "build"
    return None, "migrate"


async def architecture_narrative(
    settings: Settings,
    graph: dict,
    allowed: set[str] | None = None,
    mode: str = "migrate",
    targets: object = None,
) -> dict:
    """Third, small AI call: migration phases (or, with mode "build", a phased build plan for a
    requirements-only review), risks and rationale over the compact graph only. ``allowed`` (clouds with
    evidence, plus the preferred one) guards against invented current clouds; ``targets`` (the
    deterministic target tables) wins over the narrative's per-component strategy."""
    text = graph_digest(graph)
    if not text:
        raise InvalidNarrative("empty architecture graph")
    data, model = await complete_json(settings, BUILD_SYSTEM if mode == "build" else ARCH_SYSTEM, text, max_tokens=1200)
    out = validate_narrative(data, graph, mode)
    out = _align(out, table_strategies(targets), graph)
    if allowed is not None:
        out["rationale"] = guard_clouds(out["rationale"], allowed)
        out["risks"] = [r for r in (guard_clouds(x, allowed) for x in out["risks"]) if r]
    return {**out, "model": model}


def rate_limited(exc: BaseException) -> bool:
    return bool(getattr(exc, "rate_limited", False)) or bool(re.search(r"429|rate.?limit", str(exc), re.I))


def retryable(exc: BaseException) -> bool:
    """Worth a background retry: rate limited, or the model's output was unusable (invalid JSON or
    failed validation). A missing provider configuration or an empty graph is not."""
    if isinstance(exc, (InvalidCloudOptions, InvalidNarrative)):
        return "empty architecture graph" not in str(exc)
    if isinstance(exc, NoModelAvailable):
        return exc.retryable or rate_limited(exc) or "invalid json" in str(exc).lower()
    return False


# --- hallucination guard: the customer's current clouds are evidence-based (profile.clouds_detected) ---
CLOUD_NAMES = {
    "aws": re.compile(r"\b(?:AWS|Amazon Web Services|Amazon \w+)\b"),
    "azure": re.compile(r"\b(?:Azure|Microsoft Azure)\b"),
    "gcp": re.compile(r"\b(?:GCP|Google Cloud(?: Platform)?)\b"),
}
_CURRENT_USE = re.compile(
    r"\b(?:uses?|using|used|deployed|deploys|hosted|hosts|runs?|running|relies|relying|depends|built on|"
    r"currently|existing|already|leverag\w+|provisioned|provisions|on top of|integrat\w+ with)\b",
    re.I,
)


def is_undecided(profile: dict, preferred: str | None = None) -> bool:
    """No preferred cloud and the deterministic recommendation is undecided."""
    reco = profile.get("cloud_recommendation") if isinstance(profile, dict) else None
    return preferred not in CLOUDS and isinstance(reco, dict) and bool(reco.get("undecided"))


def allowed_clouds(profile: dict, preferred: str | None = None) -> set[str]:
    detected = profile.get("clouds_detected") if isinstance(profile, dict) else None
    out = {c for c in (detected if isinstance(detected, list) else []) if c in CLOUDS}
    return out | ({preferred} if preferred in CLOUDS else set())


def guard_clouds(text: object, allowed: set[str]) -> str:
    """Drop sentences that claim the customer currently uses a cloud with no evidence in the code."""
    s = str(text or "")
    banned = [CLOUD_NAMES[c] for c in CLOUDS if c not in allowed]
    if not s or not banned:
        return s
    keep = [
        p for p in re.split(r"(?<=[.!?])\s+", s) if not (_CURRENT_USE.search(p) and any(b.search(p) for b in banned))
    ]
    return " ".join(keep).strip()


async def cloud_options(settings: Settings, digest_text: str, preferred: str | None) -> tuple[dict, str]:
    """Second AI call. Never waits long on a rate limit: the caller schedules a background retry.
    All three clouds are discussed as targets here, so the current-cloud guard does not apply."""
    data, model = await complete_json(settings, CLOUD_SYSTEM, digest_text, max_tokens=3000)
    # Guarded here so the background retry path (engine.retry_cloud_options) is covered too.
    return guard_cloud_options(validate_cloud_options(data, preferred, parse_det(digest_text))), model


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
        "Ground truth (deterministic, do not contradict): " + facts_digest(build_facts(profile, snap)),
        "Profile: "
        + json.dumps(
            {k: v for k, v in profile.items() if k not in ("requirements_nfr", "requirements_engineering")},
            default=str,
        )[:1500],
    ]
    for name, text in requirements:
        parts.append(f"## Requirements document: {name}\n{text[:5000]}")
    if not requirements and snap is not None:
        caps = capability_paths(snap)
        parts.append(
            "No requirements document. Code evidence for product capabilities: " + (", ".join(caps) or "none found")
        )
    nfrs = profile.get("requirements_nfr") if isinstance(profile, dict) else None
    if nfrs:
        parts.append(
            "Non-functional requirements (deterministic; keep every number in requirements_refined): "
            + "; ".join(f"[{n.get('kind')}] {n.get('statement')}" for n in nfrs[:20])
        )
    eng = profile.get("requirements_engineering") if isinstance(profile, dict) else None
    if eng:
        parts.append(
            "Engineering considerations implied by the requirements: " + "; ".join(e["title"] for e in eng[:12])
        )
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


def _cited(f: dict) -> list[tuple[str, int | None]]:
    """(path, line) citations of an AI finding: ``evidence`` [{path, line}] or legacy ``evidence_paths``."""
    out: list[tuple[str, int | None]] = []
    for e in f.get("evidence") or []:
        if isinstance(e, dict) and isinstance(e.get("path"), str):
            line = e.get("line")
            out.append((e["path"], line if isinstance(line, int) and not isinstance(line, bool) and line > 0 else None))
    out += [(p, None) for p in f.get("evidence_paths") or [] if isinstance(p, str)]
    return out[:10]


async def review(
    settings: Settings,
    snap: Snapshot | None,
    requirements: list[tuple[str, str]],
    profile: dict,
    prior: list[RawFinding],
    stage: str,
    cloud: str | None,
    mapping: list[dict[str, object]] | None = None,
) -> tuple[list[RawFinding], dict, str]:
    """Returns (findings, extra, model). extra["partial"] holds a reason when the cloud-options call
    failed; the findings/summary are still valid then."""
    data, model = await complete_json(
        settings,
        system_prompt(bool(requirements)),
        digest(snap, requirements, profile, prior, stage, cloud),
        max_tokens=2500,
    )
    known = set(snap.files) if snap else set()
    allowed = allowed_clouds(profile, cloud)
    undecided = is_undecided(profile, cloud)
    out = []
    for f in data.get("findings") or []:
        if not isinstance(f, dict) or f.get("area") not in AREAS:
            continue
        if guard_clouds(f.get("title"), allowed) != str(f.get("title") or ""):
            continue  # the title itself claims a cloud the code shows no evidence of
        f = {**f, "description": guard_service_claims(guard_clouds(f.get("description"), allowed))}
        cited = _cited(f)
        located = [(p, ln) for p, ln in cited if p in known]
        if snap and cited and not located and not requirements:
            continue  # cited files that do not exist: drop as unsupported
        ev: list[dict[str, object]] = [
            {"type": "code", "path": p, **({"line": ln} if ln else {})} for p, ln in located
        ] or [{"type": "ai_reasoning"}]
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
    verify_ai_claims(out, snap)
    facts = build_facts(profile, snap)
    dropped = new_drop_log()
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
    out = validate_against_facts(out, facts, dropped)
    if undecided:
        for f in out:
            if f.origin == "ai":
                f.title = neutralise_cloud_subset(f.title, dropped)
                f.description = neutralise_cloud_subset(f.description, dropped)
                f.recommendation = neutralise_cloud_subset(f.recommendation, dropped)
    if snap is None and requirements:
        requirements_only_findings(out, "\n".join(t for _, t in requirements), dropped)

    def text_guard(x: object) -> str:
        s = guard_service_claims(scrub_text(guard_clouds(x, allowed), facts, dropped), dropped)
        return neutralise_cloud_subset(s, dropped) if undecided else s

    refined_raw = data.get("requirements_refined") if isinstance(data.get("requirements_refined"), list) else []
    refined = [r for r in (text_guard(x) for x in refined_raw) if r]
    refined, todos = ground_requirements(refined, grounding_evidence(snap, requirements), bool(requirements), dropped)
    seen = {f.title.lower() for f in out}
    for t in todos[:6]:
        title = "Enhance: " + t[:250]
        if title.lower() not in seen:
            out.append(
                RawFinding(
                    "features", "info", title, "Engineering work proposed by the AI review.",
                    "Plan it in the roadmap.", "ai.feature", [{"type": "ai_reasoning"}], None, "ai", 0.6,
                )
            )  # fmt: skip
    nfrs = profile.get("requirements_nfr") if isinstance(profile, dict) else None
    refined, reinserted = req_analyzer.preserve_nfrs(refined, nfrs if isinstance(nfrs, list) else [])
    if reinserted:
        dropped["nfr_reinserted"] = reinserted
    extra: dict[str, object] = {
        "summary": text_guard(data.get("summary")) or None,
        "product_understanding": text_guard(data.get("product_understanding")) or None,
        "requirements_refined": refined,
        "requirements_basis": REQUIREMENTS_BASIS[bool(requirements)],
    }
    # In-memory only: the engine moves it to coverage.ai.dropped_ai.
    extra["dropped_ai"] = dropped
    # In-memory only: the engine moves it to coverage.ai.models (per-stage model, so fallbacks show).
    extra["models"] = {"summary": model}
    preferred = cloud if cloud in CLOUDS else None
    cdigest = cloud_digest(profile, mapping or [], requirements, extra.get("summary"), prior + out, stage, cloud)
    try:
        opts, cmodel = await cloud_options(settings, cdigest, preferred)
        extra.update(guard_cloud_options(enforce_target_cloud(opts, mapping, dropped), dropped))
        extra["models"]["cloud_options"] = cmodel
    except (NoModelAvailable, InvalidCloudOptions) as exc:
        extra["partial"] = f"cloud options unavailable: {str(exc)[:300]}"
        if retryable(exc):
            # In-memory only (the engine pops it): the digest is never persisted.
            extra["cloud_retry"] = {"digest": cdigest, "preferred": preferred, "error": str(exc)[:300]}
    return out, extra, model
