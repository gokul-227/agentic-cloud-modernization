"""Code-level architecture signals: queues, schedules, outbound hosts and data access (static only)."""

from __future__ import annotations

from acf.domains.review.analyzers import arch_code, architecture
from acf.domains.review.analyzers.base import load_zip
from tests.test_review_analyzers import make_zip

COMPOSE = """
services:
  api:
    build: ./services/api
  worker:
    build: ./services/worker
  web:
    build: ./services/web
"""

PY_API = """
import requests
from sqlalchemy.orm import Session
from tasks import send_email

def signup(user):
    send_email.delay(user.id)
    requests.post("https://api.mailvendor.io/v3/send?key=abc", json={})
    requests.get("http://localhost:8000/health")
"""

PY_WORKER = """
from celery import Celery
app = Celery("w")

@app.task(queue="emails")
def send_email(uid):
    return uid

@app.task
def cleanup():
    pass

app.conf.beat_schedule = {"nightly-cleanup": {"task": "cleanup"}}
"""

PY_API_PRODUCER_EMAILS = """
from celery import Celery
from tasks import send_email
send_email.apply_async(args=[1], queue="emails")
"""

JS_WEB = """
import { Queue } from "bullmq";
import { Kafka } from "kafkajs";
import { PrismaClient } from "@prisma/client";
import cron from "node-cron";
const q = new Queue("thumbnails");
await producer.send({ topic: "orders", messages: [] });
cron.schedule("*/5 * * * *", () => {});
const r = await fetch("https://api.payments-example.dev/v1/charges");
"""

JS_WORKER = """
const { Worker } = require("bullmq");
const { Kafka } = require("kafkajs");
new Worker("thumbnails", async (job) => {});
await consumer.subscribe({ topics: ["orders"] });
"""

GO_SRC = """package main

import (
    "database/sql"
    "github.com/segmentio/kafka-go"
    "net/http"
)

func main() {
    w := kafka.Writer{Addr: kafka.TCP("k"), Topic: "audit"}
    http.Get("https://hooks.partner-api.net/ping")
}
"""

JAVA_SRC = """
@Component
public class Listener {
  @KafkaListener(topics = "audit", groupId = "g")
  public void on(String m) {}
  @RabbitListener(queues = "invoices")
  public void inv(String m) {}
  @Scheduled(cron = "0 0 * * * *")
  public void hourly() { jdbcTemplate.query("x"); }
  private JdbcTemplate jdbcTemplate;
}
"""

RUBY_SRC = """
class ReportWorker
  include Sidekiq::Worker
  sidekiq_options queue: :reports
  def perform(id); end
end
class User < ApplicationRecord; end
ReportWorker.perform_async(1)
"""

CS_SRC = """
using Azure.Messaging.ServiceBus;
var sender = client.CreateSender("billing");
var proc = client.CreateProcessor("billing");
public class AppDb : DbContext {}
var x = await http.GetAsync("https://api.vendor-cs.org/x");
"""

GHA = """
on:
  schedule:
    - cron: "0 3 * * 1"
jobs: {}
"""


def graph(files):
    return architecture.extract(load_zip(make_zip(files)))


def test_python_celery_producer_queue_consumer_edges():
    g = graph(
        {
            "docker-compose.yml": COMPOSE,
            "services/api/requirements.txt": "fastapi\n",
            "services/api/app.py": PY_API + PY_API_PRODUCER_EMAILS,
            "services/worker/tasks.py": PY_WORKER,
        }
    )
    nodes = {n["id"]: n for n in g["nodes"]}
    edges = {(e["source"], e["target"]): e for e in g["edges"]}
    q = "celery_queue_emails"
    assert q in nodes and nodes[q]["kind"] == "queue"
    assert ("api", q) in edges and edges[("api", q)]["kind"] == "publishes"
    assert ("api", q) in edges and edges[("api", q)]["evidence"][0]["line"] > 0
    assert (q, "worker") in edges and edges[(q, "worker")]["evidence"][0]["path"] == "services/worker/tasks.py"
    # outbound host only (no path, query or key), localhost ignored
    assert "api_mailvendor_io" in nodes
    hosts = [h["host"] for h in nodes["api"]["outbound_hosts"]]
    assert hosts == ["api.mailvendor.io"]
    assert any(d["tech"] == "SQLAlchemy" for d in nodes["api"]["data_access"])
    assert any(j["kind"] == "Celery beat" and j["name"] == "nightly-cleanup" for j in g["jobs"])


