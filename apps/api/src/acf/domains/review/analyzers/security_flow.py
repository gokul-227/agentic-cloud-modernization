"""Lightweight intra-file source -> sink security rules (static only, never executes customer code).

For each file we blank out comments, walk the lines in order, and track variables assigned from a user-input source
(``req.query``, ``request.args``, ``$_GET``, ``params[...]`` ...) with simple assignment propagation. Taint expires
at function boundaries (where a language makes them easy to spot) and after a fixed number of lines. Injection-type
rules fire only when a tainted value reaches a sink; configuration rules (autoescape off, CSRF disabled, CORS with
credentials, TLS/JWT verification off, hard-coded secrets) are pattern checks. Secret values are always redacted.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from acf.domains.review.analyzers.base import (
    SUPPRESSED_NOTE,
    RawFinding,
    Snapshot,
    nonprod_reason,
    plausible_secret,
    snippet,
    suppressed_at,
)

MAX_PER_RULE = 25
AddFn = Callable[[str, str, int, str], None]
TAINT_TTL = 80  # lines a tainted variable stays live without a function boundary

LANG_BY_EXT = {
    ".js": "js",
    ".jsx": "js",
    ".mjs": "js",
    ".cjs": "js",
    ".ts": "js",
    ".tsx": "js",
    ".py": "py",
    ".java": "java",
    ".kt": "java",
    ".go": "go",
    ".php": "php",
    ".rb": "rb",
}
CONFIG_EXT = {".yml", ".yaml", ".properties", ".env", ".toml", ".ini", ".cfg", ".conf"}
TEMPLATE_EXT = {".html", ".htm", ".jinja", ".j2", ".erb", ".twig", ".hbs", ".njk", ".swig"}
SKIP_PATH = re.compile(
    r"(^|/)(tests?|__tests__|spec|specs|fixtures?|examples?|samples?|docs?|e2e|cypress|mocks?)/"
    r"|\.(test|spec)\.\w+$|_test\.(go|py)$|(^|/)test_\w+\.py$|\.min\.js$|\.(example|sample|template|dist)$"
)

OWASP = {
    "A01": "A01:2021 Broken Access Control",
    "A02": "A02:2021 Cryptographic Failures",
    "A03": "A03:2021 Injection",
    "A05": "A05:2021 Security Misconfiguration",
    "A07": "A07:2021 Identification and Authentication Failures",
    "A08": "A08:2021 Software and Data Integrity Failures",
    "A10": "A10:2021 Server-Side Request Forgery",
}


@dataclass(frozen=True)
class Meta:
    id: str
    severity: str
    title: str
    cwe: str
    owasp: str
    description: str
    fix: str


META = {
    m.id: m
    for m in [
        Meta(
            "flow.sql-injection",
            "critical",
            "SQL injection: request input reaches a query",
            "CWE-89",
            "A03",
            "User-controlled input is concatenated or interpolated into a SQL query string.",
            "Use parameterised queries / bound parameters (placeholders) instead of building SQL from strings.",
        ),
        Meta(
            "flow.nosql-injection",
            "high",
            "NoSQL injection: query built from strings",
            "CWE-943",
            "A03",
            "A MongoDB $where clause (server-side JavaScript) is built from interpolated values, or request input "
            "reaches a raw query, letting attackers inject query logic or code.",
            "Never use $where; use typed query operators and validate/cast input (e.g. parseInt, allow-lists).",
        ),
        Meta(
            "flow.command-injection",
            "critical",
            "Command injection: request input reaches a shell command",
            "CWE-78",
            "A03",
            "User-controlled input flows into a process/shell execution call.",
            "Avoid the shell; pass a fixed program and an argument list, and validate input against an allow-list.",
        ),
        Meta(
            "flow.code-injection",
            "critical",
            "Code injection: request input is evaluated",
            "CWE-94",
            "A03",
            "User-controlled input is passed to eval/Function/exec, which runs it as code on the server.",
            "Never evaluate input; parse it explicitly (JSON.parse, Number, ast.literal_eval).",
        ),
        Meta(
            "flow.ssrf",
            "high",
            "Server-side request forgery: request input controls an outbound URL",
            "CWE-918",
            "A10",
            "The server fetches a URL taken from user input, so attackers can reach internal services or cloud "
            "metadata endpoints.",
            "Allow-list destination hosts/schemes, fix the base URL server-side, and block private address ranges.",
        ),
        Meta(
            "flow.open-redirect",
            "medium",
            "Open redirect: request input controls the redirect target",
            "CWE-601",
            "A01",
            "The redirect location comes from user input, enabling phishing via a trusted domain.",
            "Redirect only to relative paths or an allow-list of destinations; map ids to URLs server-side.",
        ),
        Meta(
            "flow.path-traversal",
            "high",
            "Path traversal: request input reaches a file path",
            "CWE-22",
            "A01",
            "A file is opened/read/written using a path built from user input, allowing ../ traversal.",
            "Resolve the path against a fixed base directory and reject results outside it; use basename/ids.",
        ),
        Meta(
            "flow.xss",
            "high",
            "Cross-site scripting: request input rendered without escaping",
            "CWE-79",
            "A03",
            "User input is written into HTML output or marked safe, bypassing escaping.",
            "Let the template engine escape output; sanitise with a vetted library if HTML is required.",
        ),
        Meta(
            "flow.autoescape-off",
            "high",
            "Template auto-escaping disabled",
            "CWE-79",
            "A03",
            "HTML auto-escaping is turned off for a template engine, so any interpolated value can inject script.",
            "Keep autoescape enabled globally; mark individual trusted fragments safe only after sanitising.",
        ),
        Meta(
            "flow.insecure-deserialization",
            "high",
            "Insecure deserialization of untrusted data",
            "CWE-502",
            "A08",
            "Untrusted data is deserialized with a format that can instantiate arbitrary objects or run code.",
            "Use a data-only format (JSON) or a safe loader, and sign/verify any serialized payloads.",
        ),
        Meta(
            "flow.hardcoded-secret",
            "high",
            "Hard-coded secret in configuration",
            "CWE-798",
            "A07",
            "A secret/password/token setting has a literal value committed to the repository.",
            "Load the value from the environment or a secrets manager, rotate the exposed value.",
        ),
        Meta(
            "flow.hardcoded-secret-config",
            "medium",
            "Credential committed in application configuration",
            "CWE-798",
            "A07",
            "A connection string or settings file contains a literal password or secret.",
            "Move the credential to environment variables / a secrets manager and reference it from configuration.",
        ),
        Meta(
            "flow.hardcoded-secret-dev",
            "low",
            "Credential in local/dev/docker configuration",
            "CWE-798",
            "A07",
            "A local, Docker or development configuration (compose environment, appsettings.Development/Docker, dev "
            "profile) sets a literal password. Usually a throwaway dev value, but it is often reused or copied to "
            "real environments.",
            "Use an untracked .env file or the secret store even for local stacks, and never reuse dev passwords.",
        ),
        Meta(
            "flow.csrf-disabled",
            "medium",
            "CSRF protection disabled",
            "CWE-352",
            "A01",
            "Cross-site request forgery protection is disabled, exempted or commented out.",
            "Keep CSRF middleware enabled for cookie-authenticated, state-changing routes.",
        ),
        Meta(
            "flow.cors-credentials",
            "high",
            "CORS allows any origin with credentials",
            "CWE-942",
            "A05",
            "The CORS policy accepts any (or the reflected) origin while allowing credentials, so any site can make "
            "authenticated requests as the user.",
            "Allow-list explicit origins when credentials are enabled.",
        ),
        Meta(
            "flow.jwt-unverified",
            "high",
            "JWT accepted without signature verification",
            "CWE-347",
            "A07",
            "Tokens are decoded without verifying their signature or the 'none' algorithm is accepted.",
            "Verify every token with a fixed algorithm list and the expected key.",
        ),
        Meta(
            "flow.weak-password-hash",
            "high",
            "Password hashed with a fast/weak hash",
            "CWE-916",
            "A02",
            "Passwords are hashed with MD5/SHA-1, which are fast to brute-force.",
            "Use Argon2id, bcrypt or scrypt with a per-user salt.",
        ),
        Meta(
            "flow.weak-cipher",
            "medium",
            "Weak cipher mode or algorithm",
            "CWE-327",
            "A02",
            "ECB mode, DES/RC4 or IV-less cipher APIs leak plaintext patterns or are broken.",
            "Use AES-GCM (or ChaCha20-Poly1305) with a random nonce.",
        ),
        Meta(
            "flow.tls-unverified",
            "high",
            "TLS certificate/hostname verification disabled",
            "CWE-295",
            "A02",
            "Certificate or hostname checks are disabled, allowing man-in-the-middle attacks.",
            "Keep verification on; trust a private CA explicitly if needed.",
        ),
    ]
}

# --- sources -------------------------------------------------------------------------------------------------
SOURCES = {
    "js": r"\b(?:req|request)\.(?:query|body|params|headers|cookies|files?)\b|\bctx\.(?:query|params|request\.(?:body|query))\b"
    r"|\b(?:location\.(?:search|hash)|document\.URL|window\.name)\b",
    "py": r"\brequest\.(?:args|form|values|json|get_json|data|GET|POST|cookies|headers|files|query_params|body|path_params)\b",
    "java": r"\.(?:getParameter|getParameterValues|getHeader|getQueryString|getCookies|getInputStream|getReader)\s*\(",
    "go": r"\.URL\.Query\(\)|\.(?:FormValue|PostFormValue|Query|DefaultQuery|Param|PostForm|GetHeader|Cookie)\s*\("
    r"|\bmux\.Vars\(|\br\.(?:Form|PostForm|Body)\b",
    "php": r"\$_(?:GET|POST|REQUEST|COOKIE|FILES|SERVER\[['\"](?:QUERY_STRING|HTTP_\w+|REQUEST_URI)['\"]\])"
    r"|\$request->(?:input|get|query|post|all|cookie)\s*\(",
    "rb": r"\bparams\b|\brequest\.(?:params|query_string|body|headers)\b|\bcookies\[",
}
# Parameters annotated as request-bound in the signature (Spring, Nest, FastAPI).
PARAM_SOURCES = {
    "java": re.compile(r"@(?:RequestParam|PathVariable|RequestBody|RequestHeader|CookieValue)\b[^,)]*?\s(\w+)\s*[,)]"),
    "js": re.compile(r"@(?:Query|Body|Param|Headers)\([^)]*\)\s*(\w+)"),
    "py": re.compile(r"(\w+)\s*:\s*[\w\[\], |]+=\s*(?:Query|Form|Body|Path|Header|Cookie)\("),
}
FLASK_ROUTE_VARS = re.compile(r"<(?:\w+:)?(\w+)>")
SANITIZERS = re.compile(
    r"\b(?:parseInt|parseFloat|Number|Boolean|int|float|encodeURIComponent|encodeURI|escape|escapeHtml|basename"
    r"|secure_filename|shlex\.quote|quote|escapeshellarg|escapeshellcmd|htmlspecialchars|htmlentities|bleach\.clean"
    r"|DOMPurify\.sanitize|sanitize\w*|validator\.\w+|uuid\.UUID|Integer\.parseInt|Long\.parseLong|strconv\.Atoi"
    r"|filepath\.Base|path\.Base|to_i|to_f|isValid\w*|is_safe_url|url_has_allowed_host_and_scheme)\s*\("
)
FUNC_BOUNDARY = {
    "py": re.compile(r"^\s*(?:async\s+)?def\s"),
    "rb": re.compile(r"^\s*def\s"),
    "go": re.compile(r"^func\s"),
    "php": re.compile(r"^\s*(?:(?:public|private|protected|static)\s+)*function\s"),
    "java": re.compile(r"^\s*(?:public|private|protected)\s[^=;]*\([^;]*$"),
    "js": re.compile(
        r"^(?:export\s+)?(?:async\s+)?function\b|^(?:module\.)?exports\b|^(?:const|let|var)\s+\w+\s*=\s*(?:async\s*)?\(|^class\s"
    ),
}
ASSIGN = re.compile(
    r"^\s*(?:(?:const|let|var|final|val|my|local)\s+)?(?:[\w<>\[\],.?]+\s+)?"
    r"(?P<lhs>\{[^}]*\}|\[[^\]]*\]|[$\w.]+(?:\s*,\s*[$\w.]+)*)\s*(?::=|=)(?!=|>|~)\s*(?P<rhs>.+)"
)
IDENT = re.compile(r"\$?[A-Za-z_]\w*")


@dataclass(frozen=True)
class Sink:
    rule: str
    langs: frozenset[str]
    pattern: re.Pattern[str]
    args: str = "first"  # first | all | nth
    build: bool = False  # require string building in the argument (concat / interpolation)
    needs: re.Pattern[str] | None = None  # extra condition on the statement
    abs_url_ok: bool = False  # skip when the argument starts with a fixed absolute/relative URL literal
    arg_index: int = 0  # with args="nth": which call argument is checked (e.g. the URL of http.NewRequest)


def _s(rule: str, langs: str, pat: str, **kw: Any) -> Sink:
    if isinstance(kw.get("needs"), str):
        kw["needs"] = re.compile(kw["needs"])
    return Sink(rule, frozenset(langs.split()), re.compile(pat), **kw)


SINKS = [
    # SQL
    _s("flow.sql-injection", "js", r"(?:\.|\b)(?:query|execute|raw|\$queryRawUnsafe|\$executeRawUnsafe|whereRaw)\s*\("),
    _s("flow.sql-injection", "py", r"\.(?:execute|executemany|executescript|raw|extra)\s*\(|\b(?:text)\s*\("),
    _s(
        "flow.sql-injection",
        "java",
        r"\.(?:executeQuery|executeUpdate|execute|prepareStatement|createQuery|createNativeQuery|addBatch|queryForObject|queryForList)\s*\(|\bjdbcTemplate\.(?:query|update)\s*\(",
    ),
    _s("flow.sql-injection", "go", r"\.(?:Query|QueryRow|QueryContext|Exec|ExecContext|Raw)\s*\("),
    _s(
        "flow.sql-injection",
        "php",
        r"\b(?:mysqli_query|mysql_query|pg_query|sqlite_query)\s*\(|->(?:query|exec|prepare)\s*\(|\bDB::(?:raw|select|statement)\s*\(|->whereRaw\s*\(",
        args="all",
    ),
    _s("flow.sql-injection", "rb", r"\.(?:find_by_sql|execute|exec_query|select_all)\s*\("),
    _s("flow.sql-injection", "rb", r"\.(?:where|order|having|group|joins|pluck|from)\s*\(", build=True),
    # NoSQL (request input reaching a raw $where / mapReduce)
    _s("flow.nosql-injection", "js py php", r"""["']?\$where["']?\s*[:=]>?"""),
    # Command / code execution
    _s(
        "flow.command-injection",
        "js",
        r"(?:\b(?:child_process|cp|childProcess)\.|(?<![\w.]))(?:exec|execSync|spawn|spawnSync|execFile|execFileSync)\s*\(",
        args="all",
    ),
    _s(
        "flow.command-injection",
        "py",
        r"\bos\.(?:system|popen|exec\w*|spawn\w*)\s*\(|\bcommands\.getoutput\s*\(",
        args="all",
    ),
    _s(
        "flow.command-injection",
        "py",
        r"\bsubprocess\.(?:run|call|Popen|check_output|check_call|getoutput|getstatusoutput)\s*\(",
        args="all",
        needs=r"shell\s*=\s*True|getoutput|getstatusoutput",
    ),
    _s(
        "flow.command-injection",
        "java",
        r"\.exec\s*\(|\bnew\s+ProcessBuilder\s*\(",
        args="all",
        needs=r"Runtime|ProcessBuilder|\bexec\s*\(",
    ),
    _s("flow.command-injection", "go", r"\bexec\.Command(?:Context)?\s*\(", args="all"),
    _s(
        "flow.command-injection",
        "php",
        r"(?<![\w>:$])(?:system|exec|shell_exec|passthru|popen|proc_open|pcntl_exec)\s*\(|`[^`]*\$",
        args="all",
    ),
    _s(
        "flow.command-injection",
        "rb",
        r"(?<![\w.])(?:system|exec|spawn)\s*\(|\bOpen3\.\w+\s*\(|`[^`]*#\{|%x[({]",
        args="all",
    ),
    _s(
        "flow.code-injection",
        "js",
        r"(?<![\w.])(?:eval|Function)\s*\(|\bnew\s+Function\s*\(|\bvm\.run\w*\s*\(",
        args="all",
    ),
    _s("flow.code-injection", "py", r"(?<![\w.])(?:eval|exec|compile)\s*\(", args="all"),
    _s("flow.code-injection", "php", r"(?<![\w>:$])(?:eval|assert|create_function)\s*\(", args="all"),
    _s("flow.code-injection", "rb", r"(?<![\w.])(?:eval|instance_eval|class_eval|send|constantize)\b", args="all"),
    # SSRF
    _s(
        "flow.ssrf",
        "js",
        r"\b(?:axios(?:\.(?:get|post|put|delete|head|request))?|fetch|needle(?:\.(?:get|post|request))?|got(?:\.(?:get|post))?"
        r"|superagent\.(?:get|post)|https?\.(?:get|request)|request\.(?:get|post))\s*\(",
        abs_url_ok=True,
    ),
    _s(
        "flow.ssrf",
        "py",
        r"\b(?:requests|httpx|session|client)\.(?:get|post|put|delete|head|patch|request)\s*\(|\burlopen\s*\(|\burllib3?\.\w+\.urlopen\s*\(",
        abs_url_ok=True,
    ),
    _s(
        "flow.ssrf",
        "java",
        r"\bnew\s+URL\s*\(|\.(?:getForObject|getForEntity|postForObject|postForEntity|exchange)\s*\(|\bURI\.create\s*\(|\.uri\s*\(",
        abs_url_ok=True,
    ),
    _s("flow.ssrf", "go", r"\bhttp\.(?:Get|Post|Head|PostForm)\s*\(", abs_url_ok=True),
    # Only the URL argument counts: forwarding the request body to a configured service is not SSRF.
    _s("flow.ssrf", "go", r"\bhttp\.NewRequest\s*\(", args="nth", arg_index=1, abs_url_ok=True),
    _s("flow.ssrf", "go", r"\bhttp\.NewRequestWithContext\s*\(", args="nth", arg_index=2, abs_url_ok=True),
    _s(
        "flow.ssrf",
        "php",
        r"\bcurl_init\s*\(|CURLOPT_URL|\bfile_get_contents\s*\(\s*\$\w+\s*\)",
        args="all",
        abs_url_ok=True,
    ),
    _s(
        "flow.ssrf",
        "rb",
        r"\b(?:Net::HTTP\.(?:get|get_response|post_form)|URI\.open|HTTParty\.(?:get|post)|Faraday\.(?:get|post)|RestClient\.(?:get|post))\s*\(?",
        abs_url_ok=True,
    ),
    # Open redirect
    _s(
        "flow.open-redirect",
        "js",
        r"\b(?:res|response|ctx|reply)\.redirect\s*\(|\bres\.location\s*\(",
        args="all",
        abs_url_ok=True,
    ),
    _s(
        "flow.open-redirect",
        "py",
        r"(?<![\w.])(?:redirect|HttpResponseRedirect|RedirectResponse)\s*\(",
        abs_url_ok=True,
    ),
    _s("flow.open-redirect", "java", r"\.sendRedirect\s*\(|[\"']redirect:[\"']\s*\+", args="all", abs_url_ok=True),
    _s("flow.open-redirect", "go", r"\bhttp\.Redirect\s*\(|\bc\.Redirect\s*\(", args="all"),
    _s("flow.open-redirect", "php", r"\bheader\s*\(\s*[\"']Location:|\bredirect\s*\(|->redirect\s*\(", args="all"),
    _s("flow.open-redirect", "rb", r"\bredirect_to\b", args="all", abs_url_ok=True),
    # Path traversal
    _s(
        "flow.path-traversal",
        "js",
        r"\bfs(?:\.promises)?\.(?:readFile|readFileSync|createReadStream|createWriteStream|writeFile|writeFileSync|appendFile"
        r"|unlink|unlinkSync|rm|rmSync|readdir|readdirSync|open|openSync|stat)\s*\(|\b(?:res|response)\.(?:sendFile|download)\s*\(",
    ),
    _s(
        "flow.path-traversal",
        "py",
        r"(?<![\w.])open\s*\(|\b(?:send_file|send_from_directory|FileResponse)\s*\(|\bos\.(?:remove|unlink|rmdir|listdir)\s*\(|\bshutil\.\w+\s*\(",
        args="all",
    ),
    _s(
        "flow.path-traversal",
        "java",
        r"\bnew\s+(?:File|FileInputStream|FileOutputStream|FileReader|FileWriter)\s*\(|\b(?:Paths\.get|Path\.of)\s*\(|\bFiles\.\w+\s*\(",
        args="all",
    ),
    _s(
        "flow.path-traversal",
        "go",
        r"\b(?:os\.(?:Open|OpenFile|ReadFile|WriteFile|Remove|Create)|ioutil\.(?:ReadFile|WriteFile)|http\.ServeFile|c\.File)\s*\(",
        args="all",
    ),
    _s(
        "flow.path-traversal",
        "php",
        r"\b(?:include|include_once|require|require_once)\b|\b(?:fopen|file_get_contents|file_put_contents|readfile|unlink|file)\s*\(",
        args="all",
    ),
    _s(
        "flow.path-traversal",
        "rb",
        r"\bFile\.(?:read|open|write|delete)\s*\(|\bsend_file\b|\bIO\.read\s*\(",
        args="all",
    ),
    # XSS (taint)
    _s("flow.xss", "js", r"\b(?:res|response)\.(?:send|write|end)\s*\(", build=True),
    _s("flow.xss", "js", r"dangerouslySetInnerHTML|\.(?:innerHTML|outerHTML)\s*=|\bdocument\.write\s*\(", args="all"),
    _s("flow.xss", "py", r"\b(?:mark_safe|Markup|SafeString|HttpResponse|make_response)\s*\(", build=False),
    _s("flow.xss", "py", r"\brender_template_string\s*\("),
    _s("flow.xss", "java", r"\.getWriter\(\)\.(?:print|println|write)\s*\(", args="all"),
    _s("flow.xss", "go", r"\btemplate\.(?:HTML|JS|URL)\s*\(|\bfmt\.Fprint\w*\s*\(\s*w\b", args="all"),
    _s("flow.xss", "php", r"^\s*(?:echo|print)\b", args="all"),
    _s("flow.xss", "rb", r"\.html_safe\b|(?<![\w.])raw\s*\(?|<%==", args="all"),
    # Deserialization
    _s(
        "flow.insecure-deserialization",
        "js",
        r"\b(?:serialize|serialijse|nodeSerialize)\.unserialize\s*\(|\bunserialize\s*\(",
        args="all",
    ),
    _s(
        "flow.insecure-deserialization",
        "py",
        r"\b(?:pickle|cPickle|dill|shelve|jsonpickle|marshal)\.(?:loads?|decode|open)\s*\(|\byaml\.(?:load|unsafe_load|load_all)\s*\(",
        args="all",
        needs=r"^(?!.*Loader\s*=\s*(?:yaml\.)?(?:Safe|Base)Loader)",
    ),
    _s(
        "flow.insecure-deserialization",
        "java",
        r"\bnew\s+ObjectInputStream\s*\(|\bXMLDecoder\s*\(|\.fromXML\s*\(",
        args="all",
    ),
    _s("flow.insecure-deserialization", "php", r"(?<![\w>:$])unserialize\s*\(", args="all"),
    _s(
        "flow.insecure-deserialization",
        "rb",
        r"\b(?:Marshal\.load|YAML\.load|Psych\.load|YAML\.unsafe_load)\s*\(",
        args="all",
    ),
]

