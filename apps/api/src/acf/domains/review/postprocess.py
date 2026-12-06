"""Finding post-processing after all analyzers and the AI pass have run.

1. Cross-source de-duplication: the AI pass often restates an analyzer finding under another title and
   severity ("Private key committed in source", "Flask debug mode enabled in production"). Each finding is
   mapped to an issue class (rule id, CWE or title pattern) and a normalised title (stop words removed,
   stemmed, synonyms mapped). An AI finding that duplicates an analyzer finding is folded into it as
   ``ai_context`` evidence: the analyzer finding keeps its severity, area and evidence (rule wins), so each
   issue is reported and scored once. AI findings that duplicate each other collapse the same way.
2. Evidence verification: an AI finding claiming a specific code defect (injection, SSRF, hard-coded
   secret, ...) must cite a file and line that exist and whose content plausibly matches the claim;
   otherwise it is downgraded to info "needs verification" and does not count in the score.
3. Dependency roll-up: per-package dep.* findings get one parent "Vulnerable dependencies (N packages,
   M advisories)" finding, which is what counts in the score (one capped contribution).
4. Suggestions: AI feature suggestions are not findings; they move to ``profile.suggestions``.
"""

from __future__ import annotations

import re
from dataclasses import replace

from acf.domains.review.analyzers.base import _NEG, SEV_RANK, RawFinding, Snapshot

AI_CONTEXT = "ai_context"
DEP_ROLLUP = "dep.rollup"
NEEDS_VERIFICATION = "needs_verification"
MAX_EVIDENCE = 40

_DASH = re.compile(r"[‐-―−]")
STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "for", "to", "and", "or", "is", "are", "be", "by", "with", "at", "from",
    "found", "detected", "via", "its", "it", "this", "that", "used", "using", "across", "multiple", "some",
    "configuration", "configured", "config", "production", "source", "application", "app", "enabled",
}  # fmt: skip
SYNONYMS = {
    "hardcoded": "hardcode", "embedded": "hardcode",
    "credential": "secret", "password": "secret",
    "eol": "endoflife", "outdated": "endoflife", "unsupported": "endoflife",
    "missing": "no", "lack": "no", "without": "no", "absent": "no", "not": "no",
    "container": "image", "docker": "image", "dockerfile": "image",
    "package": "dependency", "library": "dependency", "dependencie": "dependency",
    "db": "database", "datastore": "database", "postgresql": "database", "postgre": "database",
    "mongodb": "database", "mysql": "database", "querie": "query", "method": "function",
    "probe": "healthcheck", "liveness": "healthcheck", "readiness": "healthcheck",
}  # fmt: skip


