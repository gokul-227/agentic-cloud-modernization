"""Requirements document checks: completeness of essential sections, ambiguous wording, deterministic
extraction of non-functional requirements (NFRs) and engineering considerations implied by the text."""

from __future__ import annotations

import re

from acf.domains.review.analyzers.base import RawFinding

# Each section is found by a heading/synonym or by the way such content is usually phrased. Documents
# often use "Overview:" or "Users and roles:" rather than the textbook heading, so synonyms count.
SECTIONS = {
    "users": (
        r"\b(personas?|users? (and|&) roles|roles( and permissions)?|target (users?|customers?|audience|market)|"
        r"audiences?|customers?|user types?|actors?|stakeholders?|end[- ]users?|"
        r"who (is|are) (it|this) for|(built|designed|made|intended|tool|app|platform|product|service) for)\b",
        "Target users and personas",
        "medium",
    ),
    "problem": (
        r"\b(problem|pain points?|goals?|objectives?|vision|why|overview|background|context|purpose|"
        r"introduction|summary|motivation|mission|opportunity)\b",
        "Problem statement and goals",
        "medium",
    ),
    "scope": (
        r"\b(scope|out of scope|non-goals?|mvp|phase \d|milestones?|core features?|features|roadmap|v1)\b",
        "Scope and non-goals",
        "low",
    ),
    "acceptance": (
        r"\b(acceptance criteria|given .{1,80} when .{1,80} then|definition of done)\b",
        "Acceptance criteria",
        "medium",
    ),
    "metrics": (
        r"\b(kpis?|metrics?|success (criteria|measures?)|okrs?|north star)\b",
        "Success metrics",
        "low",
    ),
    "nfr_perf": (
        r"\b(latency|response time|page load|throughput|p9[059]|requests per second|rps|concurren)",
        "Performance targets",
        "medium",
    ),
    "nfr_avail": (
        r"\b(availability|uptime|sla|slo|rto|rpo|disaster recovery|backup)\b",
        "Availability and recovery targets",
        "medium",
    ),
    "nfr_security": (
        r"\b(security|authentication|authori[sz]ation|encryption|gdpr|hipaa|pci|soc ?2|privacy|sso|mfa)\b",
        "Security, privacy and compliance requirements",
        "high",
    ),
    "nfr_scale": (
        r"\b(scal(e|ability)|number of users|growth|peak|load|bursts?|tenants|per (month|day|second))\b",
        "Scale and growth assumptions",
        "low",
    ),
}