# --- configuration / pattern rules (no taint) ----------------------------------------------------------------
PATTERNS: list[tuple[str, frozenset[str], re.Pattern[str]]] = [
    (
        "flow.nosql-injection",
        frozenset({"js", "py", "php"}),
        re.compile(
            r"""["']?\$where["']?\s*[:=]>?\s*(?:`[^`]*\$\{|f["'][^"']*\{|["'][^"'\n]*["']\s*(?:\+|\.)\s*[$\w]|[$\w.]+\s*(?:\+|\.)\s*["'])"""
        ),
    ),
    (
        "flow.autoescape-off",
        frozenset({"js", "py", "rb", "php", "java", "go", "tpl", "cfg"}),
        re.compile(
            r"""\bautoescape["']?\s*[:=]\s*(?:false|False|0)\b|\{%-?\s*autoescape\s+(?:false|off)\b|\bnoEscape["']?\s*:\s*true\b"""
            r"""|\bescapeMarkup["']?\s*:\s*false\b|\bautoEscape\(\s*false\s*\)"""
        ),
    ),
    (
        "flow.csrf-disabled",
        frozenset({"py"}),
        re.compile(
            r"(?m)^\s*(?:@csrf_exempt\b|WTF_CSRF_ENABLED\s*=\s*False\b|\bCSRF_ENABLED\s*=\s*False\b|@csrf\.exempt\b)"
        ),
    ),
    (
        "flow.csrf-disabled",
        frozenset({"java"}),
        re.compile(
            r"\.csrf\(\)\s*\.disable\(\)|\.csrf\(\s*\w+\s*->\s*\w+\.disable\(\)\s*\)|\.csrf\(\s*AbstractHttpConfigurer::disable\s*\)"
        ),
    ),
    (
        "flow.csrf-disabled",
        frozenset({"rb"}),
        re.compile(r"\bskip_(?:before|around)_action\s+:verify_authenticity_token\b|\bskip_forgery_protection\b"),
    ),
    (
        "flow.csrf-disabled",
        frozenset({"cfg"}),
        re.compile(r"(?i)\bcsrf[._-]?(?:enabled|protection)\b\s*[:=]\s*false\b"),
    ),
    (
        "flow.jwt-unverified",
        frozenset({"js", "py", "java", "go", "rb", "php"}),
        re.compile(
            r"""algorithms["']?\s*[:=]\s*\[[^\]]*["']none["']|\bJWT\.decode\([^)]*,\s*nil\s*,\s*false|\bParseUnverified\s*\("""
            r"""|\.parseClaimsJwt\s*\(|["']verify_signature["']\s*:\s*False|\bjwt\.decode\([^)]*\bverify\s*=\s*False"""
            r"""|\bignoreSignature\s*:\s*true|\.decode\(\s*\w+\s*,\s*verify\s*=\s*False"""
        ),
    ),
    (
        "flow.tls-unverified",
        frozenset({"java", "php", "rb", "py", "js", "go"}),
        re.compile(
            r"\bNoopHostnameVerifier\b|\bALLOW_ALL_HOSTNAME_VERIFIER\b|\bsetHostnameVerifier\(\s*\(?[\w\s,]*\)?\s*->\s*true"
            r"|\bTrustAllCerts?\b|\bInsecureTrustManagerFactory\b|CURLOPT_SSL_VERIFYPEER\s*,\s*(?:false|0)\b"
            r"|CURLOPT_SSL_VERIFYHOST\s*,\s*(?:false|0)\b|\bVERIFY_NONE\b|\bssl\._create_unverified_context\b"
            r"|\bverify_mode\s*=\s*ssl\.CERT_NONE|\bcheck_hostname\s*=\s*False|\bverify\s*=\s*False\b"
            r"|\brejectUnauthorized\s*:\s*false\b|\bInsecureSkipVerify\s*:\s*true\b"
        ),
    ),
    (
        "flow.weak-cipher",
        frozenset({"js", "py", "java", "go", "rb", "php"}),
        re.compile(
            r"""["'](?:AES|DES|DESede|Blowfish)/ECB/|\bMODE_ECB\b|["']aes-\d+-ecb["']|\bNewECB\w*\(|\bcrypto\.createCipher\s*\("""
            r"""|Cipher\.getInstance\(\s*["'](?:AES|DES|DESede|RC4|RC2)["']\s*\)|["'](?:des-ede|des-cbc|rc4|rc2)["']|\bARC4\.new\("""
        ),
    ),
]
WEAK_HASH = re.compile(
    r"""(?i)\b(?:md5|sha1)\s*\(|createHash\(\s*["'](?:md5|sha1)["']|hashlib\.(?:md5|sha1)\(|MessageDigest\.getInstance\(\s*["'](?:MD5|SHA-?1)["']"""
    r"""|Digest::(?:MD5|SHA1)|\b(?:md5|sha1)\.(?:New|Sum)\("""
)
PASSWORDISH = re.compile(r"(?i)passw|\bpwd\b|passwd")