def _stem(w: str) -> str:
    for suf in ("ing", "ed", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def norm_tokens(title: str) -> list[str]:
    """Lower-cased, de-hyphenated, stop-word-free, stemmed and synonym-mapped title tokens (in order)."""
    t = _DASH.sub("-", title.lower()).replace("hard-coded", "hardcoded").replace("end-of-life", "eol")
    out: list[str] = []
    for w in re.findall(r"[a-z0-9+]+", t):
        if w in STOPWORDS:
            continue
        s = _stem(w)
        w = SYNONYMS.get(w) or SYNONYMS.get(s) or s
        if w not in out:
            out.append(w)
    return out


def norm_title(title: str) -> str:
    return " ".join(norm_tokens(title))


# Issue classes. Rule ids match exactly, or by prefix when the entry ends in "." or "-".
ISSUE_RULES: dict[str, tuple[str, ...]] = {
    "private-key": ("sec.private-key",),
    "eol-runtime": ("iac.eol-",),
    "autoescape": ("flow.autoescape-off",),
    "db-backup": ("arch.no-db-backup",),
    "code-injection": ("flow.code-injection", "sec.eval"),
    "iac-missing": ("inv.no-iac", "inv.no-cloud-iac"),
    "debug-mode": ("sec.debug-on",),
    "unpinned-image": ("iac.docker-latest",),
    "replicas": ("arch.spof-replicas", "arch.helm-single-replica"),
    "self-hosted-data": ("arch.self-hosted-data",),
    "sync-sleep": ("perf.sync-sleep",),
    "long-function": ("qa.long-function",),
    "duplication": ("qa.duplication",),
    "complexity": ("qa.complexity",),
    "csrf": ("flow.csrf-disabled",),
    "n-plus-one": ("perf.n-plus-one",),
    "hardcoded-secret": ("flow.hardcoded-secret", "sec.hardcoded-password", "iac.docker-secret", "arch.env-committed"),
    "cloud-token": ("sec.aws-access-key", "sec.github-token", "sec.slack-token", "sec.stripe-key"),
    "ssrf": ("flow.ssrf",),
    "nosql-injection": ("flow.nosql-injection",),
    "sql-injection": ("flow.sql-injection", "sec.sql-concat"),
    "open-redirect": ("flow.open-redirect",),
    "xss": ("flow.xss", "sec.innerhtml"),
    "command-injection": ("flow.command-injection", "sec.shell-true"),
    "path-traversal": ("flow.path-traversal",),
    "deserialization": ("flow.insecure-deserialization", "sec.pickle"),
    "jwt": ("flow.jwt-unverified", "sec.jwt-none"),
    "tls": ("flow.tls-unverified", "sec.tls-verify-off"),
    "weak-crypto": ("flow.weak-cipher", "flow.weak-password-hash", "sec.weak-hash"),
    "cors": ("flow.cors-credentials", "sec.cors-any"),
    "dependencies": ("dep.",),
    "health-checks": ("iac.k8s-no-probes", "arch.helm-no-probes", "arch.no-healthcheck"),
    "resource-limits": ("iac.k8s-no-limits", "arch.helm-no-limits"),
    "observability": ("inv.no-observability",),
    "ci-missing": ("inv.no-ci",),
    "tests-missing": ("inv.no-tests",),
    "lockfile-missing": ("inv.no-lockfile",),
    "container-root": ("iac.docker-root", "iac.docker-root-mitigated"),
    "privileged": ("iac.k8s-privileged",),
}
ISSUE_CWE = {
    "CWE-94": "code-injection", "CWE-95": "code-injection", "CWE-918": "ssrf", "CWE-352": "csrf",
    "CWE-601": "open-redirect", "CWE-79": "xss", "CWE-89": "sql-injection", "CWE-943": "nosql-injection",
    "CWE-78": "command-injection", "CWE-798": "hardcoded-secret", "CWE-22": "path-traversal",
    "CWE-502": "deserialization", "CWE-321": "private-key",
}  # fmt: skip
_TITLE_PATTERNS: list[tuple[str, str]] = [
    ("private-key", r"private key"),
    (
        "dependencies",
        r"vulnerab\w*.{0,40}(dependenc|packages?|librar|third.party)"
        r"|(dependenc|packages?).{0,30}vulnerab",
    ),
    (
        "eol-runtime",
        r"end.of.life|\beol\b|out.of.date (runtime|node|python)|outdated (runtime|node|python)"
        r"|unsupported (runtime|node|python)|deprecated (runtime|node\.?js|python)",
    ),
    ("autoescape", r"auto.?escap"),
    ("db-backup", r"backup|point.in.time recovery|\bpitr\b"),
    ("nosql-injection", r"nosql injection|mongo\w* injection"),
    ("code-injection", r"code injection|\beval\b|dynamic code|code evaluation"),
    ("sql-injection", r"\bsql injection"),
    ("command-injection", r"command injection|shell injection|os command"),
    ("iac-missing", rf"(?=.*{_NEG}).*(infrastructure[- ]as[- ]code|defined as code|\biac\b)"),
    ("debug-mode", r"debug (mode|enabled|on\b)|debugging enabled"),
    ("unpinned-image", r"unpinned (base )?(docker |container )?images?|images?.{0,20}(not pinned|latest tag)"),
    ("replicas", r"single.replica|one replica|no (pod )?redundancy"),
    (
        "self-hosted-data",
        r"single (\w+ )?(mongo\w*|postgres\w*|mysql|redis|database|db) (instance|container)"
        r"|self.(managed|hosted) (data|database)",
    ),
    ("sync-sleep", r"blocking sleep|sleep calls?|time\.sleep|thread\.sleep"),
    ("n-plus-one", r"n ?\+ ?1|quer(y|ies) (inside|in) (a )?loop"),
    ("long-function", r"long (functions?|methods?)"),
    ("duplication", r"duplicat\w* (code|logic)|code duplication"),
    ("complexity", r"(high|cyclomatic) complexity|complex functions"),
    ("csrf", r"\bcsrf\b|cross.site request forgery"),
    (
        "hardcoded-secret",
        r"hard.?coded (secret|password|credential|key|token)|(secret|password|credential)s? "
        r"(committed|in (source|config|repo))|plain.?text (secret|password|credential)",
    ),
    ("ssrf", r"\bssrf\b|server.side request forgery"),
    ("open-redirect", r"open redirect|unvalidated redirect"),
    ("xss", r"\bxss\b|cross.site scripting"),
    ("path-traversal", r"path traversal|directory traversal"),
    ("deserialization", r"deserializ|deserialis"),
    ("jwt", r"\bjwt\b.{0,30}(unverified|not verified|none|signature)"),
    ("tls", r"(tls|ssl|certificate) (verification|validation) (disabled|off)"),
    ("weak-crypto", r"weak (hash|cipher|crypto|password hash)|\bmd5\b|\bsha-?1\b"),
    ("cors", r"\bcors\b"),
    ("health-checks", rf"(?=.*{_NEG}).*(health ?checks?|health probes?|readiness|liveness)"),
    ("resource-limits", rf"(?=.*{_NEG}).*resource (requests|limits)"),
    ("observability", rf"(?=.*{_NEG}).*(observability|monitoring|tracing|telemetry)"),
    ("ci-missing", rf"(?=.*{_NEG}).*(\bCI\b|continuous integration|CI/CD)"),
    ("tests-missing", rf"(?=.*{_NEG}).*(automated tests|unit tests|test coverage)"),
    ("lockfile-missing", rf"(?=.*{_NEG}).*lock ?files?"),
    ("container-root", r"(containers?|images?).*(runs?|running) as root|root user"),
    ("privileged", r"privileged (container|pod)"),
]
ISSUE_TITLES = [(k, re.compile(p, re.I)) for k, p in _TITLE_PATTERNS]

# Issue classes that claim a specific defect at a place in the code: an AI finding of these must cite a line.
CODE_ISSUES = {
    "private-key", "code-injection", "nosql-injection", "sql-injection", "command-injection", "autoescape",
    "csrf", "hardcoded-secret", "cloud-token", "ssrf", "open-redirect", "xss", "path-traversal",
    "deserialization", "jwt", "tls", "weak-crypto", "debug-mode",
}  # fmt: skip
# What the cited line (or its neighbours) must plausibly contain for each code issue class.
LINE_KEYWORDS: dict[str, re.Pattern[str]] = {
    k: re.compile(p, re.I)
    for k, p in {
        "private-key": r"PRIVATE KEY",
        "code-injection": r"\beval\b|new Function|\bexec\(|setTimeout\(\s*['\"`]|setInterval\(\s*['\"`]|vm\.run",
        "nosql-injection": r"\$where|find\w*\(|mapReduce|\$regex|collection|query",
        "sql-injection": r"select |insert |update |delete |where |query|execute",
        "command-injection": r"exec|spawn|system\(|popen|subprocess|shell",
        "autoescape": r"autoescape|escape|\{\{\{|\|safe|dangerouslySetInnerHTML",
        "csrf": r"csrf|xsrf",
        "hardcoded-secret": r"secret|passw|pwd|token|api.?key|credential|connectionstring|key\s*[:=]",
        "cloud-token": r"AKIA|ghp_|xox[bp]-|sk_live|token|key",
        "ssrf": r"https?://|url|fetch|axios|urlopen|http\.(get|post)|requests\.|needle|got\(",
        "open-redirect": r"redirect|location",
        "xss": r"innerHTML|html|render|send\(|write\(|\|safe|document\.",
        "path-traversal": r"path|file|open\(|readFile|sendFile",
        "deserialization": r"pickle|yaml\.load|unserialize|deserial|readObject|marshal",
        "jwt": r"jwt|verify|decode|algorithm",
        "tls": r"verify|reject|tls|ssl|certificate|InsecureSkipVerify",
        "weak-crypto": r"md5|sha1|\bdes\b|rc4|ecb|createHash|hashlib",
        "debug-mode": r"debug",
    }.items()
}


def issue_of(f: RawFinding) -> str | None:
    """Issue class of a finding: by rule id (analyzer findings), then CWE in evidence, then title pattern,
    then (AI findings) a CWE id quoted in the description."""
    if f.origin != "ai":
        for issue, ids in ISSUE_RULES.items():
            if any(f.rule_id == i or (i[-1] in ".-" and f.rule_id.startswith(i)) for i in ids):
                return issue
    for e in f.evidence:
        cwe = e.get("cwe")
        if isinstance(cwe, str) and cwe in ISSUE_CWE:
            return ISSUE_CWE[cwe]
    title = _DASH.sub("-", f.title)
    for issue, pat in ISSUE_TITLES:
        if pat.search(title):
            return issue
    if f.origin == "ai":
        m = re.search(r"CWE-\d+", f.description)
        if m and m.group(0) in ISSUE_CWE:
            return ISSUE_CWE[m.group(0)]
    return None


def _paths(f: RawFinding) -> set[str]:
    return {str(e["path"]) for e in f.evidence if e.get("path") and e.get("type") != AI_CONTEXT}


def _jaccard(a: list[str], b: list[str]) -> float:
    sa, sb = set(a), set(b)
    return len(sa & sb) / len(sa | sb) if sa and sb else 0.0


def _ai_context(f: RawFinding) -> dict[str, object]:
    ctx: dict[str, object] = {
        "type": AI_CONTEXT,
        "title": f.title[:300],
        "text": f.description[:800],
        "area": f.area,
        "severity": f.severity,
        "confidence": f.confidence,
    }
    if f.recommendation:
        ctx["recommendation"] = f.recommendation[:400]
    locs = [{"path": e["path"], **({"line": e["line"]} if e.get("line") else {})} for e in f.evidence if e.get("path")]
    if locs:
        ctx["locations"] = locs[:10]
    return ctx


def _fold(target: RawFinding, dup: RawFinding) -> None:
    """Fold an AI duplicate into ``target``. An analyzer target keeps its severity, area and evidence."""
    ctx = _ai_context(dup)
    if needs_verification(dup):
        ctx["verified"] = False
    added = [ctx] + [e for e in dup.evidence if e.get("type") == AI_CONTEXT]
    room = max(0, MAX_EVIDENCE - len(target.evidence))
    target.evidence.extend(added[:room])
    if target.origin == "ai":  # AI/AI duplicates: keep the stronger claim
        if SEV_RANK.get(dup.severity, 0) > SEV_RANK.get(target.severity, 0):
            target.severity = dup.severity
        target.confidence = max(target.confidence, dup.confidence)


def _pick(candidates: list[RawFinding], f: RawFinding) -> RawFinding:
    mine = _paths(f)
    return max(candidates, key=lambda c: (len(_paths(c) & mine), c.rule_id == DEP_ROLLUP, SEV_RANK.get(c.severity, 0)))


def rollup_dependencies(findings: list[RawFinding]) -> list[RawFinding]:
    """Insert one parent "Vulnerable dependencies (N packages, M advisories)" finding before the per-package
    dep.* findings, which stay as its children. Idempotent."""
    deps = [f for f in findings if f.rule_id.startswith("dep.") and f.rule_id != DEP_ROLLUP]
    if not deps or any(f.rule_id == DEP_ROLLUP for f in findings):
        return findings
    advisories = {str(e["id"]) for f in deps for e in f.evidence if e.get("type") == "advisory" and e.get("id")}
    by_sev = {s: n for s in SEV_RANK if (n := sum(1 for f in deps if f.severity == s))}
    worst = max(deps, key=lambda f: SEV_RANK.get(f.severity, 0)).severity
    n, m = len(deps), len(advisories) or len(deps)
    parent = RawFinding(
        "security",
        worst,
        f"Vulnerable dependencies ({n} package{'s' if n != 1 else ''}, {m} advisor{'ies' if m != 1 else 'y'})",
        f"{n} pinned third-party package{'s have' if n != 1 else ' has'} known vulnerabilities "
        f"({', '.join(f'{c} {s}' for s, c in by_sev.items())}). Whether the vulnerable code is reachable is not "
        "analysed, so together they count as one capped contribution to the score.",
        "Upgrade the listed packages to fixed versions (critical and high first), then add automated dependency "
        "updates and an advisory check in CI.",
        DEP_ROLLUP,
        [{"type": "rollup", "children_rule": "dep.", "packages": n, "advisories": m, "by_severity": by_sev}],
        "M",
    )
    i = findings.index(deps[0])
    return [*findings[:i], parent, *findings[i:]]


SUPPRESSED_SUFFIX = "-suppressed"
# Non-production config: dev/local/docker/test profiles (as security_flow's flow.hardcoded-secret-dev tier) and
# Spring profile files other than prod (application-mysql.properties, application-h2.yml, ...).
NONPROD_CONFIG = re.compile(
    r"(?i)(^|/)(?:docker-)?compose[\w.-]*\.ya?ml$|(^|/)\.devcontainer/|(^|/)(docker|local|dev)/"
    r"|[._-](?:dev|development|local|docker|test|testing|ci)(?:\.[\w-]+)?\.(?:json|ya?ml|properties|config|env|toml|ini)$"
    r"|(^|/)application-(?!prod\b|production\b|live\b)[\w-]+\.(?:properties|ya?ml)$"
)
# Seed/sample/init data and fixtures (db/mysql/user.sql, seed.sql, initdb scripts, fixtures, samples):
# credentials there are dev placeholders, not production secrets.
NONPROD_DATA = re.compile(
    r"(?i)(^|/)(?:db|database|sql|seeds?|fixtures?|samples?|examples?|demo|init|initdb|docker-entrypoint-initdb\.d"
    r"|testdata|test-data|mock|mocks|dev|local)/(?:[\w.-]+/)*[\w.-]+\.(?:sql|psql|mysql|dump|csv|json|ya?ml)$"
    r"|(^|/)[\w-]*(?:seed|sample|fixture|init|dummy|demo|example|mock)[\w-]*\.(?:sql|psql|mysql|dump)$"
)
SECRET_CLAIM = re.compile(
    r"(?i)hard.?coded.{0,30}(secret|passw|credential|key|token)|plain.?text (secret|passw|credential)"
)
SPECULATIVE = re.compile(r"(?i)\b(may|might|could|possibly|potential(ly)?|likely|appears? to|seems? to)\b")


def _issue(f: RawFinding) -> str | None:
    """issue_of, also for annotation-suppressed analyzer variants (rule id ending in -suppressed)."""
    if _suppressed(f):
        return issue_of(replace(f, rule_id=f.rule_id.removesuffix(SUPPRESSED_SUFFIX)))
    return issue_of(f)


def _suppressed(f: RawFinding) -> bool:
    return f.origin != "ai" and f.rule_id.endswith(SUPPRESSED_SUFFIX)


def calibrate_ai_secrets(findings: list[RawFinding]) -> None:
    """AI hard-coded-secret claims: at most low when every cited file is non-production config or seed/init/
    sample data (consistent with flow.hardcoded-secret-dev); speculative wording ("may", "potential") or
    evidence without any snippet or verified line is marked needs_verification (info, out of the score)."""
    for f in findings:
        if f.origin != "ai" or f.rule_id == "ai.feature":
            continue
        if issue_of(f) not in ("hardcoded-secret", "cloud-token") and not SECRET_CLAIM.search(f.title):
            continue
        paths = [str(e["path"]) for e in f.evidence if e.get("path") and e.get("type") != AI_CONTEXT]
        nonprod = paths and all(NONPROD_CONFIG.search(p) or NONPROD_DATA.search(p) for p in paths)
        if nonprod and SEV_RANK.get(f.severity, 0) > SEV_RANK["low"]:
            f.severity = "low"
        if needs_verification(f) or any(e.get("verified") for e in f.evidence):
            continue
        empty = not any(str(e.get("snippet") or "").strip() for e in f.evidence if e.get("type") != AI_CONTEXT)
        if SPECULATIVE.search(f"{f.title} {f.description}") or empty:
            f.evidence.append(
                {
                    "type": NEEDS_VERIFICATION,
                    "claimed_severity": f.severity,
                    "reason": "The AI hedged the claim and cited no line that shows a committed secret."
                    if not empty
                    else "The AI cited no line content that shows a committed secret.",
                }
            )
            f.severity = "info"


# Operational gaps (health checks, probes, backups, monitoring, restarts) the AI files under security are
# reliability concerns, not vulnerabilities: architecture area, at most low.
OPERATIONAL_GAP = re.compile(
    r"(?i)health.?check|health probe|liveness|readiness|\bprobes?\b|restart polic|backups?\b|monitoring|alerting"
    r"|observability|\blogging\b|graceful shutdown|resource limits"
)
SECURITY_TERMS = re.compile(
    r"(?i)secret|passw|credential|token|auth|tls|ssl|encrypt|inject|xss|csrf|cve|vulnerab|privilege|root|"
    r"permission|exposed|public|cors|audit log"
)


def recategorise_ai_operational(findings: list[RawFinding]) -> None:
    for f in findings:
        if f.origin != "ai" or f.area != "security" or f.rule_id == "ai.feature":
            continue
        if OPERATIONAL_GAP.search(f.title) and not SECURITY_TERMS.search(f.title):
            f.area, f.rule_id = "architecture", "ai.reliability"
            if SEV_RANK.get(f.severity, 0) > SEV_RANK["low"]:
                f.severity = "low"


def _collapse_suppressed(findings: list[RawFinding]) -> list[RawFinding]:
    """Annotation-suppressed analyzer findings of the same issue class (pattern rule + flow rule on the same
    lines) collapse into one, with an ``occurrences`` count of distinct locations."""
    first: dict[str, RawFinding] = {}
    out: list[RawFinding] = []
    for f in findings:
        issue = _issue(f) if _suppressed(f) else None
        if issue is None:
            out.append(f)
            continue
        keep = first.get(issue)
        if keep is None:
            first[issue] = f
            out.append(f)
            continue
        seen = {(e.get("path"), e.get("line")) for e in keep.evidence if e.get("path")}
        for e in f.evidence:
            k = (e.get("path"), e.get("line"))
            if e.get("path") and k in seen:
                continue
            if e.get("path"):
                seen.add(k)
            if len(keep.evidence) < MAX_EVIDENCE:
                keep.evidence.append(e)
        if f.rule_id.startswith("flow.") and not keep.rule_id.startswith("flow."):
            keep.rule_id, keep.title, keep.description = f.rule_id, f.title, f.description
    for keep in first.values():
        locs = {(e.get("path"), e.get("line")) for e in keep.evidence if e.get("path") and e.get("type") == "code"}
        keep.evidence = [e for e in keep.evidence if e.get("type") != "occurrences"]
        keep.evidence.append({"type": "occurrences", "count": len(locs)})
    return out


def merge_cross_source(findings: list[RawFinding]) -> list[RawFinding]:
    """Fold duplicates into one finding each (order otherwise preserved).

    Analyzer findings with the same normalised title in the same area merge (same rule fired twice). An AI
    finding folds into an analyzer finding when the normalised titles are equal, when both belong to the
    same issue class (the analyzer finding with most overlapping evidence paths wins, so cross-area
    duplicates collapse into the analyzer's area; dependency claims fold into the dependency roll-up), or
    when the titles are near-identical (token Jaccard >= 0.6) in the same area or at an overlapping path.
    Remaining AI findings with the same normalised title or issue class fold into the first of them.
    Annotation-suppressed analyzer duplicates collapse first, and an AI finding of a suppressed issue class
    folds into the suppressed finding (it inherits the suppression) wherever it points."""
    calibrate_ai_secrets(findings)
    recategorise_ai_operational(findings)
    findings = _collapse_suppressed(findings)
    keep: list[RawFinding] = []
    by_title: dict[tuple[str, str], RawFinding] = {}
    by_issue: dict[str, list[RawFinding]] = {}
    for f in findings:
        if f.origin == "ai":
            continue
        key = (norm_title(f.title), f.area)
        if key in by_title and f.rule_id != DEP_ROLLUP:
            dup = by_title[key]
            seen = {(e.get("type"), e.get("path"), e.get("line"), e.get("id")) for e in dup.evidence}
            for e in f.evidence:
                k = (e.get("type"), e.get("path"), e.get("line"), e.get("id"))
                if k not in seen and len(dup.evidence) < MAX_EVIDENCE:
                    seen.add(k)
                    dup.evidence.append(e)
            if SEV_RANK.get(f.severity, 0) > SEV_RANK.get(dup.severity, 0):
                dup.severity = f.severity
            continue
        by_title.setdefault(key, f)
        issue = _issue(f)
        if issue:
            by_issue.setdefault(issue, []).append(f)
        keep.append(f)
    rollups = [f for f in keep if f.rule_id == DEP_ROLLUP]
    if rollups:
        by_issue["dependencies"] = rollups
    rules = list(keep)
    titles = {t: f for (t, _), f in by_title.items()}
    ai_title: dict[str, RawFinding] = {}
    ai_issue: dict[str, RawFinding] = {}
    for f in findings:
        if f.origin != "ai":
            continue
        if f.rule_id == "ai.feature":
            keep.append(f)
            continue
        key, issue, toks = norm_title(f.title), issue_of(f), norm_tokens(f.title)
        target = titles.get(key)  # exact-title duplicates always merge
        # An unverified code-defect claim elsewhere than any analyzer finding of its class is not a duplicate:
        # it stays separate as "needs verification" rather than lending its text to a different location.
        loose = not (issue in CODE_ISSUES and needs_verification(f))
        if target is None and issue and by_issue.get(issue):
            best = _pick(by_issue[issue], f)
            target = best if loose or _paths(best) & _paths(f) or _suppressed(best) else None
        if target is None and loose:
            near = [
                r
                for r in rules
                if _jaccard(toks, norm_tokens(r.title)) >= 0.6 and (r.area == f.area or _paths(r) & _paths(f))
            ]
            target = _pick(near, f) if near else None
        if target is None:
            target = ai_title.get(key) or (ai_issue.get(issue) if issue else None)
        if target is not None:
            _fold(target, f)
            continue
        ai_title[key] = f
        if issue:
            ai_issue[issue] = f
        keep.append(f)
    kept = {id(f) for f in keep}
    return [f for f in findings if id(f) in kept]


def _line_window(snap: Snapshot | None, path: str, line: object) -> str | None:
    if snap is None or not isinstance(line, int) or line < 1:
        return None
    text = snap.get(path)
    if text is None:
        return None
    lines = text.splitlines()
    if line > len(lines):
        return None
    return "\n".join(lines[max(0, line - 3) : line + 2])


def needs_verification(f: RawFinding) -> bool:
    return any(e.get("type") == NEEDS_VERIFICATION for e in f.evidence)


def verify_ai_claims(findings: list[RawFinding], snap: Snapshot | None) -> list[RawFinding]:
    """AI findings that claim a specific code defect must cite file:line that exists and whose content (or
    the two lines around it) matches the claim's keywords. Others are downgraded to info and marked
    ``needs_verification`` (excluded from the score). Verified lines get ``verified`` and their snippet."""
    for f in findings:
        if f.origin != "ai" or f.rule_id == "ai.feature" or needs_verification(f):
            continue
        if any(e.get("verified") for e in f.evidence):
            continue  # already checked against the snapshot (ai.review does this while it has one)
        issue = issue_of(f)
        if issue not in CODE_ISSUES:
            continue
        pat = LINE_KEYWORDS[issue]
        verified = False
        for e in f.evidence:
            window = _line_window(snap, str(e.get("path") or ""), e.get("line"))
            if window is not None and pat.search(window):
                verified = True
                e["verified"] = True
                e.setdefault("snippet", window.splitlines()[min(2, int(e["line"]) - 1)].strip()[:200])  # type: ignore[call-overload]
        if verified:
            continue
        f.evidence.append(
            {
                "type": NEEDS_VERIFICATION,
                "claimed_severity": f.severity,
                "reason": "The AI did not cite a file and line that shows this issue.",
            }
        )
        f.severity = "info"
    return findings


def split_suggestions(findings: list[RawFinding]) -> tuple[list[RawFinding], list[dict[str, object]]]:
    """AI feature suggestions (and info-level AI findings in the features area) are not findings."""
    out: list[RawFinding] = []
    suggestions: list[dict[str, object]] = []
    for f in findings:
        if f.origin == "ai" and (f.rule_id == "ai.feature" or (f.area == "features" and f.severity == "info")):
            title = f.title
            kind = "enhance"
            if title.startswith("New feature: "):
                kind = "new"
            elif title.startswith("Build plan: "):
                kind = "build"
            for prefix in ("New feature: ", "Enhance: ", "Build plan: "):
                title = title.removeprefix(prefix)
            suggestions.append({"title": title, "kind": kind, "why": f.description, "effort": f.effort, "origin": "ai"})
        else:
            out.append(f)
    return out, suggestions


def postprocess(findings: list[RawFinding], snap: Snapshot | None) -> tuple[list[RawFinding], list[dict[str, object]]]:
    """Verify AI code claims, roll up dependencies, fold cross-source duplicates, split out suggestions.
    Run after ``base.dedup``. Returns (findings, suggestions)."""
    findings = verify_ai_claims(findings, snap)
    return split_suggestions(merge_cross_source(rollup_dependencies(findings)))


# --- 5. Ground truth: AI statements must not contradict what the analyzers detected deterministically ---
IAC_TOOLS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Terraform", re.compile(r"\.tf$|\.tf\.json$|(^|/)\.terraform\.lock\.hcl$")),
    ("Bicep", re.compile(r"\.bicep$")),
    ("CDK", re.compile(r"(^|/)cdk\.json$")),
    ("Pulumi", re.compile(r"(^|/)Pulumi(\.[\w-]+)?\.ya?ml$")),
    ("Serverless Framework", re.compile(r"(^|/)serverless\.ya?ml$")),
    ("CloudFormation", re.compile(r"cloudformation|\.cfn\.(ya?ml|json)$", re.I)),
)
_SAM = re.compile(r"AWS::Serverless")
_CFN = re.compile(r"AWSTemplateFormatVersion|\bType:\s*['\"]?AWS::\w+::\w+")
FACT_FLAGS = ("iac", "containers", "kubernetes", "serverless", "ci", "tests", "observability")


