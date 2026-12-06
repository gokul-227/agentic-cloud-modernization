"""Pattern-based security and bug checks over source text. Secrets are always redacted in evidence."""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass

from acf.domains.review.analyzers.base import (
    SUPPRESSED_NOTE,
    RawFinding,
    Snapshot,
    line_of,
    nonprod_reason,
    plausible_secret,
    snippet,
    suppressed_at,
)

CODE_EXT = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".java", ".kt", ".go", ".rb", ".php", ".cs", ".rs"}
CONFIG_EXT = {".env", ".yml", ".yaml", ".json", ".toml", ".ini", ".cfg", ".properties", ".tf", ".xml", ".conf"}


@dataclass(frozen=True)
class Rule:
    id: str
    area: str
    severity: str
    title: str
    pattern: re.Pattern[str]
    exts: frozenset[str]
    description: str
    recommendation: str
    secret: bool = False


def _r(id_, area, sev, title, pat, exts, desc, rec, secret=False, flags=0) -> Rule:
    return Rule(id_, area, sev, title, re.compile(pat, flags), frozenset(exts), desc, rec, secret)


ALL = CODE_EXT | CONFIG_EXT
RULES = [
    _r(
        "sec.aws-access-key",
        "security",
        "critical",
        "AWS access key committed",
        r"\b(AKIA|ASIA)[0-9A-Z]{16}\b",
        ALL,
        "An AWS access key ID appears in the code. If its secret is also present or leaked, the account can be used "
        "by anyone.",
        "Revoke the key in IAM now, remove it from history, and use roles or a secrets manager.",
        True,
    ),
    _r(
        "sec.private-key",
        "security",
        "critical",
        "Private key committed",
        r"-----BEGIN (RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----",
        ALL | {".pem", ".key", ""},
        "A private key is stored in the repository.",
        "Rotate the key pair and load keys from a secrets manager.",
        True,
    ),
    _r(
        "sec.github-token",
        "security",
        "critical",
        "GitHub token committed",
        r"\bgh[pousr]_[A-Za-z0-9]{36,}\b",
        ALL,
        "A GitHub token is stored in the repository.",
        "Revoke it in GitHub settings and use a secrets manager.",
        True,
    ),
    _r(
        "sec.slack-token",
        "security",
        "high",
        "Slack token committed",
        r"\bxox[abprs]-[A-Za-z0-9-]{10,}",
        ALL,
        "A Slack token is stored in the repository.",
        "Revoke it and load it from the environment.",
        True,
    ),
    _r(
        "sec.stripe-key",
        "security",
        "critical",
        "Stripe secret key committed",
        r"\b(sk|rk)_live_[A-Za-z0-9]{20,}",
        ALL,
        "A live Stripe secret key is in the code.",
        "Roll the key in the Stripe dashboard and use a secrets manager.",
        True,
    ),
    _r(
        "sec.hardcoded-password",
        "security",
        "high",
        "Hard-coded password or secret",
        r"""(?i)\b(?P<name>password|passwd|pwd|secret|api_?key|token)\s*[:=]\s*["'](?P<val>[^"'\s$\{]{8,})["']""",
        ALL,
        "A credential-like value is assigned literally in code or configuration.",
        "Read secrets from environment variables or a secrets manager; never commit them.",
        True,
    ),
    _r(
        "sec.eval",
        "security",
        "high",
        "Dynamic code evaluation",
        r"(?<![\w.])(eval|exec)\s*\(",
        {".py", ".js", ".ts", ".php"},
        "eval/exec runs strings as code; with any user-influenced input this is remote code execution.",
        "Replace with explicit parsing (json, ast.literal_eval) or a lookup table.",
    ),
    _r(
        "sec.shell-true",
        "security",
        "high",
        "Shell command built with shell=True",
        r"subprocess\.\w+\([^)]*shell\s*=\s*True",
        {".py"},
        "Commands run through a shell are vulnerable to injection when any argument is user-controlled.",
        "Pass an argument list without shell=True and validate inputs.",
    ),
    _r(
        "sec.sql-concat",
        "security",
        "high",
        "SQL built with string formatting",
        r"""(?i)(execute|query|raw)\s*\(\s*(f["'][^"']*\b(select|insert|update|delete)\b|["'][^"']*\b(select|insert|update|delete)\b[^"']*["']\s*(\+|%|\.format))""",
        CODE_EXT,
        "Building SQL from strings allows SQL injection.",
        "Use parameterised queries or the ORM's bound parameters.",
    ),
    _r(
        "sec.weak-hash",
        "security",
        "medium",
        "Weak hash algorithm",
        r"(?i)\b(md5|sha1)\s*\(|createHash\(\s*['\"](md5|sha1)",
        CODE_EXT,
        "MD5/SHA-1 are broken for security purposes (passwords, signatures, integrity).",
        "Use SHA-256 for integrity and Argon2/bcrypt/scrypt for passwords.",
    ),
    _r(
        "sec.tls-verify-off",
        "security",
        "high",
        "TLS certificate verification disabled",
        r"verify\s*=\s*False|rejectUnauthorized\s*:\s*false|InsecureSkipVerify\s*:\s*true|NODE_TLS_REJECT_UNAUTHORIZED",
        CODE_EXT | CONFIG_EXT,
        "Disabling certificate checks allows man-in-the-middle attacks.",
        "Keep verification on; trust a private CA explicitly if needed.",
    ),
    _r(
        "sec.debug-on",
        "security",
        "medium",
        "Debug mode enabled",
        r"(?m)^\s*DEBUG\s*=\s*True\b|app\.run\([^)]*debug\s*=\s*True",
        {".py"},
        "Debug mode exposes stack traces and, for Flask/Werkzeug, an interactive console.",
        "Drive debug mode from the environment and keep it off in production.",
    ),
    _r(
        "sec.cors-any",
        "security",
        "medium",
        "CORS allows any origin with credentials or wildcard",
        r"""allow_origins\s*=\s*\[\s*["']\*["']|Access-Control-Allow-Origin["']?\s*[,:]\s*["']\*|origin\s*:\s*["']\*["']|cors\(\s*\)""",
        CODE_EXT,
        "A wildcard CORS policy lets any website call the API from a user's browser.",
        "Allow only the product's own origins.",
    ),
    _r(
        "sec.jwt-none",
        "security",
        "high",
        "JWT verification weakened",
        r"""algorithms\s*=\s*\[\s*["']none["']|verify_signature["']?\s*:\s*False|jwt\.decode\([^)]*verify\s*=\s*False""",
        CODE_EXT,
        "Tokens are accepted without signature verification.",
        "Always verify signatures with a fixed algorithm list.",
    ),
    _r(
        "sec.pickle",
        "security",
        "medium",
        "Unsafe deserialization",
        r"\bpickle\.loads?\(|yaml\.load\((?![^)]*SafeLoader)",
        {".py"},
        "pickle and yaml.load can execute code when given untrusted data.",
        "Use json or yaml.safe_load.",
    ),
    _r(
        "sec.innerhtml",
        "security",
        "medium",
        "Raw HTML injection",
        r"dangerouslySetInnerHTML|\.innerHTML\s*=",
        {".js", ".jsx", ".ts", ".tsx"},
        "Writing raw HTML enables cross-site scripting when content is user-controlled.",
        "Render text, or sanitise with DOMPurify before inserting HTML.",
    ),
    _r(
        "bug.bare-except",
        "bugs",
        "low",
        "Errors silently swallowed",
        r"(?m)^\s*except\s*:\s*(pass)?\s*$|catch\s*\([^)]*\)\s*\{\s*\}",
        {".py", ".js", ".ts", ".tsx", ".java"},
        "Empty exception handlers hide failures and make incidents hard to diagnose.",
        "Catch specific exceptions, log them with context, and re-raise when the caller must know.",
    ),
    _r(
        "bug.mutable-default",
        "bugs",
        "medium",
        "Mutable default argument",
        r"def \w+\([^)]*=\s*(\[\]|\{\})",
        {".py"},
        "Python evaluates default values once; a list/dict default is shared between calls and leaks state.",
        "Default to None and create the object inside the function.",
    ),
    _r(
        "bug.float-money",
        "bugs",
        "medium",
        "Money stored as floating point",
        r"(?i)\b(price|amount|total|balance|cost)\w*\s*[:=]\s*(float\(|parseFloat\()",
        CODE_EXT,
        "Floating point cannot represent most decimal amounts exactly, causing rounding errors in money.",
        "Use Decimal / integer minor units (cents).",
    ),
    _r(
        "perf.n-plus-one",
        "performance",
        "medium",
        "Database query inside a loop",
        r"(?m)^\s*for .+:\s*\n(?:\s+.*\n){0,3}?\s+.*\.(objects\.get|query\(|execute\(|findOne\(|findById\()",
        {".py", ".js", ".ts"},
        "Queries issued once per loop iteration (N+1) slow down linearly with data size.",
        "Batch the lookup (IN query, select_related/joinedload, DataLoader).",
    ),
    _r(
        "perf.sync-sleep",
        "performance",
        "low",
        "Blocking sleep in request code",
        r"\btime\.sleep\(",
        {".py"},
        "Blocking sleeps hold a worker thread and reduce throughput.",
        "Use async sleeps or a background job/queue.",
    ),
]
SKIP_SECRET_PATHS = re.compile(r"(^|/)(examples?|docs?)/|\.(example|sample|template)$|\.md$")
MAX_PER_RULE = 25
BUILD_TOOLING = re.compile(
    r"(?i)(^|/)(?:gruntfile|gulpfile|webpack(?:\.[\w-]+)*\.config|rollup\.config|vite\.config|karma\.conf"
    r"|babel\.config|jest\.config)[\w.-]*\.(?:js|cjs|mjs|ts)$|(^|/)(?:scripts|tools|build)/"
)
REQUEST_INPUT = re.compile(
    r"\b(?:req|request)\.(?:query|body|params|headers|cookies|args|form|GET|POST)\b|\$_(?:GET|POST|REQUEST|COOKIE)"
)