CORS_ANY = re.compile(
    r"""(?i)\borigin["']?\s*:\s*(?:["']\*["']|true\b)|allow_origins\s*=\s*\[\s*["']\*["']|Access-Control-Allow-Origin["']?\s*[,:=]\s*["']\*"""
    r"""|\bCORS_(?:ORIGIN_ALLOW_ALL|ALLOW_ALL_ORIGINS)\s*=\s*True|allowedOrigins?\(\s*["']\*["']|\bAllowAllOrigins\s*:\s*true|origins\s*=\s*["']\*["']"""
    r"""|AllowOrigins\s*:\s*\[\]string\{\s*["']\*["']|Access-Control-Allow-Origin["']?\s*[,:=]\s*(?:req|request|r)\.(?:headers?|Header)"""
)
CORS_CREDS = re.compile(
    r"""(?i)\bcredentials["']?\s*:\s*true|allow_credentials\s*=\s*True|supports_credentials\s*=\s*True|Access-Control-Allow-Credentials["']?\s*[,:=]\s*["']?true"""
    r"""|allowCredentials\(\s*true|\bAllowCredentials\s*:\s*true|CORS_ALLOW_CREDENTIALS\s*=\s*True|setAllowCredentials\(\s*true"""
)

# Hard-coded secrets: `<key containing secret/password/token> [:=] "literal"`.
SECRET_NAME_RE = r"""[\w.-]*(?:secret|passw(?:or)?d|pwd|token|api[_-]?key|apikey|private[_-]?key|signing[_-]?key|crypto[_-]?key|encryption[_-]?key|auth[_-]?key)[\w.-]*"""  # noqa: S105 - a regex, not a credential
SECRET_CODE = re.compile(
    r"""(?i)(?P<key>["']?""" + SECRET_NAME_RE + r"""["']?)\s*(?:=>|:=|[:=])\s*(?P<q>["'])(?P<val>[^"'\n]{6,})(?P=q)"""
)
SECRET_CFG = re.compile(
    r"""(?im)^\s*(?:export\s+)?(?P<key>"""
    + SECRET_NAME_RE
    + r""")\s*[:=]\s*(?P<q>["']?)(?P<val>[^"'\s#][^"'\s#]{5,})(?P=q)\s*(?:#.*)?$"""
)
SCOPE_LIKE = re.compile(r"^[a-z][a-z_]*[:.][a-z_.:*]+$|^[a-z]+$")
SECRET_NAME_RE_SKIP = re.compile(
    r"(?i)(?:url|uri|endpoint|path|file|field|name|type|header|label|placeholder|regex|pattern|length|min|max|policy"
    r"|reset|expir|encryption$|method$|algorithm|mode$|ttl|timeout|count|prefix|env|var|hint|hash|salt_rounds|confirm|input|param|id$|ids$|enabled|required)"
)
PLACEHOLDER = re.compile(
    r"(?i)^(?:x+|\*+|\.+|-+|changeme|change_me|change-me|replace\w*|todo|tbd|none|null|nil|undefined|secret|password"
    r"|token|example\w*|placeholder|dummy|fake\w*|test\w*|sample\w*|default|redacted|your[\w-]*|my[_-]?secret\w*)$"
    r"|^[<{\[$%]|\$\{|\{\{|%\(|^env[:(]|process\.env|os\.environ|getenv|(?-i:^[A-Z][A-Z0-9_]+$)|://|^/|\s"
    r"|example|placeholder|changeme|xxxx|\*\*\*"
)
SECRET_SKIP_PATH = re.compile(r"(^|/)\.github/")
COMPOSE_PATH = re.compile(r"(^|/)(?:docker-)?compose[\w.-]*\.ya?ml$")
# Languages only scanned for hard-coded secrets (C# `const string`, Scala/Swift/Rust/Dart constants).
SECRET_ONLY_EXT = {".cs", ".scala", ".swift", ".rs", ".dart", ".groovy"}
# Settings files whose secrets sit in JSON keys or connection strings (appsettings*.json, web.config).
APP_CONFIG_EXT = {".json", ".xml", ".config"}
SECRET_EXTS = (
    {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".py", ".java", ".kt", ".go", ".php", ".rb"}
    | CONFIG_EXT
    | SECRET_ONLY_EXT
    | APP_CONFIG_EXT
)
CODE_SECRET_EXTS = set(LANG_BY_EXT) | SECRET_ONLY_EXT
# `Password=...;` / `pwd=...` inside a connection string (JSON, XML, YAML, properties).
CONN_PASSWORD = re.compile(r"""(?i)(?<![\w])(?P<key>password|pwd)\s*=\s*(?P<val>[^;"'\s<>&]{4,})""")
# Compose `environment:` entries: list form `- KEY=value` and map form `KEY: value`.
COMPOSE_ENV = re.compile(
    r"""(?im)^\s*(?:-\s*)?["']?(?P<key>"""
    + SECRET_NAME_RE
    + r""")\s*(?:=|:\s)\s*(?P<q>["']?)(?P<val>[^"'\s#]{4,})(?P=q)\s*$"""
)
# Local / Docker / development configuration: findings there are reported at low severity.
DEV_CONFIG_PATH = re.compile(
    r"(?i)(^|/)(?:docker-)?compose[\w.-]*\.ya?ml$|(^|/)\.devcontainer/|(^|/)(docker|local|dev)/"
    r"|[._-](?:dev|development|local|docker|test|testing|ci)(?:\.[\w-]+)?\.(?:json|ya?ml|properties|config|env|toml|ini)$"
)
JSON_KEY_SKIP = re.compile(r"(?i)^(?:\$schema|version)$")
APP_CONFIG_NAME = re.compile(
    r"(?i)(^|/)(?:appsettings[\w.-]*\.json|[\w.-]*settings[\w.-]*\.(?:json|xml)|(?:web|app)[\w.-]*\.config"
    r"|secrets?[\w.-]*\.json|credentials?[\w.-]*\.json|config(?:uration)?[\w.-]*\.(?:json|xml)"
    r"|(?:persistence|context|hibernate\.cfg|server|standalone)\.xml)$"
)