def _graph_nodes(profile: dict) -> list[dict]:
    g = profile.get("current_architecture")
    nodes = g.get("nodes") if isinstance(g, dict) else None
    return [n for n in nodes or [] if isinstance(n, dict)]


def build_facts(profile: dict, snap: Snapshot | None = None) -> dict[str, object]:
    """Deterministic facts (from the analyzers' profile and, when available, the snapshot) that the AI is
    given as ground truth and that its statements are validated against."""
    profile = profile if isinstance(profile, dict) else {}
    nodes = _graph_nodes(profile)
    tools: set[str] = set()
    if snap is not None:
        for p in snap.files:
            tools |= {name for name, pat in IAC_TOOLS if pat.search(p)}
        for f in snap.text_files():
            if f.path.endswith((".yaml", ".yml", ".json", ".template")) and f.text:
                head = f.text[:20000]
                if _SAM.search(head) and _CFN.search(head):
                    tools |= {"SAM", "CloudFormation"}
                elif _CFN.search(head):
                    tools.add("CloudFormation")
    langs = profile.get("languages") if isinstance(profile.get("languages"), dict) else {}
    tf = profile.get("terraform")
    if "Terraform" in langs or (isinstance(tf, dict) and tf.get("files")):
        tools.add("Terraform")
    if "Bicep" in langs:
        tools.add("Bicep")
    kinds = {str(n.get("kind") or "") for n in nodes}
    datastores = set(profile.get("datastores") or []) | {
        str(n["tech"]) for n in nodes if n.get("kind") in ("database", "cache", "search") and n.get("tech")
    }
    auth = {str(n["tech"]) for n in nodes if n.get("kind") in ("identity", "auth") and n.get("tech")}
    tools |= {str(t) for t in profile.get("iac_tools") or [] if t}
    has_iac = bool(profile.get("has_iac")) or bool(tools)
    fv = profile.get("framework_versions") if isinstance(profile.get("framework_versions"), dict) else {}
    frameworks = [f"{k} {v}" if v else str(k) for k, v in list(fv.items())[:10]] or [
        str(x) for x in (profile.get("frameworks") or [])[:10]
    ]
    return {
        "iac": has_iac,
        "iac_tools": sorted(tools) or (["detected"] if has_iac else []),
        "containers": bool(profile.get("has_docker")) or "compose" in kinds,
        "kubernetes": bool(profile.get("has_kubernetes")) or "kubernetes" in kinds,
        "serverless": "function" in kinds or bool(tools & {"Serverless Framework", "SAM"}),
        "ci": bool(profile.get("has_ci")),
        "tests": bool(profile.get("has_tests")),
        "observability": bool(profile.get("has_observability")),
        "clouds": [str(c) for c in profile.get("clouds_detected") or []],
        "languages": [str(x) for x in list(langs)[:8]],
        "datastores": sorted(datastores)[:12],
        "auth": sorted(auth)[:6],
        "frameworks": frameworks,
    }


