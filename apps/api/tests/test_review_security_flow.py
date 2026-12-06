"""Source -> sink security rules (security_flow). Fixtures are tiny, hand-written; secret-looking values are
assembled at runtime so no credential-like literal lives in this file."""

from __future__ import annotations

import pytest

from acf.domains.review.analyzers import security_flow
from acf.domains.review.analyzers.base import FileEntry, Snapshot


def snap_of(files: dict[str, str]) -> Snapshot:
    s = Snapshot()
    for path, text in files.items():
        s.files[path] = FileEntry(path, len(text), text)
    return s


def hits(files: dict[str, str]) -> dict[str, list[tuple[str, int]]]:
    out: dict[str, list[tuple[str, int]]] = {}
    for f in security_flow.scan(snap_of(files)):
        out[f.rule_id] = [(str(e["path"]), int(e["line"])) for e in f.evidence]  # type: ignore[call-overload]
    return out


def fake_secret() -> str:
    return "".join(["q7", "Zr", "Lp", "93", "vK", "w2"])


# --- the six NodeGoat-shaped true positives -----------------------------------------------------------------
NODEGOAT_LIKE = {
    "app/data/alloc-dao.js": (
        "function AllocDAO(db) {\n"
        "  const col = db.collection('allocations');\n"
        "  this.get = (userId, threshold, cb) => {\n"
        "    const q = {\n"
        "      $where: `this.userId == ${userId} && this.stocks > '${threshold}'`\n"
        "    };\n"
        "    col.find(q).toArray(cb);\n"
        "  };\n"
        "}\n"
    ),
    "app/routes/research.js": (
        "const needle = require('needle');\n"
        "this.show = (req, res) => {\n"
        "  if (req.query.symbol) {\n"
        "    const url = req.query.url + req.query.symbol;\n"
        "    return needle.get(url, (err, r, body) => res.send(body));\n"
        "  }\n"
        "};\n"
    ),
    "app/routes/index.js": (
        "app.get('/learn', isLoggedIn, (req, res) => {\n  return res.redirect(req.query.url);\n});\n"
    ),
    "server.js": (
        "// const csrf = require('csurf');\n"
        "const swig = require('swig');\n"
        "app.use(session({ secret: config.cookieSecret }));\n"
        "/*\napp.use(csrf());\n*/\n"
        "swig.setDefaults({\n  autoescape: false\n});\n"
    ),
}


def test_nodegoat_like_patterns_all_detected():
    files = dict(NODEGOAT_LIKE)
    files["config/env/all.js"] = f'module.exports = {{\n  port: 4000,\n  cookieSecret: "{fake_secret()}",\n}};\n'
    h = hits(files)
    assert ("app/data/alloc-dao.js", 5) in h["flow.nosql-injection"]
    assert ("app/routes/research.js", 5) in h["flow.ssrf"]
    assert h["flow.open-redirect"] == [("app/routes/index.js", 2)]
    assert ("server.js", 8) in h["flow.autoescape-off"]
    assert h["flow.csrf-disabled"][0][0] == "server.js"
    assert ("config/env/all.js", 3) in h["flow.hardcoded-secret"]


def test_findings_carry_cwe_owasp_and_redact_secrets():
    value = fake_secret()
    findings = security_flow.scan(snap_of({"config/app.py": f'SECRET_KEY = "{value}"\n'}))
    (f,) = findings
    ev = f.evidence[0]
    assert ev["cwe"] == "CWE-798" and str(ev["owasp"]).startswith("A07")
    assert value not in str(ev["snippet"]) and "[redacted]" in str(ev["snippet"])
    assert value not in f.description
    assert "CWE-798" in f.description and f.recommendation