CSRF_ACTIVE = re.compile(
    r"\b(?:csrf|csurf|lusca|csrfProtection|doubleCsrf|csrfSync)\b\s*\(|require\(\s*['\"]csurf['\"]|from\s+['\"]csurf['\"]"
)
CSRF_COMMENTED = re.compile(
    r"app\.use\(\s*(?:csrf|csurf|lusca\.csrf|csrfProtection)\s*\(|require\(\s*['\"]csurf['\"]\s*\)"
)


def _ext(path: str) -> str:
    base = posixpath.basename(path)
    if base.startswith(".env"):
        return ".env"
    return posixpath.splitext(base)[1].lower()


def strip_comments(text: str, lang: str) -> str:
    """Blank out comments (preserving offsets and newlines) while respecting string literals."""
    hash_c = lang in {"py", "rb", "php", "cfg"}
    slash_c = lang in {"js", "java", "go", "php"}
    out = list(text)
    i, n = 0, len(text)
    quote: str | None = None
    while i < n:
        c = text[i]
        if quote:
            if c == "\\":
                i += 2
                continue
            if c == quote or (c == "\n" and quote in "'\"" and lang != "py"):
                quote = None
            i += 1
            continue
        if c in "'\"" or (c == "`" and lang in {"js", "go"}):
            if lang == "py" and text.startswith(c * 3, i):
                end = text.find(c * 3, i + 3)
                i = n if end < 0 else end + 3
                continue
            quote = c
            i += 1
            continue
        end = -1
        if (hash_c and c == "#") or (slash_c and text.startswith("//", i)):
            end = text.find("\n", i)
            end = n if end < 0 else end
        elif slash_c and text.startswith("/*", i):
            end = text.find("*/", i + 2)
            end = n if end < 0 else end + 2
        if end >= 0:
            for j in range(i, end):
                if out[j] != "\n":
                    out[j] = " "
            i = end
            continue
        i += 1
    return "".join(out)