def facts_digest(facts: dict[str, object]) -> str:
    """Compact one-line rendering for the prompt."""
    yes = [k for k in FACT_FLAGS if facts.get(k)]
    no = [k for k in FACT_FLAGS if not facts.get(k)]
    parts = [f"present: {', '.join(yes) or 'none'}", f"absent: {', '.join(no) or 'none'}"]
    for k in ("iac_tools", "clouds", "languages", "frameworks", "datastores", "auth"):
        v = facts.get(k)
        if isinstance(v, list) and v:
            parts.append(f"{k}: {', '.join(str(x) for x in v)}")
    return "; ".join(parts)


# Claim of absence: a negation followed (within three words, not crossing a preposition or clause) by the
# topic term, or the term followed by "is missing / not defined / ...".
_NEG_WORDS = r"no|not|never|lacks?|lacking|lack of|missing|without|absent|absence of|none|doesn't have|does not have"
_STOP = r"in|by|during|via|within|through|into|on|inside|for|from|per|but|while|although"
_GAP = rf"(?:(?!(?:{_STOP})\b)[\w./+-]+[\s,]+){{0,3}}"
_POST_NEG = (
    r"(?:\s+[\w-]+){0,3}\s+(?:is\s+|are\s+)?"
    r"(?:missing|absent|lacking|not (?:present|defined|configured|used|set up|in place))"
)
FACT_TOPICS: dict[str, tuple[str, str]] = {
    # fact key -> (topic term regex, reason when contradicted)
    "iac": (r"infrastructure[ -]as[ -]code|\biac\b|defined as code|infrastructure (?:code|templates?)", "iac_present"),
    "ci": (
        r"(?:\bci\b|ci/cd|continuous integration|(?:build|ci|deployment) pipelines?|\bpipelines?\b)"
        r"(?!\s+(?:steps?|jobs?|checks?|gates?|stages?|scans?|scanning|fails?|workflows? (?:for|that)))",
        "ci_present",
    ),
    "tests": (r"(?:automated |unit |integration )?tests?\b|test (?:suite|coverage)|testing", "tests_present"),
    "observability": (r"observability|monitoring|metrics|tracing|telemetry", "observability_present"),
    "containers": (r"docker|kubernetes|\bk8s\b|containers?\b|containeri[sz]ation", "containers_present"),
    "serverless": (r"serverless|lambda|cloud functions?|azure functions?", "serverless_present"),
}
_TOPIC_NEG = {
    k: re.compile(rf"\b(?:{_NEG_WORDS})\b[\s,]+{_GAP}(?:{t})|(?:{t}){_POST_NEG}", re.I)
    for k, (t, _) in FACT_TOPICS.items()
}
_TOOL_NAMES = r"cloudformation|\bsam\b|\bcdk\b|terraform|bicep|pulumi|serverless framework|arm templates?"
_BEYOND_IAC = re.compile(
    rf"\b(?:beyond|other than|apart from|besides|only)\b.{{0,20}}(?:{_TOOL_NAMES})|higher.level iac", re.I
)
_NO_DATASTORE = re.compile(
    r"\b(?:no|without|lacks?)\s+(?:a\s+)?(?:persistent\s+)?(?:database|data ?store|persistence)\b"
    r"(?!\s+(?:backup|replica|replication|migration|index|encryption|connection|pool|config|access|credential|schema"
    r"|tuning|monitoring|redundancy|failover|snapshot))",
    re.I,
)
_NO_AUTH = re.compile(
    r"\b(?:no|without|lacks?|missing)\s+(?:an?\s+)?(?:authentication|auth\b|identity provider|login)", re.I
)
# Suggestions to introduce something that already exists.
_ADD = r"^(?:new feature:\s*|enhance:\s*)?(?:add|introduce|implement|adopt|set ?up|create|establish|integrate)\b"
_ADD_TOPIC = {
    "iac": re.compile(
        rf"{_ADD}.{{0,40}}(?:infrastructure[ -]as[ -]code|\biac\b"
        rf"|(?:{_TOOL_NAMES})\s+(?:modules?|templates?|stacks?|config\w*|code|for infrastructure)\b)",
        re.I,
    ),
    "ci": re.compile(rf"{_ADD}.{{0,25}}(?:\bci\b|ci/cd|continuous integration|(?:ci|build) pipeline)", re.I),
    "tests": re.compile(
        rf"{_ADD}(?!.*(?:load|perf|e2e|end.to.end|contract|security|terraform)).{{0,25}}(?:automated |unit )?tests?\b",
        re.I,
    ),
    "observability": re.compile(rf"{_ADD}.{{0,20}}(?:observability|monitoring)\b", re.I),
}
_CONTAINERISE = re.compile(r"containeri[sz]|\bdocker(?:ize|ise|file)?\b|kubernetes|\bk8s\b", re.I)


