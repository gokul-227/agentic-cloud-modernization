import io
import zipfile

import httpx
import pytest

from acf.domains.review.analyzers import dependencies, infra, inventory, quality, requirements, security
from acf.domains.review.analyzers.base import ArchiveError, load_zip
from acf.domains.review.engine import score


def make_zip(files: dict[str, str], prefix: str = "repo-main/") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(prefix + name, text)
    return buf.getvalue()


SAMPLE = {
    "app.py": "import subprocess\nDEBUG = True\nAWS = '" + "AKIA" + "ABCDEFGHIJKLMNOP'\n"
    "def run(cmd):\n    subprocess.run(cmd, shell=True)\n"
    "def q(db, name):\n    db.execute(f\"SELECT * FROM users WHERE name = '{name}'\")\n"
    "def f(x=[]):\n    try:\n        return eval(x)\n    except:\n        pass\n",
    "requirements.txt": "flask==0.12.2\nrequests==2.19.0\n",
    "Dockerfile": "FROM python:3.8\nCOPY . .\nCMD python app.py\n",
    "infra/main.tf": 'resource "aws_security_group" "web" {\n  ingress {\n    from_port = 22\n    to_port = 22\n'
    '    cidr_blocks = ["0.0.0.0/0"]\n  }\n}\nresource "aws_instance" "x" {\n  ami = "a"\n}\n'
    'resource "aws_ebs_volume" "v" {\n  type = "gp2"\n}\n',
    "node_modules/evil/index.js": "eval('x')",
}


def rules(findings):
    return {f.rule_id for f in findings}


def test_load_zip_strips_top_folder_and_skips_vendor():
    snap = load_zip(make_zip(SAMPLE))
    assert "app.py" in snap.files and "infra/main.tf" in snap.files
    assert not any(p.startswith("node_modules") for p in snap.files)
    assert snap.skipped == 1


def test_load_zip_rejects_garbage_and_traversal():
    with pytest.raises(ArchiveError):
        load_zip(b"not a zip")
    snap = load_zip(make_zip({"../../etc/passwd": "x", "ok.py": "print(1)"}, prefix=""))
    assert list(snap.files) == ["ok.py"]


def test_security_rules_and_secret_redaction():
    found = security.scan(load_zip(make_zip(SAMPLE)))
    r = rules(found)
    assert {
        "sec.aws-access-key",
        "sec.shell-true",
        "sec.sql-concat",
        "sec.eval",
        "sec.debug-on",
        "bug.bare-except",
        "bug.mutable-default",
    } <= r
    key = next(f for f in found if f.rule_id == "sec.aws-access-key")
    assert key.evidence[0]["snippet"] == "[redacted]" and key.evidence[0]["path"] == "app.py"
    assert key.evidence[0]["line"] == 3


def test_infra_rules():
    r = rules(infra.scan(load_zip(make_zip(SAMPLE))))
    assert {"iac.docker-root", "iac.eol-python", "iac.tf-open-ingress", "cost.gp2", "cost.untagged"} <= r


def test_inventory_profile_and_findings():
    snap = load_zip(make_zip(SAMPLE))
    prof = inventory.profile(snap)
    assert prof["languages"]["Python"] > 0 and prof["has_docker"] and prof["has_iac"]
    assert "Flask" in prof["frameworks"] and "aws" in prof["clouds_detected"]
    assert prof["has_tests"] is False


def test_quality_long_function():
    body = "def big():\n" + "".join(f"    x{i} = {i}\n" for i in range(90))
    r = rules(quality.scan(load_zip(make_zip({"m.py": body}))))
    assert "qa.long-function" in r


def test_requirements_completeness_and_vagueness():
    found = requirements.scan("PRD", "We want a fast, user-friendly app for our customers. Login etc. TBD.")
    r = rules(found)
    assert "req.vague" in r and "req.missing.acceptance" in r and "req.missing.nfr_perf" in r
    good = requirements.scan(
        "PRD",
        "Target users: clinics. Problem: no-shows. Scope: MVP. Acceptance criteria: x. "
        "KPIs: y. Latency p95 under 300ms. Availability 99.9%. Security: SSO. Scale: 10k users.",
    )
    assert not [f for f in good if f.rule_id.startswith("req.missing")]


async def test_dependencies_against_mocked_osv():
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/querybatch"):
            qs = __import__("json").loads(req.content)["queries"]
            return httpx.Response(
                200,
                json={
                    "results": [{"vulns": [{"id": "GHSA-test"}]} if q["package"]["name"] == "flask" else {} for q in qs]
                },
            )
        return httpx.Response(
            200, json={"id": "GHSA-test", "summary": "bad", "database_specific": {"severity": "HIGH"}}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        found, stats = await dependencies.scan(load_zip(make_zip(SAMPLE)), c)
    assert stats["pinned_dependencies"] == 2 and stats["checked"]
    assert len(found) == 1 and found[0].severity == "high" and "flask" in found[0].title


def test_scores_only_for_analysed_areas():
    found = security.scan(load_zip(make_zip(SAMPLE)))
    scores, overall = score(found, {"security", "bugs"})
    assert scores["cost"] is None and scores["requirements"] is None
    assert isinstance(scores["security"], int) and scores["security"] < 100
    assert overall is not None