def _call_args(stmt: str, start: int) -> str:
    """Text inside the parentheses opened at or after `start` (best effort; the rest of the line otherwise)."""
    p = stmt.find("(", start)
    if p < 0 or stmt[start:p].strip(" ?") not in ("",):
        return stmt[start:]
    depth = 0
    for j in range(p, len(stmt)):
        if stmt[j] in "([{":
            depth += 1
        elif stmt[j] in ")]}":
            depth -= 1
            if depth == 0:
                return stmt[p + 1 : j]
    return stmt[p + 1 :]


def _first_arg(args: str) -> str:
    depth = 0
    quote = None
    for j, c in enumerate(args):
        if quote:
            if c == quote:
                quote = None
            continue
        if c in "'\"`":
            quote = c
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif c == "," and depth == 0:
            return args[:j]
    return args


def _nth_arg(args: str, n: int) -> str:
    for _ in range(n):
        first = _first_arg(args)
        if len(first) >= len(args):
            return ""
        args = args[len(first) + 1 :]
    return _first_arg(args)


AUTOESCAPED = re.compile(r"\s*(?:flask\.)?(?:render_template|render|render_to_response|TemplateResponse|jsonify)\s*\(")
BUILD = re.compile(
    r"\+|`[^`]*\$\{|\bf[\"']|%\s*[\w(]|\.format\(|#\{|[\"'][^\"']*\$\w|\.\s*\$|\bconcat\(|Sprintf|String\.format|\.join\("
)
FIXED_URL = re.compile(r"""^\s*(?:[`"']|f["'])(?:https?://[^/"'`$\{]+/|/(?!/))""")