def contradiction(text: str, facts: dict[str, object], suggestion: bool = False) -> tuple[str, str] | None:
    """(reason, action) when ``text`` contradicts the facts, else None. action is 'drop', or 'suggest' for a
    "no containers" claim on a non-serverless workload without containers (relevant: kept as a suggestion)."""
    t = _DASH.sub("-", text or "")
    if facts.get("iac") and (_TOPIC_NEG["iac"].search(t) or _BEYOND_IAC.search(t)):
        return "iac_present", "drop"
    for key in ("ci", "tests", "observability", "serverless"):
        if facts.get(key) and _TOPIC_NEG[key].search(t):
            return FACT_TOPICS[key][1], "drop"
    containers = facts.get("containers") or facts.get("kubernetes")
    claims_none = bool(_TOPIC_NEG["containers"].search(t))
    if claims_none and containers:
        return "containers_present", "drop"
    if not containers and (claims_none or (suggestion and _CONTAINERISE.search(t))):
        if facts.get("serverless"):
            return "containers_irrelevant_serverless", "drop"
        if claims_none:
            return "containers_suggestion", "suggest"
    if facts.get("datastores") and _NO_DATASTORE.search(t):
        return "datastore_present", "drop"
    if facts.get("auth") and _NO_AUTH.search(t):
        return "auth_present", "drop"
    if suggestion:
        for key, pat in _ADD_TOPIC.items():
            if facts.get(key) and pat.search(t):
                return FACT_TOPICS[key][1], "drop"
    return None