# Placeholders and open-ended lists are always vague.
_ALWAYS_VAGUE = r"as soon as possible|asap|etc\.?|and so on|tbd|tbc|to be decided"
# Quality adjectives are vague only when they ARE the requirement: "must be fast", "is secure",
# "fast response", "quickly load" - not in "a secure, unguessable link".
_ADJ = r"fast|quick|user[- ]friendly|easy to use|intuitive|robust|scalable|secure|seamless|flexible|efficient|modern"
_PREDICATE = r"(?:be|is|are|being|remain|stay|feel|very|highly|sufficiently|reasonably|really)"
_METRIC_NOUN = (
    r"(?:users?|requests?|records?|rows|seconds?|minutes?|hours?|ms|milliseconds?|transactions?|items|"
    r"data|load|traffic|time|downtime|latency|errors?|response(?:s| times?)?|throughput|uptime|concurrent|capacity|"
    r"page loads?|performance|storage|volume)"
)
VAGUE = re.compile(
    rf"\b(?:{_ALWAYS_VAGUE})"
    rf"|\b{_PREDICATE}\s+(?:{_ADJ})\b"
    rf"|\b(?:{_ADJ})\s+{_METRIC_NOUN}\b"
    r"|\bquickly\b"
    # Quantifiers only when they qualify something measurable: "some users", "many requests".
    rf"|\b(?:some|many|several|a few|lots of|a lot of)\s+{_METRIC_NOUN}\b",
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


# --- Non-functional requirements: extracted deterministically so AI refinement cannot lose them ---
_NUM = r"\d[\d,.]*"
NFR_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("availability", re.compile(rf"{_NUM}\s*%[^.;\n]*\b(availab|uptime)|\b(availability|uptime|sla)\b[^.;\n]*{_NUM}\s*%", re.I)),
    ("latency", re.compile(rf"\bp\d{{2,3}}\b[^.;\n]*{_NUM}\s*(ms|s|sec|seconds?)\b|\b(latency|response time|page load)\b[^.;\n]*"
                           rf"(under|below|<|less than|within)\s*{_NUM}\s*(ms|s|sec|seconds?)\b", re.I)),
    ("rpo_rto", re.compile(r"\b(rpo|rto|recovery (point|time) objective)\b", re.I)),
    ("burst", re.compile(rf"\b(bursts?|spikes?|peaks?)\b[^.;\n]*{_NUM}\s*x\b|{_NUM}\s*x\b[^.;\n]*\b(bursts?|spikes?|peaks?)\b", re.I)),
    ("throughput", re.compile(rf"{_NUM}\s*(k|m)?\s*(requests?|rps|transactions?|messages?|events?|orders?|invoices?|jobs?)"
                              r"\s*(/|per)\s*(second|sec|s|minute|min|hour|day|month)\b|\b(rps|tps|qps)\b", re.I)),
    ("scale", re.compile(rf"{_NUM}\s*(k|m)?\s*(tenants|users|customers|accounts|devices)\b|{_NUM}\s*x\s+in\s+year", re.I)),
    ("data_residency", re.compile(r"\b(data residency|residen(cy|t)|stored in (the )?(eu|us|uk|australia|[A-Z][a-z]+)|"
                                  r"data (must )?(stay|remain)s? in|sovereign)", re.I)),
    ("compliance", re.compile(r"\b(gdpr|pci(?:[- ]dss)?|hipaa|soc ?2|iso ?27001|fedramp|privacy act|ccpa|sox|irap)\b", re.I)),
    ("retention", re.compile(r"\b(retention|retain(ed)?)\b[^.;\n]*\d|\d+[- ]years?\b[^.;\n]*\b(retention|retain)", re.I)),
    ("budget", re.compile(rf"\b(budget|cost cap|spend)\b[^.;\n]*({_NUM}|[$€£])|(usd|eur|gbp|[$€£])\s?{_NUM}[^.;\n]*/\s*(month|mo|year)", re.I)),
)  # fmt: skip
_CLAUSE = re.compile(r"[^.;\n]+(?:\.\d[^.;\n]*)*")  # clauses; keep decimals such as 99.9 together
_ANCHOR = re.compile(
    r"\b(?:p\d{2,3}|rpo|rto|gdpr|pci|hipaa|soc ?2|iso ?27001)\b|\d+[- ]?years?\b|\d[\d,.]*\s*(?:%|x\b|ms\b|s\b|[a-z]+)?",
    re.I,
)


