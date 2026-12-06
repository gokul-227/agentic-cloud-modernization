"""Live-QA false-positive regressions (round 2): Flask render_template XSS, Go SSRF via a forwarded body,
Dockerfile stage aliases/ARG images, root-user evidence, eval in build tooling, missing tests for IaC modules."""

from acf.domains.review.analyzers import infra, inventory, security, security_flow
from acf.domains.review.analyzers.base import FileEntry, Snapshot


def snap_of(files: dict[str, str]) -> Snapshot:
    s = Snapshot()
    for path, text in files.items():
        s.files[path] = FileEntry(path, len(text), text)
    return s


def found(mod, files: dict[str, str]) -> dict[str, list[tuple[str, int]]]:
    return {f.rule_id: [(e["path"], e["line"]) for e in f.evidence] for f in mod.scan(snap_of(files))}


FLASK_SAFE = (
    "from flask import Flask, request, render_template, make_response\n"
    "@app.route('/', methods=['POST'])\n"
    "def hello():\n"
    "    vote = request.form['vote']\n"
    "    resp = make_response(render_template(\n"
    "        'index.html',\n"
    "        vote=vote,\n"
    "    ))\n"
    "    return resp\n"
)


def test_flask_render_template_is_not_xss():
    assert "flow.xss" not in found(security_flow, {"vote/app.py": FLASK_SAFE})


def test_flask_render_template_string_and_markup_still_xss():
    src = (
        "@app.route('/a')\n"
        "def a():\n"
        "    name = request.args.get('n')\n"
        "    return render_template_string('<p>' + name + '</p>')\n"
        "@app.route('/b')\n"
        "def b():\n"
        "    return make_response(Markup(request.args['n']))\n"
    )
    assert found(security_flow, {"app.py": src})["flow.xss"] == [("app.py", 4), ("app.py", 7)]


GO_FORWARD = (
    "package main\n"
    "func (fe *frontendServer) chatBotHandler(w http.ResponseWriter, r *http.Request) {\n"
    '\turl := "http://" + fe.shoppingAssistantSvcAddr\n'
    "\treq, err := http.NewRequest(http.MethodPost, url, r.Body)\n"
    "\t_ = req\n"
    "}\n"
)
GO_SSRF = (
    "package main\n"
    "func proxy(w http.ResponseWriter, r *http.Request) {\n"
    '\ttarget := r.URL.Query().Get("url")\n'
    "\treq, _ := http.NewRequestWithContext(r.Context(), http.MethodGet, target, nil)\n"
    "\t_ = req\n"
    "}\n"
)


def test_go_ssrf_requires_tainted_url_not_body():
    assert "flow.ssrf" not in found(security_flow, {"handlers.go": GO_FORWARD})
    assert found(security_flow, {"proxy.go": GO_SSRF})["flow.ssrf"] == [("proxy.go", 4)]


def test_unpinned_base_image_skips_stage_aliases_scratch_and_arg_defaults():
    dockerfile = (
        "# header comment\n"
        "ARG PY=python:3.13-slim\n"
        "FROM ${PY} AS base\n"
        "FROM base AS dev\n"
        "FROM dev\n"
        "FROM scratch AS empty\n"
        "FROM ${UNSET_IMAGE}\n"
        "FROM alpine\n"
        "USER app\n"
    )
    ev = found(infra, {"svc/Dockerfile": dockerfile})
    assert ev["iac.docker-latest"] == [("svc/Dockerfile", 8)]
    assert "iac.docker-root" not in ev


def test_root_evidence_points_at_final_stage_and_mitigation_wins():
    dockerfile = "# build image\n# more\nFROM golang:1.23 AS build\nUSER app\nFROM gcr.io/distroless/base:v1\n"
    k8s = (
        "apiVersion: apps/v1\nkind: Deployment\nspec:\n  template:\n    spec:\n"
        "      securityContext:\n        runAsNonRoot: true\n      containers:\n"
        "        - name: api\n          image: example/api:1.0\n"
    )
    ev = found(infra, {"api/Dockerfile": dockerfile})
    assert ev["iac.docker-root"] == [("api/Dockerfile", 5)]
    ev = found(infra, {"api/Dockerfile": dockerfile, "k8s/api.yaml": k8s})
    assert ev["iac.docker-root-mitigated"] == [("api/Dockerfile", 5)]
    assert "iac.docker-root" not in ev
    explicit = found(infra, {"w/Dockerfile": "FROM node:24\nUSER node\nRUN x\nUSER root\n"})
    assert explicit["iac.docker-root"] == [("w/Dockerfile", 4)]


def test_eval_in_build_tooling_is_skipped():
    code = "module.exports = function (grunt) { eval(cfg); };\n"
    files = {"Gruntfile.js": code, "scripts/gen.js": code, "webpack.prod.config.js": code}
    assert "sec.eval" not in found(security, files)
    assert found(security, {"app/routes/x.js": code})["sec.eval"] == [("app/routes/x.js", 1)]


def test_missing_tests_severity_and_iac_examples():
    tf_body = "".join(f'variable "v{i}" {{\n  type = string\n}}\n' for i in range(80))
    module = {"main.tf": tf_body, "outputs.tf": 'output "id" {\n  value = 1\n}\n'}
    prof = inventory.profile(snap_of({**module, "examples/complete/main.tf": 'module "m" {\n  source = "../.."\n}\n'}))
    assert prof["has_tests"] is True
    assert prof["iac_only"] is True
    prof = inventory.profile(snap_of({**module, "modules/x/tests/basic.tftest.hcl": "run {}\n"}))
    assert prof["has_tests"] is True
    bare = inventory.findings(inventory.profile(snap_of(module)))
    assert next(f for f in bare if f.rule_id == "inv.no-tests").severity == "low"
    app = inventory.findings(inventory.profile(snap_of({"app.py": "x = 1\n" * 300})))
    assert next(f for f in app if f.rule_id == "inv.no-tests").severity == "medium"