def new_drop_log() -> dict[str, object]:
    """Counts of AI output removed for contradicting the facts (stored in coverage.ai.dropped_ai)."""
    return {"findings": 0, "suggestions": 0, "downgraded": 0, "sentences": 0, "reasons": {}}


def _count(log: dict | None, kind: str, reason: str) -> None:
    if log is None:
        return
    log[kind] = int(log.get(kind, 0)) + 1
    reasons = log.setdefault("reasons", {})
    reasons[reason] = int(reasons.get(reason, 0)) + 1


def scrub_text(text: object, facts: dict[str, object], log: dict | None = None) -> str:
    """Drop the sentences of ``text`` that contradict the facts (counted in ``log``)."""
    keep = []
    for p in re.split(r"(?<=[.!?])\s+", str(text or "")):
        hit = contradiction(p, facts) if p else None
        if hit and hit[1] == "drop":
            _count(log, "sentences", hit[0])
        elif p:
            keep.append(p)
    return " ".join(keep).strip()


def validate_against_facts(
    findings: list[RawFinding], facts: dict[str, object], log: dict | None = None
) -> list[RawFinding]:
    """Drop AI findings/suggestions whose title contradicts the facts, turn relevant container gaps into a
    suggestion, and remove contradicting sentences from descriptions. Analyzer findings pass unchanged."""
    out: list[RawFinding] = []
    for f in findings:
        if f.origin != "ai":
            out.append(f)
            continue
        is_sugg = f.rule_id == "ai.feature"
        hit = contradiction(f.title, facts, suggestion=is_sugg)
        if hit and hit[1] == "drop":
            _count(log, "suggestions" if is_sugg else "findings", hit[0])
            continue
        if hit and not is_sugg:
            _count(log, "downgraded", hit[0])
            f.area, f.severity, f.rule_id = "features", "info", "ai.feature"
            f.title = "Enhance: " + f.title
        f.description = scrub_text(f.description, facts, log)
        out.append(f)
    return out


