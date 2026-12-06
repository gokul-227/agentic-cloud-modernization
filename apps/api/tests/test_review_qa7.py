"""QA round 7: no dangling words in neutralised suggestion titles, decided-cloud and datastore-aware
suggestion services, seed/sample and empty-evidence AI secret claims capped, requirements-only cost section,
AI operational gaps recategorised and de-duplicated with suggestions, demo manifests kept out of the graph."""

from __future__ import annotations

import itertools

from acf.domains.review.analyzers import architecture, cost
from acf.domains.review.analyzers.base import FileEntry, RawFinding, Snapshot
from acf.domains.review.engine import decided_cloud
from acf.domains.review.postprocess import calibrate_ai_secrets, needs_verification, recategorise_ai_operational
from acf.domains.review.suggestions import TRAILING_STOP, merge_suggestions, tidy_title


def _ai(title: str, why: str = "Because.", kind: str = "new") -> dict[str, object]:
    return {"title": title, "why": why, "kind": kind, "effort": "M", "origin": "ai"}


def _last_word(title: str) -> str:
    return title.split()[-1].lower().strip(",;:-") if title.split() else ""


# --- 1. neutralised titles never end with a dangling preposition / conjunction ----------------------------
QA6_TITLES = [
    "Externalize Secrets with Azure Key Vault",
    "Implement automated SQL Server backups via Azure Backup",
    "Externalize secrets to Azure Key Vault",
]


def test_qa6_titles_rewritten_with_generic_category() -> None:
    out = merge_suggestions([_ai(t) for t in QA6_TITLES], [], [], None, ["SQL Server"])
    titles = [str(s["title"]) for s in out]
    assert titles == [
        "Externalize Secrets with a managed secrets store",
        "Implement automated SQL Server backups via managed database backups",
    ]  # the third normalises to the same suggestion as the first
    third = merge_suggestions([_ai(QA6_TITLES[2])], [], [], None)
    assert third[0]["title"] == "Externalize secrets to a managed secrets store"
    assert "Key Vault" in str(out[0]["why"]) and "Secret Manager" in str(out[0]["why"])


PREFIXES = ["Add tracing", "Externalize secrets", "Implement backups", "Send email", "Run jobs", "Serve assets"]
PREPS = ["with", "via", "to", "using", "on", "in", "through", "and", "or", "for"]
PRODUCTS = ["Azure Key Vault", "AWS Secrets Manager", "Amazon SQS", "Google Cloud Storage", "Azure Monitor",
            "CloudFront", "Azure Backup", "Application Insights", "RDS"]  # fmt: skip
SUFFIXES = ["", " and", " for production", " (e.g., Amazon SES, SendGrid)"]


def test_property_no_title_ends_with_stopword() -> None:
    for pre, prep, prod, suf in itertools.product(PREFIXES, PREPS, PRODUCTS, SUFFIXES):
        title = f"{pre} {prep} {prod}{suf}"
        for cloud in (None, "aws", "azure"):
            out = merge_suggestions([_ai(title)], [], [], cloud)
            t = str(out[0]["title"])
            assert t, title
            assert _last_word(t) not in TRAILING_STOP, (title, cloud, t)
            assert "  " not in t


def test_tidy_title_drops_clause_without_category() -> None:
    assert tidy_title("Deploy the frontend to ") == "Deploy the frontend"
    assert tidy_title("Use  for builds and") == "Use for builds"
    assert tidy_title("Store files in", "a managed bucket") == "Store files in a managed bucket"


# --- 2. decided cloud: that cloud's service only; backup follows the datastore ------------------------------
def test_decided_cloud_uses_only_that_clouds_service() -> None:
    out = merge_suggestions([_ai("Implement automated SQL Server backups via Azure Backup")], [], [], "azure",
                            ["SQL Server"])  # fmt: skip
    s = out[0]
    assert s["title"] == "Implement automated SQL Server backups via Azure Backup"
    assert "Options by provider" not in str(s["why"])
    assert "Azure SQL" in str(s["why"])
    assert "PostgreSQL" not in str(s["why"])


def test_backup_options_respect_sql_server() -> None:
    out = merge_suggestions([_ai("Automated backups with Amazon RDS")], [], [], None, ["SQL Server"])
    why = str(out[0]["why"])
    assert "RDS for SQL Server" in why and "Azure SQL" in why and "Cloud SQL for SQL Server" in why
    assert "PostgreSQL" not in why


def test_decided_cloud_from_recommendation() -> None:
    assert decided_cloud("undecided", {"cloud_recommendation": {"recommended": "azure", "undecided": False}}) == "azure"
    assert decided_cloud("gcp", {}) == "gcp"
    assert decided_cloud(None, {"cloud_recommendation": {"recommended": None, "undecided": True}}) is None