SQL_TEXT = re.compile(
    r"""(?i)["'`][^"'`]*\b(?:select\s.+\sfrom|insert\s+into|update\s+\w+\s+set|delete\s+from|where\s|order\s+by)\b"""
)
STRING_LIT = re.compile(r"""`(?:\\.|[^`\\])*`|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'""")
INTERP = re.compile(r"\$\{[^}]*\}|#\{[^}]*\}|\{[^}]*\}|\$\w+(?:->\w+|\[[^\]]*\])*")


def code_only(expr: str) -> str:
    """Replace string literals by their interpolated parts so identifiers inside plain text don't count."""
    return STRING_LIT.sub(lambda m: " " + " ".join(INTERP.findall(m.group(0))) + " ", expr)


class _Taint:
    def __init__(self, lang: str):
        self.lang = lang
        self.src = re.compile(SOURCES[lang])
        self.vars: dict[str, int] = {}
        self.sql_vars: set[str] = set()  # tainted variables holding a string-built SQL statement

    def reset(self) -> None:
        self.vars.clear()
        self.sql_vars.clear()

    def expire(self, ln: int) -> None:
        self.vars = {k: v for k, v in self.vars.items() if ln - v <= TAINT_TTL}

    def tainted(self, expr: str) -> bool:
        expr = code_only(expr)
        if self.src.search(expr):
            return True
        if not self.vars:
            return False
        names = {m.group(0) for m in IDENT.finditer(expr)}
        return any(v in names for v in self.vars)

    def add(self, names: list[str], ln: int) -> None:
        for name in names:
            if name and name not in {"this", "self", "const", "let", "var"}:
                self.vars[name] = ln

    def assign(self, line: str, ln: int) -> None:
        m = ASSIGN.match(line)
        if not m:
            return
        lhs, rhs = m.group("lhs"), m.group("rhs")
        names = [i.group(0) for i in IDENT.finditer(lhs)] if lhs[0] in "{[" or "," in lhs else [lhs.split(".")[-1]]
        if lhs[0] == "{":  # `{ a: b }` destructuring binds b
            names = [p.split(":")[-1].split("=")[0].strip() for p in lhs.strip("{} ").split(",")]
        if self.tainted(rhs) and not re.match(r"\s*(?:await\s+)?" + SANITIZERS.pattern, rhs):
            self.add(names, ln)
            if SQL_TEXT.search(rhs) or (len(names) == 1 and names[0] in self.sql_vars and BUILD.search(rhs)):
                self.sql_vars.update(names)
        else:
            for name in names:
                self.vars.pop(name, None)
                self.sql_vars.discard(name)