# --- 6. Service claims: AI must not assert compliance certifications or capabilities of cloud services ---
# Known-false or misleading claim patterns seen in model output (every pattern must match one sentence).
FALSE_CLAIMS: tuple[tuple[str, tuple[re.Pattern[str], ...]], ...] = (
    # Spanner discourages monotonically increasing keys (hotspots); it does not provide sequential ids.
    ("spanner_sequential", (re.compile(r"\bspanner\b", re.I),
                            re.compile(r"sequential|monoton|auto[- ]?increment|gapless|no gaps", re.I))),
    # An email service is not where card data belongs; "PCI-validated email" is not a meaningful claim.
    ("email_pci", (re.compile(r"\b(ses|simple email service|sendgrid|mailgun|postmark|communication services)\b", re.I),
                   re.compile(r"\bpci\b", re.I))),
    ("dynamodb_joins", (re.compile(r"\bdynamodb\b", re.I), re.compile(r"\b(joins?|relational queries)\b", re.I),
                        re.compile(r"\b(supports?|native|built[- ]in)\b", re.I))),
)  # fmt: skip
_CERTS = r"pci(?:[- ]?dss)?|hipaa|soc ?[123]|iso ?27001|fedramp|hitrust|irap|gdpr"
_CERT = re.compile(
    rf"\b({_CERTS})\b[^.]*?\b(validated|certified|certification|compliant|compliance|accredited|attested)\b"
    rf"|\b(validated|certified|compliant|accredited|attested)\b[^.]*?\b({_CERTS})\b",
    re.I,
)
_SERVICE = re.compile(
    r"\b(aws|amazon|azure|google|gcp|cloud run|cloud sql|spanner|firestore|bigquery|s3|ec2|ecs|eks|fargate|lambda|"
    r"rds|aurora|dynamodb|cognito|ses|sns|sqs|pinpoint|secrets? manager|key vault|cosmos ?db|app service|aks|gke|"
    r"sendgrid|mailgun|cloudflare|vercel|heroku|supabase|firebase|identity platform|entra)\b",
    re.I,
)
# Small vetted table: (service, certification) pairs that are long-standing and publicly documented.
VETTED_CLAIMS: tuple[tuple[re.Pattern[str], re.Pattern[str]], ...] = (
    (re.compile(r"\bstripe\b", re.I), re.compile(r"\bpci", re.I)),
)
_VERIFY = re.compile(r"\b(verify|confirm|check)\b", re.I)
VERIFY_NOTE = " (verify in the provider's current compliance documentation)"


def guard_service_claims(text: object, log: dict | None = None) -> str:
    """Drop sentences matching known-false service claims; mark unvetted compliance claims about a cloud
    service as something to verify (counted in ``log`` as service_claim_false / service_claim_unverified)."""
    keep = []
    for p in re.split(r"(?<=[.!?])\s+", str(text or "")):
        if not p:
            continue
        if any(all(rx.search(p) for rx in pats) for _, pats in FALSE_CLAIMS):
            _count(log, "sentences", "service_claim_false")
            continue
        if _CERT.search(p) and _SERVICE.search(p) and not _VERIFY.search(p):
            if not any(s.search(p) and c.search(p) for s, c in VETTED_CLAIMS):
                _count(log, "sentences", "service_claim_unverified")
                end = "." if p.rstrip().endswith(".") else ""
                p = p.rstrip(" .") + VERIFY_NOTE + end
        keep.append(p)
    return " ".join(keep).strip()


def guard_cloud_options(opts: dict, log: dict | None = None) -> dict:
    """Apply ``guard_service_claims`` to every free-text field of validated cloud options (in place)."""
    for o in (opts.get("cloud_options") or {}).values():
        if not isinstance(o, dict):
            continue
        o["overview"] = guard_service_claims(o.get("overview"), log)
        for key in ("strengths", "trade_offs", "migration_steps"):
            o[key] = [x for x in (guard_service_claims(s, log) for s in o.get(key) or []) if x]
        for c in o.get("components") or []:
            if isinstance(c, dict):
                c["why"] = guard_service_claims(c.get("why"), log)
        rc = o.get("relative_cost")
        if isinstance(rc, dict):
            rc["reasoning"] = guard_service_claims(rc.get("reasoning"), log)
    ta = opts.get("target_architecture")
    if isinstance(ta, dict):  # shares component dicts with its option; the overview string is a copy
        ta["overview"] = guard_service_claims(ta.get("overview"))
    if "recommendation_reason" in opts:
        opts["recommendation_reason"] = guard_service_claims(opts.get("recommendation_reason"), log)
    return opts


# --- 6b. Undecided cloud: AI text must stay cloud-neutral ---
_CLOUD_WORD = r"(?:AWS|Amazon Web Services|Azure|Microsoft Azure|GCP|Google Cloud(?: Platform)?)"
# "AWS or GCP", "AWS/GCP", "AWS, Azure and GCP", "AWS and/or Azure" (two or more clouds in a list).
_CLOUD_LIST = re.compile(rf"\b{_CLOUD_WORD}(?:\s*(?:,|/|\bor\b|\band\b|and/or)\s*{_CLOUD_WORD})+\b")
_CLOUD_KEY = (("aws", re.compile(r"AWS|Amazon")), ("azure", re.compile(r"Azure")), ("gcp", re.compile(r"GCP|Google")))
NEUTRAL_CLOUD = "your chosen cloud"


def neutralise_cloud_subset(text: object, log: dict | None = None) -> str:
    """With no cloud decided, a list naming only some of the three clouds ("AWS or GCP", "for AWS/GCP
    resources") reads as a recommendation: replace it with "your chosen cloud". Lists of all three stay."""

    def repl(m: re.Match[str]) -> str:
        named = {k for k, rx in _CLOUD_KEY if rx.search(m.group(0))}
        if len(named) >= 3:
            return m.group(0)
        _count(log, "sentences", "cloud_subset_neutralised")
        return NEUTRAL_CLOUD

    return _CLOUD_LIST.sub(repl, str(text or ""))


def neutral_target(options: dict, mapping: list[dict] | None = None) -> dict:
    """Provider-neutral target architecture for an undecided recommendation: generic service categories,
    each with the per-cloud service (from the deterministic cloud_map rows when given, else matched by
    component name across the AI's three options). It never picks a cloud."""
    comps: list[dict[str, object]] = []
    for row in mapping or []:
        if isinstance(row, dict) and row.get("capability") and all(row.get(c) for c in ("aws", "azure", "gcp")):
            comps.append(
                {
                    "name": str(row["capability"]),
                    "service": str(row["capability"]),
                    "why": str(row.get("detected_from") or ""),
                    "per_cloud": {c: str(row[c]) for c in ("aws", "azure", "gcp")},
                }
            )
    if not comps:
        by_name: dict[str, dict[str, object]] = {}
        for c in ("aws", "azure", "gcp"):
            for x in ((options.get(c) or {}).get("components") or []) if isinstance(options, dict) else []:
                key = re.sub(r"[^a-z0-9]", "", str(x.get("name") or "").lower())
                if key:
                    e = by_name.setdefault(key, {"name": x["name"], "service": x["name"], "why": "", "per_cloud": {}})
                    e["per_cloud"][c] = x.get("service")  # type: ignore[index]
        comps = [e for e in by_name.values() if len(e["per_cloud"]) == 3][:8]  # type: ignore[arg-type]
    return {
        "cloud": "cloud-neutral",
        "neutral": True,
        "overview": "The evidence does not favour one cloud, so the target is described as provider-neutral "
        "service categories; each maps to a managed service on AWS, Azure and Google Cloud.",
        "components": comps[:12],
        "migration_steps": [],
    }