def test_js_bullmq_kafka_cron_and_attribution():
    g = graph(
        {
            "docker-compose.yml": COMPOSE,
            "services/web/index.ts": JS_WEB,
            "services/worker/consume.js": JS_WORKER,
        }
    )
    edges = {(e["source"], e["target"]) for e in g["edges"]}
    assert ("web", "bullmq_queue_thumbnails") in edges
    assert ("bullmq_queue_thumbnails", "worker") in edges
    assert ("web", "kafka_topic_orders") in edges and ("kafka_topic_orders", "worker") in edges
    web = next(n for n in g["nodes"] if n["id"] == "web")
    assert {d["tech"] for d in web["data_access"]} >= {"Prisma"}
    assert web["outbound_hosts"][0]["host"] == "api.payments-example.dev"
    assert any(j["kind"] == "node-cron" and j["schedule"] == "*/5 * * * *" for j in g["jobs"])


def test_go_java_cross_language_topic():
    g = graph(
        {
            "docker-compose.yml": COMPOSE,
            "services/api/main.go": GO_SRC,
            "services/worker/src/Listener.java": JAVA_SRC,
        }
    )
    edges = {(e["source"], e["target"]) for e in g["edges"]}
    assert ("api", "kafka_topic_audit") in edges and ("kafka_topic_audit", "worker") in edges
    assert ("rabbitmq_queue_invoices", "worker") in edges
    nodes = {n["id"]: n for n in g["nodes"]}
    assert any(d["tech"] == "database/sql" for d in nodes["api"]["data_access"])
    assert any(d["tech"] == "Spring JDBC" for d in nodes["worker"]["data_access"])
    assert any(j["kind"] == "Spring @Scheduled" for j in g["jobs"])


def test_ruby_csharp_and_actions_schedule():
    sig = arch_code.scan_file("app/workers/report_worker.rb", RUBY_SRC)
    assert ("consume", "Sidekiq", "reports") in {(s.kind, s.tech, s.name) for s in sig}
    assert any(s.kind == "produce" and s.tech == "Sidekiq" for s in sig)
    assert any(s.kind == "db" and s.tech == "ActiveRecord" for s in sig)
    cs = {(s.kind, s.tech, s.name) for s in arch_code.scan_file("src/Billing.cs", CS_SRC)}
    assert ("produce", "Azure Service Bus", "billing") in cs and ("consume", "Azure Service Bus", "billing") in cs
    assert ("db", "Entity Framework Core", "Entity Framework Core") in cs
    assert ("http", "HTTP", "api.vendor-cs.org") in cs
    gha = arch_code.scan_file(".github/workflows/nightly.yml", GHA)
    assert [(s.kind, s.name) for s in gha] == [("schedule", "0 3 * * 1")]


def test_python_sqs_pika_kafka_and_bad_syntax():
    src = """
import boto3, pika
from confluent_kafka import Producer
sqs = boto3.client("sqs")
sqs.send_message(QueueUrl="https://sqs.us-east-1.amazonaws.com/123/jobs-q", MessageBody="x")
ch.basic_consume(queue="mail", on_message_callback=cb)
p.produce("clicks", b"x")
"""
    got = {(s.kind, s.tech, s.name) for s in arch_code.scan_file("svc/x.py", src)}
    assert ("produce", "SQS", "jobs-q") in got
    assert ("consume", "RabbitMQ", "mail") in got
    assert ("produce", "Kafka", "clicks") in got
    assert arch_code.scan_file("svc/broken.py", "def (:\n") == []


def test_tests_skipped_and_budget(monkeypatch):
    files = {"app.py": "import requests\nrequests.get('https://a.vendor.io')\n"}
    files["tests/test_x.py"] = "import requests\nrequests.get('https://b.vendor.io')\n"
    g = graph({"requirements.txt": "flask\n", **files})
    ids = {n["id"] for n in g["nodes"]}
    assert "a_vendor_io" in ids and "b_vendor_io" not in ids
    monkeypatch.setattr(arch_code, "MAX_FILES", 0)
    g2 = graph({"requirements.txt": "flask\n", **files})
    assert "a_vendor_io" not in {n["id"] for n in g2["nodes"]}