@pytest.mark.parametrize(
    ("path", "code", "rule"),
    [
        # SQL
        (
            "a.js",
            "app.get('/u', (req, res) => {\n  db.query(`SELECT * FROM u WHERE id = ${req.params.id}`);\n});\n",
            "flow.sql-injection",
        ),
        (
            "views.py",
            "def v(request):\n    name = request.GET.get('n')\n"
            "    q = \"SELECT * FROM t WHERE n = '%s'\" % name\n    cursor.execute(q)\n",
            "flow.sql-injection",
        ),
        (
            "R.java",
            'public R get(HttpServletRequest request) {\n  String id = request.getParameter("id");\n'
            '  stmt.executeQuery("SELECT * FROM t WHERE id=" + id);\n}\n',
            "flow.sql-injection",
        ),
        (
            "h.go",
            'func h(w http.ResponseWriter, r *http.Request) {\n\tid := r.URL.Query().Get("id")\n'
            '\tdb.Query("SELECT * FROM t WHERE id=" + id)\n}\n',
            "flow.sql-injection",
        ),
        (
            "q.php",
            "<?php\n$id = $_GET['id'];\nmysqli_query($c, \"SELECT * FROM t WHERE id=$id\");\n",
            "flow.sql-injection",
        ),
        ("u_controller.rb", "def show\n  User.where(\"name = '#{params[:name]}'\")\nend\n", "flow.sql-injection"),
        # command / code
        (
            "c.js",
            "app.post('/x', (req, res) => {\n  child_process.exec('ping ' + req.body.host);\n});\n",
            "flow.command-injection",
        ),
        (
            "c.py",
            "def v():\n    h = request.args['h']\n    subprocess.run('ping ' + h, shell=True)\n",
            "flow.command-injection",
        ),
        (
            "c.go",
            'func h(c *gin.Context) {\n\tx := c.Query("x")\n\texec.Command("sh", "-c", x)\n}\n',
            "flow.command-injection",
        ),
        ("e.js", "app.post('/x', (req, res) => {\n  const v = eval(req.body.v);\n});\n", "flow.code-injection"),
        # SSRF / redirect / path
        ("s.py", "def v():\n    url = request.args.get('url')\n    return requests.get(url).text\n", "flow.ssrf"),
        ("r.py", "def v():\n    return redirect(request.args.get('next'))\n", "flow.open-redirect"),
        ("p.js", "app.get('/f', (req, res) => {\n  res.sendFile(req.query.name);\n});\n", "flow.path-traversal"),
        (
            "p.py",
            "def v():\n    fn = request.args['f']\n    return open('/data/' + fn).read()\n",
            "flow.path-traversal",
        ),
        (
            "P.java",
            "public byte[] get(@RequestParam String name) {\n"
            '  return Files.readAllBytes(Paths.get("/data", name));\n}\n',
            "flow.path-traversal",
        ),
        # XSS / deserialization
        ("x.py", "def v():\n    return mark_safe(request.GET['bio'])\n", "flow.xss"),
        ("x.js", "app.get('/h', (req, res) => {\n  res.send('<h1>' + req.query.name + '</h1>');\n});\n", "flow.xss"),
        ("t.html", "{% autoescape false %}{{ body }}{% endautoescape %}\n", "flow.autoescape-off"),
        ("d.py", "def v():\n    return pickle.loads(request.data)\n", "flow.insecure-deserialization"),
        ("d.php", "<?php\n$o = unserialize($_COOKIE['s']);\n", "flow.insecure-deserialization"),
        # config rules
        ("v.py", "@csrf_exempt\ndef hook(request):\n    pass\n", "flow.csrf-disabled"),
        ("Sec.java", "http.csrf().disable();\n", "flow.csrf-disabled"),
        ("a_controller.rb", "skip_before_action :verify_authenticity_token\n", "flow.csrf-disabled"),
        ("cors.js", "app.use(cors({\n  origin: '*',\n  credentials: true,\n}));\n", "flow.cors-credentials"),
        ("j.rb", "payload = JWT.decode(token, nil, false)\n", "flow.jwt-unverified"),
        ("j.js", "jwt.verify(t, k, { algorithms: ['HS256', 'none'] });\n", "flow.jwt-unverified"),
        (
            "h.py",
            "def set_pw(user, password):\n    user.pw = hashlib.md5(password.encode()).hexdigest()\n",
            "flow.weak-password-hash",
        ),
        ("C.java", 'Cipher c = Cipher.getInstance("AES/ECB/PKCS5Padding");\n', "flow.weak-cipher"),
        ("t.php", "<?php\ncurl_setopt($ch, CURLOPT_SSL_VERIFYPEER, false);\n", "flow.tls-unverified"),
    ],
)
def test_true_positives(path, code, rule):
    assert rule in hits({path: code}), hits({path: code})