# --- 3. AI secret claims on seed/sample files or without evidence ------------------------------------------
def _secret(path: str, snippet: str = "", severity: str = "medium") -> RawFinding:
    ev: dict[str, object] = {"type": "code", "path": path, "line": 3}
    if snippet:
        ev["snippet"] = snippet
    return RawFinding("security", severity, "Hard-coded database user/password in SQL scripts", "Credentials.",
                      "Rotate.", "ai.security", [ev], origin="ai")  # fmt: skip


def test_seed_sql_secret_capped_and_empty_evidence_needs_verification() -> None:
    f = _secret("src/main/resources/db/mysql/user.sql")
    calibrate_ai_secrets([f])
    assert f.severity == "info" and needs_verification(f)


def test_seed_sql_with_snippet_capped_low() -> None:
    for path in ("db/seed.sql", "docker-entrypoint-initdb.d/01-init.sql", "fixtures/users.sql", "samples/data.sql"):
        f = _secret(path, "INSERT INTO users VALUES ('admin', 'x');", "high")
        calibrate_ai_secrets([f])
        assert f.severity == "low", path


def test_prod_secret_with_snippet_kept() -> None:
    f = _secret("src/config/settings.py", "API_KEY = load()", "high")
    calibrate_ai_secrets([f])
    assert f.severity == "high" and not needs_verification(f)


# --- 4. requirements-only cost section ---------------------------------------------------------------------
def test_requirements_cost_consistent_with_relative_costs() -> None:
    targets = {
        "basis": "requirements",
        "clouds": {
            c: {"rows": [{"kind": "frontend"}, {"kind": "service"}, {"kind": "database"}, {"kind": "queue"}]}
            for c in ("aws", "azure", "gcp")
        },
        "platform": {"key": "containers"},
    }
    rel = cost.relative_costs(targets, {}, [], "bursty seasonal traffic", "idea")
    out = cost.requirements_cost(targets, rel)
    assert out["source"] == "requirements"
    assert out["drivers"][0]["count"] == 3 and out["drivers"][0]["level"] == "fixed"
    for c in ("aws", "azure", "gcp"):
        assert out["by_cloud"][c]["level"] == rel[c]["level"]
        assert out["by_cloud"][c]["drivers"] == rel[c]["drivers"]
    assert out["by_cloud"]["aws"]["level"] == "higher"


# --- 5. AI operational gaps: reliability, low, de-duplicated with the suggestion ----------------------------
def test_ai_health_check_gap_recategorised_and_deduped() -> None:
    ev: list[dict[str, object]] = [{"type": "code", "path": "docker-compose.yml", "line": 15}]
    f = RawFinding("security", "medium", "No health-check probes for database containers", "d", "r",
                   "ai.security", ev, origin="ai")  # fmt: skip
    keep = RawFinding("security", "high", "Database container runs as root without TLS", "d", "r", "ai.security",
                      origin="ai")  # fmt: skip
    recategorise_ai_operational([f, keep])
    assert (f.area, f.severity, f.rule_id) == ("architecture", "low", "ai.reliability")
    assert keep.area == "security" and keep.severity == "high"
    out = merge_suggestions([_ai("Add container health checks"), _ai("Run containers as non-root user")], [], [f])
    assert [s["title"] for s in out] == ["Run containers as non-root user"]


def _snap(files: dict[str, str]) -> Snapshot:
    s = Snapshot()
    for path, text in files.items():
        s.files[path] = FileEntry(path, len(text), text)
    return s


DEPLOY = """apiVersion: apps/v1
kind: Deployment
metadata:
  name: {name}
spec:
  template:
    spec:
      containers:
        - name: {name}
          image: ghcr.io/example/{name}:1.0
"""


def test_demo_manifests_hidden_from_graph() -> None:
    files = {"kustomize/deployment.yaml": DEPLOY.format(name="podinfo")}
    for n in ("radar", "station", "weather"):
        files[f"deploy/webapp/microservices/{n}.yaml"] = DEPLOY.format(name=n)
    files["examples/demo-app.yaml"] = DEPLOY.format(name="demo-app")
    g = architecture.extract(_snap(files))
    names = {n["name"] for n in g["nodes"]}
    assert "podinfo" in names
    assert not names & {"radar", "station", "weather", "demo-app"}
    assert g["demo"]["manifests"] == 4 and g["demo"]["label"] == "4 demo manifests hidden"
    assert all(n["tag"] == "demo" for n in g["demo"]["nodes"])