def enforce_target_cloud(opts: dict, mapping: list[dict] | None = None, log: dict | None = None) -> dict:
    """The AI never picks the target cloud: undecided -> a cloud-neutral target; decided -> the target is
    the option for the recommended cloud (in place)."""
    if not isinstance(opts, dict) or not isinstance(opts.get("cloud_options"), dict):
        return opts
    rec = opts.get("recommended_cloud")
    if opts.get("undecided") or rec not in opts["cloud_options"]:
        opts["target_architecture"] = neutral_target(opts["cloud_options"], mapping)
        opts["recommendation_reason"] = neutralise_cloud_subset(opts.get("recommendation_reason"), log)
        return opts
    ta = opts.get("target_architecture")
    if not isinstance(ta, dict) or ta.get("cloud") != opts["cloud_options"][rec].get("cloud"):
        o = opts["cloud_options"][rec]
        keys = ("cloud", "overview", "components", "migration_steps")
        opts["target_architecture"] = {k: v for k, v in o.items() if k in keys}
    return opts


# --- 7. Requirements grounding: refined requirements must come from a requirements source or the code ---
_COMPLIANCE = re.compile(
    r"\b(gdpr|pci(?:[- ]?dss)?|hipaa|soc ?[123]|iso ?2700[12]|fedramp|hitrust|irap|ccpa|sox|privacy act|saq)\b", re.I
)
_REGION = re.compile(
    r"\b(european union|europe|united states|australia|canada|india|japan|"
    r"data residency|residen(?:cy|t)|sovereign\w*|regions?)\b",
    re.I,
)
_REGION_CODE = re.compile(r"\b(EU|US|USA|UK|APAC|EMEA|ANZ)\b")  # case-sensitive: "us" is a pronoun
_BUDGET = re.compile(r"[$€£¥]|\b(budget|spend|usd|eur|gbp|cost cap)\b", re.I)
_USERS = re.compile(r"\b\d[\d,.]*\s*(?:k|m)?\s*(?:concurrent )?(?:users|tenants|customers|accounts|sessions)\b", re.I)
# Numeric targets: percentages, durations, multipliers, RPO/RTO and percentiles.
_TARGET = re.compile(
    r"\d[\d,.]*\s*(?:%|ms\b|s\b|sec\w*|seconds?|minutes?|mins?|hours?|hrs?|days?|months?|years?|x\b|×)|"
    r"\b(?:rpo|rto|p9\d|p50)\b",
    re.I,
)
_TODO = re.compile(
    r"^\s*(implement|establish|define|add|configure|deploy|upgrade|replace|document|ensure|set ?up|introduce|"
    r"adopt|migrate|enable|integrate|automate|refactor|harden|remove|fix|patch|containeri[sz]e)\b",
    re.I,
)


def _claims(text: str) -> list[str]:
    """Specific, checkable claims in a requirement: compliance frameworks, regions, user counts and numeric
    targets (lower-cased), plus "budget" for any budget or currency statement."""
    out: list[str] = []
    for rx in (_COMPLIANCE, _REGION, _REGION_CODE, _USERS, _TARGET):
        out += [m.group(0).lower() for m in rx.finditer(text)]
    if _BUDGET.search(text):
        out.append("budget")
    return out


def _supported(claim: str, evidence: str) -> bool:
    if claim == "budget":
        return bool(_BUDGET.search(evidence))
    if re.search(r"residen|sovereign|^regions?$", claim):  # a topic word: supported by any stated location
        return bool(re.search(r"residen|sovereign|\b(eu|us|uk|apac|emea|anz)\b|stored in|region", evidence))
    if re.match(r"\d", claim):
        return re.sub(r"[\s,]", "", claim) in re.sub(r"[\s,]", "", evidence)
    return re.search(rf"\b{re.escape(claim)}\b", evidence) is not None


def ground_requirements(
    refined: list[str], evidence: str, has_requirements: bool, log: dict | None = None
) -> tuple[list[str], list[str]]:
    """Drop refined requirements that state numeric targets, compliance frameworks, budgets, regions or
    user counts not present in ``evidence`` (requirements text plus configuration from the code).
    Without a requirements source, engineering to-dos ("Implement CI ...") are not requirements: they
    are returned separately as suggestions. Returns (requirements, to-dos)."""
    low = evidence.lower()
    kept: list[str] = []
    todos: list[str] = []
    for r in refined:
        if not has_requirements and _TODO.search(r):
            _count(log, "requirements", "engineering_todo")
            todos.append(r)
            continue
        if any(not _supported(c, low) for c in _claims(r)):
            _count(log, "requirements", "unsupported_target")
            continue
        kept.append(r)
    return kept, todos


# --- 8. Requirements-only reviews: code-absence findings are false positives; calibrate PCI severity ---
_ABSENT = re.compile(
    r"\b(no|not|never|lacks?|lacking|lack of|missing|without|absent|absence of|undetected|undefined)\b", re.I
)
_CODE_TOPIC = re.compile(
    r"infrastructure[- ]as[- ]code|\biac\b|terraform|\bci\b|ci/cd|pipeline|\btests?\b|testing|test suite|"
    r"docker|container|observability|monitoring|logging|tracing|metrics|health ?checks?",
    re.I,
)
_HOSTED_PAYMENTS = re.compile(
    r"\bsaq[- ]?a\b(?![- ]?ep)|hosted (?:payment|checkout)|stripe (?:checkout|elements|payment links?)|"
    r"(?:never|not|don't|do not) store (?:card|pan)|tokeni[sz]ed (?:card|payment)s?",
    re.I,
)
_PCI = re.compile(r"\bpci\b", re.I)


def requirements_only_findings(findings: list[RawFinding], requirements_text: str, log: dict | None = None) -> None:
    """For a review without code: AI findings about something missing from the code (IaC, CI, tests,
    Docker, observability) become build-plan suggestions, and PCI findings are calibrated to low when
    the requirements already scope card handling to a hosted payment provider (SAQ A). In place."""
    hosted = bool(_HOSTED_PAYMENTS.search(requirements_text))
    for f in findings:
        if f.origin != "ai" or f.rule_id == "ai.feature":
            continue
        if _ABSENT.search(f.title) and _CODE_TOPIC.search(f.title):
            _count(log, "downgraded", "code_absence_without_code")
            f.area, f.severity, f.rule_id = "features", "info", "ai.feature"
            f.title = "Build plan: " + f.title
            continue
        if hosted and _PCI.search(f"{f.title} {f.description}") and SEV_RANK.get(f.severity, 0) > SEV_RANK["low"]:
            _count(log, "downgraded", "pci_hosted_payments")
            f.severity = "low"