@pytest.mark.parametrize(
    ("path", "code"),
    [
        # parameterised / ORM queries with request input
        ("a.js", "app.get('/u', (req, res) => {\n  db.query('SELECT * FROM u WHERE id = $1', [req.params.id]);\n});\n"),
        (
            "o.py",
            "def v(request):\n    key = request.headers.get('k')\n    session.execute(select(T).where(T.key == key))\n",
        ),
        ("u_controller.rb", "def show\n  User.where(name: params[:name])\nend\n"),
        # no user input
        ("c.js", "child_process.exec('ls -la');\nconst q = db.query(`SELECT * FROM t WHERE id = ${CONST_ID}`);\n"),
        ("s.py", "def v():\n    return requests.get(settings.API_URL).json()\n"),
        # fixed host / relative redirects, sanitised input
        ("s2.js", "app.get('/s', (req, res) => {\n  axios.get(`https://api.example.com/v1/${req.query.id}`);\n});\n"),
        (
            "r.js",
            "app.get('/l', (req, res) => {\n  res.redirect('/login?next=' + encodeURIComponent(req.query.n));\n});\n",
        ),
        ("p.py", "def v():\n    fn = secure_filename(request.args['f'])\n    return open(fn).read()\n"),
        # identifiers inside string literals are not taint
        ("f.py", 'def v(error: str = Query(None)):\n    return RedirectResponse(f"{web}?error=bad")\n'),
        # commented-out or safe config
        ("cfg.js", "// autoescape: false\nswig.setDefaults({ autoescape: true });\n"),
        ("srv.js", "const csrf = require('csurf');\n// old: app.use(csrf())\napp.use(csrf());\n"),
        ("cors.js", "app.use(cors({ origin: '*' }));\n"),
        ("y.py", "def v():\n    return yaml.load(request.data, Loader=yaml.SafeLoader)\n"),
        ("hash.py", "etag = hashlib.md5(body).hexdigest()\n"),
        # placeholder / reference secrets
        (
            "settings.py",
            'SECRET_KEY = os.environ["SECRET_KEY"]\nDB_PASSWORD = "changeme"\nAPI_TOKEN = "${API_TOKEN}"\n',
        ),
        ("app.yml", "db:\n  password: ${DB_PASSWORD}\n  password_encryption: scram-sha-256\n"),
        ("api.ts", 'const TOKEN_KEY = "acf_token";\nconst PERM = { apikey: "apikeys:manage" };\n'),
        # Socrata-style $where (not MongoDB)
        ("parks.ts", "const p = new URLSearchParams({ $where: `date >= '${today}'` });\nawait fetch(u + p);\n"),
        # tests are skipped
        ("tests/test_x.py", "def t():\n    os.system(request.args['c'])\n"),
    ],
)
def test_no_false_positives(path, code):
    assert hits({path: code}) == {}


def test_secret_in_env_file_redacted_and_test_paths_skipped():
    value = fake_secret()
    h = security_flow.scan(snap_of({".env": f"JWT_SECRET={value}\n", "tests/.env": f"JWT_SECRET={value}\n"}))
    assert [(e["path"], e["line"]) for f in h for e in f.evidence] == [(".env", 1)]
    assert value not in str(h[0].evidence)


def test_taint_resets_at_function_boundary():
    code = "def a():\n    url = request.args['u']\n\ndef b(url):\n    return requests.get(url)\n"
    assert hits({"m.py": code}) == {}


def test_flask_route_params_are_sources():
    code = "@app.route('/f/<name>')\ndef f(name):\n    return send_file(name)\n"
    assert "flow.path-traversal" in hits({"m.py": code})


def test_minified_bundles_skipped():
    line = "var a=1;" * 200 + "res.redirect(req.query.u);"
    assert hits({"bundle.js": line}) == {}


@pytest.mark.parametrize(
    "code",
    [
        'export const SERPAPI_KEY = "serpapi-google-events";\n',
        'const API_KEY = "my_service_label";\n',
        'const API_TOKEN = "<your-token-here>";\n',
        'const SECRET = "xxxxxxxxxxxx";\n',
        'const AUTH_KEY = "aaaabbbbaaaa";\n',
    ],
)
def test_label_placeholder_and_low_entropy_secret_values_skipped(code):
    assert hits({"src/config.ts": code}) == {}


def test_real_looking_secret_value_still_flagged():
    code = f'export const SERPAPI_KEY = "{fake_secret()}";\n'
    assert hits({"src/config.ts": code}) == {"flow.hardcoded-secret": [("src/config.ts", 1)]}


TAINTED_SHELL = "def view():\n    cmd = request.args['c']\n    subprocess.run(cmd, shell=True)\n"


def test_pattern_and_flow_findings_at_same_location_are_merged():
    from acf.domains.review.analyzers import security
    from acf.domains.review.analyzers.base import dedup

    snap = snap_of({"app.py": TAINTED_SHELL + "\ndef other():\n    subprocess.run('ls', shell=True)\n"})
    by_rule = {f.rule_id: f for f in dedup(security.scan(snap) + security_flow.scan(snap))}
    flow = by_rule["flow.command-injection"]
    assert [(e["path"], e["line"]) for e in flow.evidence] == [("app.py", 3)]
    assert flow.evidence[0]["also_matched"] == ["sec.shell-true"]
    # the pattern finding keeps only the location the flow rule did not report
    assert [(e["path"], e["line"]) for e in by_rule["sec.shell-true"].evidence] == [("app.py", 6)]

    snap = snap_of({"app.py": TAINTED_SHELL})
    assert "sec.shell-true" not in {f.rule_id for f in dedup(security.scan(snap) + security_flow.scan(snap))}
