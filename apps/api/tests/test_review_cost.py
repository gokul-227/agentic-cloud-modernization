import re

from acf.domains.review.analyzers import architecture, cost
from acf.domains.review.analyzers.base import RawFinding, load_zip
from acf.domains.review.cloud_map import target_architectures
from tests.test_review_analyzers import make_zip

FIXTURE = {
    "k8s/api.yaml": "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: api\nspec:\n  replicas: 4\n"
    "  template:\n    spec:\n      containers:\n        - name: api\n          image: acme/api:1\n"
    "          resources:\n            requests:\n              cpu: 2500m\n              memory: 8Gi\n",
    "k8s/web.yaml": "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: web\nspec:\n  replicas: 3\n---\n"
    "apiVersion: autoscaling/v2\nkind: HorizontalPodAutoscaler\nmetadata:\n  name: web\nspec:\n"
    "  scaleTargetRef:\n    name: web\n",
    "infra/dev/main.tf": 'provider "aws" {\n  region = "us-east-1"\n}\n'
    'resource "aws_nat_gateway" "nat" {\n  count = 3\n}\n'
    'resource "aws_s3_bucket" "assets" {\n  bucket = "a"\n}\n'
    'resource "aws_dynamodb_table" "t" {\n  billing_mode = "PROVISIONED"\n  read_capacity = 5\n}\n'
    'resource "aws_db_instance" "db" {\n  instance_class = "db.r6g.8xlarge"\n  multi_az = true\n}\n'
    'resource "aws_cloudwatch_log_group" "lg" {\n  name = "x"\n}\n'
    'resource "aws_lambda_function" "f" {\n  memory_size = 10240\n  timeout = 900\n}\n',
    "infra/prod/main.tf": 'provider "aws" {\n  region = "eu-west-1"\n}\n'
    'resource "aws_cloudwatch_log_group" "ok" {\n  retention_in_days = 30\n}\n',
    "Dockerfile": "FROM node:22\nCOPY . .\nRUN npm ci && npm run build\nCMD node server.js\n",
    "slim/Dockerfile": "FROM node:22 AS build\nRUN npm ci\nFROM node:22-slim\nCOPY --from=build /a /a\n",
    "docker-compose.yml": "services:\n  scheduler:\n    image: acme/app\n    command: celery beat -A app\n"
    "  redis:\n    image: redis:7\n  memcached:\n    image: memcached:1\n",
    "serverless.yml": "functions:\n  big:\n    handler: h.main\n    memorySize: 4096\n",
}


def _run(files=FIXTURE, prior=None):
    snap = load_zip(make_zip(files))
    graph = architecture.extract(snap)
    return cost.analyze(snap, graph, prior), graph


def _ev_paths(found, rule):
    return {e["path"] for e in next(f for f in found if f.rule_id == rule).evidence}


def test_detects_cost_drivers_with_evidence():
    (found, prof), _ = _run()
    r = {f.rule_id for f in found}
    for rule in (
        "cost.k8s-fixed-replicas",
        "cost.k8s-large-requests",
        "cost.nat-per-az",
        "cost.storage-no-lifecycle",
        "cost.dynamodb-provisioned",
        "cost.multi-az-nonprod",
        "cost.large-instance",
        "cost.log-retention",
        "cost.lambda-extremes",
        "cost.nonprod-always-on",
        "cost.cross-region",
        "cost.docker-single-stage",
        "cost.always-on-scheduled",
    ):
        assert rule in r, rule
    assert all(f.area == "cost" and f.evidence for f in found)
    assert _ev_paths(found, "cost.k8s-fixed-replicas") == {"k8s/api.yaml"}  # web has an HPA
    assert _ev_paths(found, "cost.log-retention") == {"infra/dev/main.tf"}
    assert _ev_paths(found, "cost.docker-single-stage") == {"Dockerfile"}
    assert {"serverless.yml", "infra/dev/main.tf"} <= _ev_paths(found, "cost.lambda-extremes")
    opp = prof["opportunities"]
    assert opp
    for o in opp:
        assert o["impact"] in ("low", "medium", "high")
        assert set(o["clouds"]) == {"aws", "azure", "gcp"}
    assert any(d["source"] == "terraform" for d in prof["drivers"])


def test_no_money_figures_anywhere():
    (found, prof), _ = _run()
    text = repr(prof) + "".join(f.description + f.recommendation for f in found) + repr(cost.PRICING)
    assert not re.search(r"[$€£]\s?\d|\d\s?(USD|EUR)|\d+\s?%", text)


def test_clean_repo_has_no_cost_findings():
    files = {
        "app.py": "print(1)\n",
        "infra/prod/main.tf": 'resource "aws_s3_bucket" "b" {}\n'
        'resource "aws_s3_bucket_lifecycle_configuration" "l" {}\n',
    }
    (found, prof), _ = _run(files)
    assert found == []
    assert prof["opportunities"] == []


def test_links_n_plus_one_and_annotates_targets():
    ev = [{"type": "code", "path": "a.py", "line": 3}]
    prior = [RawFinding("performance", "medium", "q", "d", "r", "perf.n-plus-one", ev)]
    (found, _), graph = _run(prior=prior)
    assert any(f.rule_id == "cost.n-plus-one" for f in found)
    targets = target_architectures(graph, {"has_kubernetes": True})
    cost.annotate_targets(targets)
    rows = targets["clouds"]["aws"]["rows"]
    assert rows
    assert all(row.get("pricing") or row["kind"] == "external" for row in rows)
    assert "Savings Plans" in cost.PRICING["compute"]["aws"]


def test_large_instance_parser():
    assert cost._large_instance("m5.4xlarge")
    assert cost._large_instance("n2-standard-32")
    assert cost._large_instance("Standard_D16s_v5")
    assert cost._large_instance("c5.metal")
    assert not cost._large_instance("t3.micro")
    assert not cost._large_instance("e2-standard-2")