def _evidence(meta: Meta, path: str, ln: int, snip: str) -> dict[str, object]:
    return {
        "type": "code",
        "path": path,
        "line": ln,
        "snippet": snip,
        "cwe": meta.cwe,
        "owasp": OWASP[meta.owasp],
    }


def _scan_taint(path: str, lang: str, text: str, code: str, add: AddFn) -> None:
    taint = _Taint(lang)
    boundary = FUNC_BOUNDARY[lang]
    lines = code.split("\n")
    pending_route_vars: list[str] = []
    for idx, line in enumerate(lines):
        ln = idx + 1
        if not line.strip():
            continue
        if boundary.search(line):
            taint.reset()
            if pending_route_vars:
                taint.add(pending_route_vars, ln)
                pending_route_vars = []
        taint.expire(ln)
        if lang == "py" and re.search(r"@\w+\.(?:route|get|post|put|delete|patch)\(", line):
            pending_route_vars = FLASK_ROUTE_VARS.findall(line)
        if (
            lang == "py"
            and re.match(r"\s*(?:async\s+)?def\s", line)
            and re.search(r"\(\s*(?:self\s*,\s*)?request\b", line)
        ):
            pass  # Django views: request.* sources are matched directly
        if lang in PARAM_SOURCES:
            taint.add(PARAM_SOURCES[lang].findall(line), ln)
        # statement = this line plus continuation lines while parentheses are open (max 5)
        stmt = line
        depth = line.count("(") - line.count(")")
        k = idx + 1
        while depth > 0 and k < len(lines) and k <= idx + 5:
            stmt += " " + lines[k].strip()
            depth += lines[k].count("(") - lines[k].count(")")
            k += 1
        for sink in SINKS:
            if lang not in sink.langs:
                continue
            m = sink.pattern.search(stmt)
            if not m or m.start() >= len(line):
                continue
            if sink.rule == "flow.nosql-injection" and not MONGO_CONTEXT.search(code):
                continue
            if sink.needs is not None and not sink.needs.search(stmt):
                continue
            if sink.rule == "flow.nosql-injection" or (sink.rule == "flow.xss" and lang in {"php", "rb"}):
                arg = stmt[m.end() :]
            elif m.group(0).rstrip().endswith("(") or m.group(0).endswith("?"):
                args = _call_args(stmt, m.end() - 1 if m.group(0).rstrip().endswith("(") else m.end())
                if sink.args == "nth":
                    arg = _nth_arg(args, sink.arg_index)
                else:
                    arg = _first_arg(args) if sink.args == "first" else args
            else:
                arg = stmt[m.end() :]
            if not taint.tainted(arg) or SANITIZERS.search(arg):
                continue
            if sink.rule == "flow.xss" and lang == "py" and AUTOESCAPED.match(arg):
                continue  # Jinja/Django templates escape their context values
            if sink.build and not BUILD.search(arg):
                continue
            if sink.rule == "flow.sql-injection" and not (
                (BUILD.search(arg) and SQL_TEXT.search(arg))
                or (arg.strip() in taint.sql_vars)
                or (lang == "rb" and "#{" in arg)
            ):
                continue
            if sink.abs_url_ok and FIXED_URL.match(_first_arg(arg) if sink.args == "all" else arg):
                continue
            add(sink.rule, path, ln, snippet(text, ln))
        taint.assign(line, ln)


MONGO_CONTEXT = re.compile(r"(?i)mongo|\.collection\(|\bSchema\(|\.findOne\(|\.aggregate\(|\.find\(\s*\{")