def _clauses(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        # A "Non-functional:" style heading prefix is not part of the requirement.
        for m in _CLAUSE.finditer(line):
            c = m.group(0).strip(" ,:-")
            if c:
                out.append(c)
    return out


def anchors(statement: str) -> list[str]:
    """Values that a faithful rewrite must keep: numbers with units, percentiles and standards."""
    out = []
    for m in _ANCHOR.finditer(statement):
        a = re.sub(r"[\s,]", "", m.group(0).lower())
        a = re.sub(r"^(\d[\d.]*)(?:minutes?|mins?)$", r"\1min", a)
        a = re.sub(r"^(\d[\d.]*)(?:hours?|hrs?|h)$", r"\1h", a)
        a = re.sub(r"^(\d+)-?years?$", r"\1y", a)
        if a and a not in out and not re.fullmatch(r"\d", a):
            out.append(a)
    return out


def extract_nfrs(name: str, text: str) -> list[dict[str, object]]:
    """[{kind, statement, source, anchors}] for each clause stating a non-functional requirement."""
    out: list[dict[str, object]] = []
    seen: set[str] = set()
    for clause in _clauses(text):
        clause = re.sub(r"^(non[- ]functional( requirements)?|nfrs?)\s*:\s*", "", clause, flags=re.I)
        for kind, pat in NFR_PATTERNS:
            if pat.search(clause) and clause.lower() not in seen:
                seen.add(clause.lower())
                out.append({"kind": kind, "statement": clause[:300], "source": name, "anchors": anchors(clause)})
                break
    return out[:30]


def _norm(s: str) -> str:
    s = re.sub(r"[\s,]", "", s.lower())
    s = re.sub(r"(\d[\d.]*)(?:minutes?|mins?)", r"\1min", s)
    s = re.sub(r"(\d[\d.]*)(?:hours?|hrs?)", r"\1h", s)
    return re.sub(r"(\d+)-?years?", r"\1y", s)


def preserved(nfr: dict, refined: list[str]) -> bool:
    keys = [str(a) for a in nfr.get("anchors") or []]
    if not keys:
        return True  # nothing measurable to lose (e.g. "data residency in the EU" is checked by kind words)
    blob = _norm(" ".join(refined))
    return all(k in blob for k in keys)


def preserve_nfrs(refined: list[str], nfrs: list[dict]) -> tuple[list[str], int]:
    """Re-insert NFRs the AI refinement dropped or altered (its numbers must survive). Returns
    (requirements, number re-inserted)."""
    out = list(refined)
    added = 0
    for n in nfrs:
        if not preserved(n, out):
            out.append(f"Non-functional ({str(n['kind']).replace('_', ' ')}): {n['statement']}")
            added += 1
    return out, added


# --- Engineering considerations implied by requirement keywords (deterministic checklist) ---
ENGINEERING: tuple[tuple[str, re.Pattern[str], str, str], ...] = (
    ("queue", re.compile(r"\b(bursts?|spikes?|peaks?|month[- ]end|batch|bulk|scheduler|scheduled|recurring|cron|"
                         r"background jobs?)\b", re.I),
     "Queue and worker pool for bursty or scheduled jobs",
     "Bursty or scheduled work should go through a durable queue with autoscaled workers, retries and a "
     "dead-letter queue, so peaks do not degrade the interactive path."),
    ("idempotent_webhooks", re.compile(r"\b(webhooks?|stripe|payments?|paypal|adyen|braintree)\b", re.I),
     "Idempotent, verified payment and webhook handling",
     "Payment webhooks are delivered at least once and out of order: verify signatures, store event ids, "
     "process idempotently and reconcile against the provider periodically."),
    ("tax_fx", re.compile(r"\b(fx|exchange rates?|multi[- ]currency|currenc(y|ies)|vat|gst|sales tax|reverse charge)\b", re.I),
     "Authoritative tax and FX rate source",
     "Choose a source for daily FX rates and tax rules, store the rate used on each document, and plan for "
     "rule changes per jurisdiction."),
    ("pdf", re.compile(r"\b(pdfs?|printable|documents? generation|render(ed|ing)? (invoices?|reports?))\b", re.I),
     "PDF generation service",
     "PDF rendering is CPU-heavy and slow: run it asynchronously in workers (headless browser or a library "
     "or service), cache results and store immutable copies of issued documents."),
    ("email", re.compile(r"\b(e-?mails?|reminders?|notifications?|newsletters?)\b", re.I),
     "Email deliverability",
     "Use a transactional email provider with SPF, DKIM and DMARC, bounce and complaint handling, "
     "suppression lists and per-tenant sending reputation."),
    ("audit", re.compile(r"\b(audit( trail| log)?|immutable|tamper|history of (every )?changes?)\b", re.I),
     "Append-only audit trail",
     "Record who changed what and when in an append-only store, protect it from modification and keep it "
     "for the required retention period."),
    ("multi_tenant", re.compile(r"\b(multi[- ]tenant|tenants?)\b", re.I),
     "Tenant isolation",
     "Enforce tenant isolation in every query (for example row-level security), per-tenant rate limits and "
     "tests that prove one tenant cannot read another's data."),
    ("sequence", re.compile(r"\b(sequential|gapless|no gaps|consecutive)\b", re.I),
     "Gapless sequential numbering",
     "Gapless numbering per tenant needs a transactional counter (row lock or sequence table) assigned at "
     "issue time, not a database auto-increment, which can leave gaps."),
    ("sync", re.compile(r"\b(two[- ]way sync|bidirectional|xero|quickbooks|integrations?)\b", re.I),
     "Integration sync with retries and conflict handling",
     "Third-party sync needs OAuth token refresh, rate-limit aware retries, idempotency keys and a "
     "conflict policy for two-way updates."),
    ("residency", re.compile(r"\b(data residency|stored in the (eu|uk|us)|residen(cy|t))\b", re.I),
     "Regional data placement",
     "Data residency means per-region deployments or storage and backups that stay in region; route each "
     "tenant to its home region."),
    ("dr", re.compile(r"\b(rpo|rto)\b", re.I),
     "Backups and tested recovery",
     "Point-in-time recovery and regular restore drills are needed to prove the stated RPO and RTO."),
    ("export_delete", re.compile(r"\b(data export|account deletion|right to be forgotten|gdpr)\b", re.I),
     "Data export and deletion workflow",
     "Export and deletion must cover every store (database, files, backups, search, third parties) and "
     "respect legal retention that may override deletion."),
)  # fmt: skip


def engineering_considerations(text: str) -> list[dict[str, str]]:
    """[{key, title, why, trigger}] engineering needs implied by the requirement wording."""
    out = []
    for key, pat, title, why in ENGINEERING:
        m = pat.search(text)
        if m:
            out.append({"key": key, "title": title, "why": why, "trigger": m.group(0)})
    return out