def _ext(path: str) -> str:
    base = posixpath.basename(path)
    if base.startswith(".env"):
        return ".env"
    return posixpath.splitext(base)[1].lower()


def scan(snap: Snapshot) -> list[RawFinding]:
    hits: dict[str, list[dict[str, object]]] = {}
    suppressed: dict[str, list[dict[str, object]]] = {}
    for f in snap.code_files():
        assert f.text is not None
        if nonprod_reason(f.path, f.text):
            continue  # tests, fixtures, dev containers, migrations, Helm test hooks: not production code
        ext = _ext(f.path)
        for rule in RULES:
            if ext not in rule.exts or len(hits.get(rule.id, [])) >= MAX_PER_RULE:
                continue
            if rule.secret and SKIP_SECRET_PATHS.search(f.path):
                continue
            if rule.id == "sec.eval" and BUILD_TOOLING.search(f.path) and not REQUEST_INPUT.search(f.text):
                continue  # eval in build scripts runs developer-controlled strings, not user input
            for m in rule.pattern.finditer(f.text):
                if "val" in rule.pattern.groupindex and not plausible_secret(m.group("name"), m.group("val")):
                    continue
                ln = line_of(f.text, m.start())
                text = "[redacted]" if rule.secret else snippet(f.text, ln)
                ev: dict[str, object] = {"type": "code", "path": f.path, "line": ln, "snippet": text}
                if suppressed_at(f.text, ln):
                    suppressed.setdefault(rule.id, []).append({**ev, "note": SUPPRESSED_NOTE})
                    continue
                hits.setdefault(rule.id, []).append(ev)
                if len(hits[rule.id]) >= MAX_PER_RULE:
                    break
    out = []
    by_id = {r.id: r for r in RULES}
    for rid, ev in hits.items():
        r = by_id[rid]
        n = len(ev)
        desc = r.description + (f" Found in {n}{'+' if n >= MAX_PER_RULE else ''} places." if n > 1 else "")
        out.append(RawFinding(r.area, r.severity, r.title, desc, r.recommendation, r.id, ev, "S" if n < 5 else "M"))
    for rid, ev in suppressed.items():
        r = by_id[rid]
        out.append(
            RawFinding(
                r.area,
                "info",
                f"{r.title} ({SUPPRESSED_NOTE})",
                f"{r.description} {len(ev)} location(s) are {SUPPRESSED_NOTE} (//nolint, # nosec or NOSONAR); "
                "verify the waiver is still justified.",
                r.recommendation,
                f"{rid}-suppressed",
                ev[:MAX_PER_RULE],
                "S",
            )
        )
    return out