def _scan_patterns(path: str, lang: str, text: str, code: str, add: AddFn) -> None:
    for rule, langs, pat in PATTERNS:
        if lang not in langs or (rule == "flow.nosql-injection" and not MONGO_CONTEXT.search(code)):
            continue
        for m in pat.finditer(code):
            ln = code.count("\n", 0, m.start()) + 1
            add(rule, path, ln, snippet(text, ln))
    if lang in LANG_BY_EXT.values():
        for m in WEAK_HASH.finditer(code):
            ln = code.count("\n", 0, m.start()) + 1
            lo = max(0, ln - 2)
            window = "\n".join(code.split("\n")[lo : ln + 1])
            if PASSWORDISH.search(window):
                add("flow.weak-password-hash", path, ln, snippet(text, ln))
        for m in CORS_ANY.finditer(code):
            ln = code.count("\n", 0, m.start()) + 1
            lines = code.split("\n")
            window = "\n".join(lines[max(0, ln - 12) : ln + 12])
            if CORS_CREDS.search(window):
                add("flow.cors-credentials", path, ln, snippet(text, ln))
    if lang == "js" and CSRF_COMMENTED.search(text) and not CSRF_ACTIVE.search(code):
        # csurf/lusca is only referenced inside comments: protection was switched off.
        for m in CSRF_COMMENTED.finditer(text):
            if not CSRF_COMMENTED.search(code, m.start(), m.end()):
                ln = text.count("\n", 0, m.start()) + 1
                add("flow.csrf-disabled", path, ln, snippet(text, ln))
                break
    if lang == "py" and posixpath.basename(path) == "settings.py" and re.search(r"(?m)^MIDDLEWARE\s*=", code):
        if "CsrfViewMiddleware" in text and "CsrfViewMiddleware" not in code:
            ln = text.count("\n", 0, text.index("CsrfViewMiddleware")) + 1
            add("flow.csrf-disabled", path, ln, snippet(text, ln))


def _secret_rule(path: str, ext: str) -> str:
    """Severity tier for a secret found in this file: code high, app config medium, dev/docker config low."""
    if DEV_CONFIG_PATH.search(path):
        return "flow.hardcoded-secret-dev"
    if ext in CODE_SECRET_EXTS or ext == ".env":
        return "flow.hardcoded-secret"
    if ext in APP_CONFIG_EXT:
        return "flow.hardcoded-secret-config"
    return "flow.hardcoded-secret"


def _scan_secrets(path: str, ext: str, text: str, code: str, add: AddFn) -> None:
    rule = _secret_rule(path, ext)
    if COMPOSE_PATH.search(path):
        pats = [COMPOSE_ENV, CONN_PASSWORD]
    elif ext in CONFIG_EXT:
        pats = [SECRET_CFG, CONN_PASSWORD]
    elif ext in APP_CONFIG_EXT:
        pats = [SECRET_CODE, CONN_PASSWORD]
    else:
        pats = [SECRET_CODE]
    for pat in pats:
        for m in pat.finditer(code):
            key, val = m.group("key").strip("\"' "), m.group("val")
            if JSON_KEY_SKIP.match(key):
                continue
            if pat is not CONN_PASSWORD and SECRET_NAME_RE_SKIP.search(key.split(".")[-1]):
                continue
            if re.sub(r"[\W_]", "", val).lower() == re.sub(r"[\W_]", "", key.split(".")[-1]).lower():
                continue  # value names the key itself (`ChangePassword => "ChangePassword"`), not a secret
            if PLACEHOLDER.search(val) or len(set(val)) < 4 or SCOPE_LIKE.match(val):
                continue
            if re.search(r"(?i)token_?key$|_key_name$", key) or not plausible_secret(key, val):
                continue
            ln = code.count("\n", 0, m.start("val")) + 1
            line = snippet(text, ln, max_len=400)
            if len(line) >= 400 and pat is not CONN_PASSWORD:  # minified / generated one-liners
                continue
            add(rule, path, ln, line.replace(val, "[redacted]")[:200])


def scan(snap: Snapshot) -> list[RawFinding]:
    hits: dict[str, list[dict[str, object]]] = {}
    suppressed: dict[str, list[dict[str, object]]] = {}
    seen: set[tuple[str, str, int]] = set()
    current = {"text": ""}

    def add(rule: str, path: str, ln: int, snip: str) -> None:
        key = (rule, path, ln)
        bucket = suppressed if suppressed_at(current["text"], ln) else hits
        if key in seen or len(bucket.get(rule, [])) >= MAX_PER_RULE:
            return
        seen.add(key)
        bucket.setdefault(rule, []).append(_evidence(META[rule], path, ln, snip))

    for f in snap.text_files():
        assert f.text is not None
        if SKIP_PATH.search(f.path) or nonprod_reason(f.path) or len(f.text) / (f.text.count("\n") + 1) > 300:
            continue  # tests/fixtures/docs/migrations and minified or generated bundles
        current["text"] = f.text
        ext = _ext(f.path)
        lang = LANG_BY_EXT.get(ext)
        code = f.text
        if lang:
            code = strip_comments(f.text, lang)
            _scan_taint(f.path, lang, f.text, code, add)
            _scan_patterns(f.path, lang, f.text, code, add)
        elif ext in TEMPLATE_EXT:
            _scan_patterns(f.path, "tpl", f.text, f.text, add)
        elif ext in CONFIG_EXT:
            code = strip_comments(f.text, "cfg")
            _scan_patterns(f.path, "cfg", f.text, code, add)
        elif ext in SECRET_ONLY_EXT:
            code = strip_comments(f.text, "java")
        elif ext not in APP_CONFIG_EXT or not APP_CONFIG_NAME.search(f.path) or snap.excluded_reason(f):
            continue
        if ext in SECRET_EXTS and not SECRET_SKIP_PATH.search(f.path):
            _scan_secrets(f.path, ext, f.text, code, add)
    out = []
    for group, sev_override in ((hits, None), (suppressed, "info")):
        for rid, ev in group.items():
            meta = META[rid]
            n = len(ev)
            where = f" Found in {n}{'+' if n >= MAX_PER_RULE else ''} places." if n > 1 else ""
            desc = f"{meta.description} ({meta.cwe}, OWASP {OWASP[meta.owasp]}).{where}"
            title, rule_id = meta.title, rid
            if sev_override:
                desc += f" All locations are {SUPPRESSED_NOTE} (//nolint, # nosec or NOSONAR); verify the waiver."
                title, rule_id = f"{meta.title} ({SUPPRESSED_NOTE})", f"{rid}-suppressed"
                for e in ev:
                    e["note"] = SUPPRESSED_NOTE
            out.append(
                RawFinding(
                    "security",
                    sev_override or meta.severity,
                    title,
                    desc,
                    meta.fix,
                    rule_id,
                    ev,
                    "S" if n < 5 else "M",
                    confidence=0.8,
                )
            )
    return out
