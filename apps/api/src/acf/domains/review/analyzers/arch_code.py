"""Source-code signals for the architecture graph.

Static only: Python is parsed with ``ast`` (never imported or executed); JavaScript/TypeScript, Go, Java,
Ruby and C# are scanned with conservative regular expressions. Detected:

* queue / topic producers and consumers (Celery, RQ, Dramatiq, BullMQ, amqplib / pika / RabbitMQ clients,
  Kafka clients, AWS SQS / SNS, GCP Pub/Sub, Azure Service Bus, Sidekiq / ActiveJob, Spring listeners)
* scheduled jobs (Celery beat, APScheduler, node-cron / cron, Spring ``@Scheduled``, sidekiq-cron,
  Hangfire, GitHub Actions ``schedule``); Kubernetes CronJobs are handled in ``architecture``
* outbound HTTP to external hosts (host names only, never paths, query strings or credentials)
* database / ORM usage per module

Each signal is attributed to the app component whose root directory contains the file. Queue and topic
nodes are added with producer -> queue -> consumer edges whose evidence carries ``path`` and ``line``.
"""

from __future__ import annotations

import ast
import posixpath
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from acf.domains.review.analyzers.architecture import AI_SERVICES, _ai_node, _Graph, _match_name, _owner
from acf.domains.review.analyzers.base import FileEntry, Snapshot

MAX_FILES = 1500
MAX_FILE_CHARS = 200_000
MAX_TOTAL_CHARS = 12_000_000
MAX_QUEUE_NODES = 12
MAX_HOST_NODES = 8
MAX_PER_NODE_LIST = 12

LANG_BY_EXT = {
    ".py": "python",
    ".js": "js",
    ".mjs": "js",
    ".cjs": "js",
    ".jsx": "js",
    ".ts": "js",
    ".tsx": "js",
    ".mts": "js",
    ".go": "go",
    ".java": "java",
    ".kt": "java",
    ".rb": "ruby",
    ".cs": "csharp",
}
TEST_PATH = re.compile(
    r"(^|/)(tests?|__tests__|spec|specs|fixtures?|mocks?|__mocks__|examples?|e2e|testdata)/"
    r"|(\.|_)(test|spec)\.\w+$|(^|/)test_[^/]+\.py$|_test\.go$|Tests?\.(java|cs|kt)$"
)
LOCAL_HOST = re.compile(
    r"^(localhost|127\.|0\.0\.0\.0|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|\[?::1\]?$)"
    r"|(^|\.)(example\.(com|org|net)|test|local|localhost|internal|invalid)$"
)
URL_LIT = re.compile(r"""["'`](https?://[^"'`\s]+)["'`]""")


@dataclass(frozen=True)
class Signal:
    kind: str  # produce | consume | schedule | http | db | ai
    tech: str
    name: str
    line: int


# --- helpers --------------------------------------------------------------------------------


def _host(url: str) -> str | None:
    if "${" in url or "{" in url.split("//", 1)[-1].split("/", 1)[0]:
        return None
    try:
        host = (urlsplit(url).hostname or "").lower().strip(".")
    except ValueError:
        return None
    if not host or "." not in host or LOCAL_HOST.search(host) or not re.fullmatch(r"[a-z0-9.-]+", host):
        return None
    return host[:120]


def _line(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _clean(name: str) -> str:
    name = name.strip().strip("\"'`:")
    if name.startswith(("http://", "https://")):  # SQS queue URL / ARN: keep the last segment only
        name = name.rstrip("/").rsplit("/", 1)[-1]
    if name.startswith("arn:"):
        name = name.rsplit(":", 1)[-1]
    return re.sub(r"[^\w.\-/]", "", name)[:60] or "default"


def _queue_name_from_url(value: str | None, fallback: str) -> str:
    return _clean(value) if value and "${" not in value and "{" not in value else fallback


# --- Python (ast) ---------------------------------------------------------------------------

PY_DB = {
    "sqlalchemy": "SQLAlchemy",
    "sqlmodel": "SQLModel",
    "django.db": "Django ORM",
    "psycopg": "PostgreSQL driver",
    "psycopg2": "PostgreSQL driver",
    "asyncpg": "PostgreSQL driver",
    "pymysql": "MySQL driver",
    "mysql": "MySQL driver",
    "pymongo": "MongoDB driver",
    "motor": "MongoDB driver",
    "mongoengine": "MongoEngine",
    "redis": "Redis client",
    "peewee": "Peewee",
    "tortoise": "Tortoise ORM",
    "sqlite3": "SQLite",
    "boto3.dynamodb": "DynamoDB",
    "elasticsearch": "Elasticsearch client",
}
# data_access client label -> (kind, tech, display) of the store node it implies
CODE_STORES: dict[str, tuple[str, str, str]] = {
    "Elasticsearch client": ("search", "Elasticsearch", "Search index"),
    "Redis client": ("cache", "Redis", "Redis"),
}
PY_HTTP_FUNCS = {"get", "post", "put", "patch", "delete", "head", "request", "urlopen", "Request", "stream"}
PY_HTTP_MODS = ("requests", "httpx", "aiohttp", "urllib", "urllib3")


def _dotted(node: ast.AST) -> str:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    elif isinstance(node, ast.Call):
        parts.append(_dotted(node.func) + "()")
    return ".".join(reversed(parts))


def _str(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):  # f"https://host/{x}" -> keep the literal prefix
        first = node.values[0] if node.values else None
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            return first.value
    return None


def _kw(call: ast.Call, *names: str) -> str | None:
    for k in call.keywords:
        if k.arg in names:
            v = _str(k.value)
            if v is not None:
                return v
            if isinstance(k.value, ast.List) and k.value.elts:
                return _str(k.value.elts[0])
    return None


def _arg(call: ast.Call, i: int = 0) -> str | None:
    if len(call.args) > i:
        a = call.args[i]
        if isinstance(a, ast.List) and a.elts:
            return _str(a.elts[0])
        return _str(a)
    return None


def _python(text: str) -> list[Signal]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return []
    out: list[Signal] = []
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module)
            imports.update(f"{node.module}.{a.name}" for a in node.names)
    roots = {i.split(".")[0] for i in imports}
    seen_db: set[str] = set()
    for mod, label in PY_DB.items():
        if any(i == mod or i.startswith(mod + ".") for i in imports) and label not in seen_db:
            seen_db.add(label)
            line = next(
                (
                    n.lineno
                    for n in ast.walk(tree)
                    if isinstance(n, ast.Import | ast.ImportFrom)
                    and any(
                        (x.name if isinstance(n, ast.Import) else (n.module or "")).startswith(mod)
                        for x in (n.names if isinstance(n, ast.Import) else n.names[:1])
                    )
                ),
                1,
            )
            out.append(Signal("db", label, label, line))
    has = roots.__contains__
    pubsub = any(i.startswith("google.cloud.pubsub") for i in imports)
    out += _ai_signals([(i, 1) for i in sorted(imports)])
    if has("boto3") and (m := BEDROCK_PY.search(text)):
        out.append(Signal("ai", "Amazon Bedrock", "Amazon Bedrock", _line(text, m.start())))

    for node in ast.walk(tree):
        # decorators: Celery tasks, Dramatiq actors, APScheduler jobs
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            for dec in node.decorator_list:
                call = dec if isinstance(dec, ast.Call) else None
                name = _dotted(dec.func if call else dec)
                last = name.rsplit(".", 1)[-1]
                if last in ("task", "shared_task") and (has("celery") or name.startswith(("app.", "celery"))):
                    q = (_kw(call, "queue") if call else None) or "celery"
                    out.append(Signal("consume", "Celery", q, node.lineno))
                elif last == "actor" and has("dramatiq"):
                    q = (_kw(call, "queue_name") if call else None) or "default"
                    out.append(Signal("consume", "Dramatiq", q, node.lineno))
                elif last == "scheduled_job" and has("apscheduler"):
                    expr = (_arg(call) if call else None) or "scheduled"
                    out.append(Signal("schedule", "APScheduler", f"{node.name} ({expr})", node.lineno))
        # beat schedule assignments
        if isinstance(node, ast.Assign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                tname = _dotted(t)
                if re.search(r"beat_schedule|CELERYBEAT_SCHEDULE|CELERY_BEAT_SCHEDULE", tname) and isinstance(
                    node.value, ast.Dict
                ):
                    for k in node.value.keys:
                        if (key := _str(k)) is not None:
                            out.append(Signal("schedule", "Celery beat", key, node.lineno))
        if not isinstance(node, ast.Call):
            continue
        func = _dotted(node.func)
        last = func.rsplit(".", 1)[-1]
        ln = node.lineno
        if last in ("delay", "apply_async") and (has("celery") or "." in func):
            out.append(Signal("produce", "Celery", _kw(node, "queue") or "celery", ln))
        elif last == "send_task" and has("celery"):
            out.append(Signal("produce", "Celery", _kw(node, "queue") or "celery", ln))
        elif last == "enqueue" and has("rq"):
            out.append(Signal("produce", "RQ", "default", ln))
        elif last == "Queue" and has("rq"):
            out.append(Signal("produce", "RQ", _arg(node) or _kw(node, "name") or "default", ln))
        elif last == "Worker" and has("rq"):
            out.append(Signal("consume", "RQ", _arg(node) or "default", ln))
        elif last in ("send", "send_with_options") and has("dramatiq") and "." in func:
            out.append(Signal("produce", "Dramatiq", "default", ln))
        elif last == "basic_publish" and (has("pika") or has("aio_pika")):
            q = _kw(node, "routing_key") or _kw(node, "exchange") or "default"
            out.append(Signal("produce", "RabbitMQ", q, ln))
        elif last == "basic_consume" and (has("pika") or has("aio_pika")):
            out.append(Signal("consume", "RabbitMQ", _kw(node, "queue") or _arg(node) or "default", ln))
        elif last in ("produce", "send", "send_and_wait") and (
            has("confluent_kafka") or has("kafka") or has("aiokafka")
        ):
            if topic := (_arg(node) or _kw(node, "topic")):
                out.append(Signal("produce", "Kafka", topic, ln))
        elif last in ("subscribe",) and (has("confluent_kafka") or has("kafka") or has("aiokafka")):
            if topic := (_arg(node) or _kw(node, "topics")):
                out.append(Signal("consume", "Kafka", topic, ln))
        elif last in ("KafkaConsumer", "AIOKafkaConsumer") and (topic := _arg(node)):
            out.append(Signal("consume", "Kafka", topic, ln))
        elif last in ("send_message", "send_message_batch") and has("boto3"):
            out.append(Signal("produce", "SQS", _queue_name_from_url(_kw(node, "QueueUrl"), "sqs"), ln))
        elif last == "receive_message" and has("boto3"):
            out.append(Signal("consume", "SQS", _queue_name_from_url(_kw(node, "QueueUrl"), "sqs"), ln))
        elif last == "publish" and has("boto3") and any(k.arg in ("TopicArn", "TargetArn") for k in node.keywords):
            out.append(Signal("produce", "SNS", _queue_name_from_url(_kw(node, "TopicArn"), "sns"), ln))
        elif last == "publish" and pubsub:
            out.append(Signal("produce", "Pub/Sub", _pubsub_name(node) or "pubsub", ln))
        elif last == "subscribe" and pubsub:
            out.append(Signal("consume", "Pub/Sub", _pubsub_name(node) or "pubsub", ln))
        elif last in ("get_queue_sender", "get_topic_sender") and has("azure"):
            n = _kw(node, "queue_name", "topic_name") or _arg(node) or "servicebus"
            out.append(Signal("produce", "Azure Service Bus", n, ln))
        elif last in ("get_queue_receiver", "get_subscription_receiver") and has("azure"):
            n = _kw(node, "queue_name", "topic_name") or _arg(node) or "servicebus"
            out.append(Signal("consume", "Azure Service Bus", n, ln))
        elif last == "add_job" and has("apscheduler"):
            trig = _arg(node, 1) or _kw(node, "trigger") or "scheduled"
            target = _dotted(node.args[0]) if node.args else "job"
            out.append(Signal("schedule", "APScheduler", f"{target} ({trig})", ln))
        elif last in PY_HTTP_FUNCS and any(has(m) for m in PY_HTTP_MODS):
            url = _arg(node) or _kw(node, "url")
            if url is None and len(node.args) > 1:
                url = _arg(node, 1)
            if url and (host := _host(url)):
                out.append(Signal("http", "HTTP", host, ln))
    return out


BEDROCK_PY = re.compile(r"""client\(\s*["']bedrock(?:-runtime|-agent-runtime)?["']""")


def _ai_signals(imports: list[tuple[str, int]]) -> list[Signal]:
    """AI model SDK imports (Gemini / Vertex AI, OpenAI, Azure OpenAI, Bedrock, Anthropic)."""
    out: dict[str, Signal] = {}
    for mod, ln in imports:
        name = mod.lower()
        for dep_pat, _env, label, _cloud in AI_SERVICES:
            if label not in out and _match_name(dep_pat, name):
                out[label] = Signal("ai", label, label, ln)
    return list(out.values())


def _pubsub_name(call: ast.Call) -> str | None:
    for a in call.args[:1]:
        if isinstance(a, ast.Call) and _dotted(a.func).endswith(("topic_path", "subscription_path")):
            return _arg(a, 1)
        if (s := _str(a)) is not None:
            return s.rsplit("/", 1)[-1]
    return _kw(call, "topic", "subscription")


# --- regex languages --------------------------------------------------------------------------

S = r"""["'`]([^"'`$\s{}]+)["'`]"""  # a plain string literal (no interpolation)
SC = r"""["'`]([^"'`$\n{}]+)["'`]"""  # a schedule / cron literal (spaces allowed)
Rule = tuple[str, str, "re.Pattern[str]", str | None]  # kind, tech, pattern, gate (substring required in file)


def _r(p: str) -> re.Pattern[str]:
    return re.compile(p, re.M)


JS_RULES: list[Rule] = [
    ("produce", "BullMQ", _r(rf"new\s+Queue\s*(?:<[^>]*>)?\(\s*{S}"), "bull"),
    ("consume", "BullMQ", _r(rf"new\s+Worker\s*(?:<[^>]*>)?\(\s*{S}"), "bull"),
    ("produce", "RabbitMQ", _r(rf"\.sendToQueue\(\s*{S}"), "amqp"),
    ("produce", "RabbitMQ", _r(rf"\.publish\(\s*{S}"), "amqp"),
    ("consume", "RabbitMQ", _r(rf"\.consume\(\s*{S}"), "amqp"),
    ("produce", "Kafka", _r(rf"\.send\(\s*\{{[^}}]*?topic\s*:\s*{S}"), "kafka"),
    ("consume", "Kafka", _r(rf"\.subscribe\(\s*\{{[^}}]*?topics?\s*:\s*\[?\s*{S}"), "kafka"),
    ("produce", "SQS", _r(r"new\s+SendMessage(?:Batch)?Command\(\s*\{[^}]*?QueueUrl\s*:\s*([^,}\n]+)"), "sqs"),
    ("produce", "SQS", _r(r"new\s+SendMessage(?:Batch)?Command\b()"), "sqs"),
    ("consume", "SQS", _r(r"new\s+ReceiveMessageCommand\(\s*\{[^}]*?QueueUrl\s*:\s*([^,}\n]+)"), "sqs"),
    ("consume", "SQS", _r(r"new\s+ReceiveMessageCommand\b()"), "sqs"),
    ("produce", "SNS", _r(r"new\s+PublishCommand\(\s*\{[^}]*?TopicArn\s*:\s*([^,}\n]+)"), "sns"),
    ("produce", "Pub/Sub", _r(rf"\.topic\(\s*{S}\s*\)\s*\.\s*publish"), "pubsub"),
    ("consume", "Pub/Sub", _r(rf"\.subscription\(\s*{S}"), "pubsub"),
    ("produce", "Azure Service Bus", _r(rf"\.createSender\(\s*{S}"), "service-bus"),
    ("consume", "Azure Service Bus", _r(rf"\.createReceiver\(\s*{S}"), "service-bus"),
    ("schedule", "node-cron", _r(rf"\bcron\.schedule\(\s*{SC}"), "cron"),
    ("schedule", "cron", _r(rf"new\s+CronJob\(\s*{SC}"), "cron"),
    ("schedule", "BullMQ repeat", _r(rf"repeat\s*:\s*\{{\s*(?:pattern|cron)\s*:\s*{SC}"), "bull"),
]
JS_DB = [
    (r"@prisma/client", "Prisma"),
    (r"typeorm", "TypeORM"),
    (r"sequelize", "Sequelize"),
    (r"mongoose", "Mongoose"),
    (r"knex", "Knex"),
    (r"drizzle-orm", "Drizzle"),
    (r"pg|postgres", "PostgreSQL driver"),
    (r"mysql2?", "MySQL driver"),
    (r"mongodb", "MongoDB driver"),
    (r"ioredis|redis", "Redis client"),
    (r"@aws-sdk/client-dynamodb|@aws-sdk/lib-dynamodb", "DynamoDB"),
]
JS_IMPORT = _r(r"""(?:from\s+|require\(\s*|import\s+)["']([@\w./-]+)["']""")
JS_HTTP = _r(
    r"""\b(?:fetch|axios(?:\.\w+)?|got(?:\.\w+)?|ky(?:\.\w+)?|request|superagent\.\w+)\(\s*["'`](https?://[^"'`\s]+)"""
)

GO_RULES: list[Rule] = [
    ("produce", "Kafka", _r(rf"kafka\.Writer\{{[^}}]*?Topic\s*:\s*{S}"), "kafka"),
    ("consume", "Kafka", _r(rf"kafka\.ReaderConfig\{{[^}}]*?Topic\s*:\s*{S}"), "kafka"),
    ("produce", "Kafka", _r(rf"ProducerMessage\{{[^}}]*?Topic\s*:\s*{S}"), "sarama"),
    ("consume", "Kafka", _r(rf"ConsumePartition\(\s*{S}"), "sarama"),
    ("produce", "RabbitMQ", _r(rf"\.Publish(?:WithContext)?\([^,)]*,\s*{S}\s*,\s*{S}"), "amqp"),
    ("consume", "RabbitMQ", _r(rf"\.Consume(?:WithContext)?\(\s*(?:ctx,\s*)?{S}"), "amqp"),
    ("produce", "SQS", _r(r"\.SendMessage(?:WithContext)?\(()"), "sqs"),
    ("consume", "SQS", _r(r"\.ReceiveMessage(?:WithContext)?\(()"), "sqs"),
    ("produce", "Pub/Sub", _r(rf"\.Topic\(\s*{S}"), "pubsub"),
    ("consume", "Pub/Sub", _r(rf"\.Subscription\(\s*{S}"), "pubsub"),
    ("schedule", "cron", _r(rf"\.AddFunc\(\s*{SC}"), "cron"),
]
GO_DB = [
    (r"gorm\.io/gorm", "GORM"),
    (r"database/sql", "database/sql"),
    (r"jmoiron/sqlx", "sqlx"),
    (r"jackc/pgx", "PostgreSQL driver"),
    (r"lib/pq", "PostgreSQL driver"),
    (r"go-sql-driver/mysql", "MySQL driver"),
    (r"mongo-driver", "MongoDB driver"),
    (r"go-redis|redis/go-redis", "Redis client"),
    (r"entgo\.io", "Ent"),
]
GO_IMPORT = _r(r"""^\s*(?:import\s+)?(?:\w+\s+)?"([\w./-]+)"\s*$""")
GO_HTTP = _r(r"""\bhttp\.(?:Get|Post|Head|NewRequest(?:WithContext)?)\([^"\n]*"(https?://[^"\s]+)""")

JAVA_RULES: list[Rule] = [
    ("consume", "Kafka", _r(rf"@KafkaListener\([^)]*?topics\s*=\s*\{{?\s*{S}"), None),
    ("consume", "RabbitMQ", _r(rf"@RabbitListener\([^)]*?queues\s*=\s*\{{?\s*{S}"), None),
    ("consume", "JMS", _r(rf"@JmsListener\([^)]*?destination\s*=\s*{S}"), None),
    ("consume", "SQS", _r(rf"@SqsListener\(\s*(?:value\s*=\s*)?\{{?\s*{S}"), None),
    ("produce", "Kafka", _r(rf"[kK]afkaTemplate\s*\.\s*send\(\s*{S}"), None),
    ("produce", "RabbitMQ", _r(rf"[rR]abbitTemplate\s*\.\s*convertAndSend\(\s*{S}"), None),
    ("produce", "JMS", _r(rf"[jJ]msTemplate\s*\.\s*convertAndSend\(\s*{S}"), None),
    ("produce", "Kafka", _r(rf"new\s+ProducerRecord\s*<[^>]*>\s*\(\s*{S}"), None),
    ("schedule", "Spring @Scheduled", _r(rf"@Scheduled\([^)]*?cron\s*=\s*{SC}"), None),
    ("schedule", "Spring @Scheduled", _r(r"@Scheduled\(\s*(fixed(?:Rate|Delay)\w*\s*=\s*[^,)]+)"), None),
]
JAVA_DB = [
    (r"JpaRepository|CrudRepository|@Entity\b|jakarta\.persistence|javax\.persistence", "JPA / Hibernate"),
    (r"JdbcTemplate", "Spring JDBC"),
    (r"MongoRepository|MongoTemplate", "Spring Data MongoDB"),
    (r"RedisTemplate", "Spring Data Redis"),
    (r"org\.jooq", "jOOQ"),
    (r"org\.mybatis|@Mapper\b", "MyBatis"),
]
JAVA_HTTP = _r(
    r"""(?:getForObject|getForEntity|postForObject|postForEntity|exchange|\.uri|baseUrl|URI\.create|new\s+URL|HttpRequest\.newBuilder)\(\s*"(https?://[^"\s]+)"""
)

RUBY_RULES: list[Rule] = [
    ("consume", "Sidekiq", _r(r"include\s+Sidekiq::(?:Worker|Job)\b()"), None),
    ("produce", "Sidekiq", _r(r"\b[A-Z]\w*(?:Worker|Job)\.perform_(?:async|in|at)\b()"), None),
    ("produce", "ActiveJob", _r(r"\b[A-Z]\w*Job\.(?:set\([^)]*\)\.)?perform_later\b()"), None),
    ("schedule", "sidekiq-cron", _r(rf"Sidekiq::Cron::Job\.create\([^)]*?cron\s*(?::|=>)\s*{SC}"), None),
    ("produce", "SQS", _r(r"\.send_message\(()"), "sqs"),
    ("produce", "Kafka", _r(rf"\.(?:produce|deliver_message)\([^)]*?topic\s*:\s*{S}"), "kafka"),
    ("produce", "RabbitMQ", _r(rf"\.publish\([^)]*?routing_key\s*:\s*{S}"), "bunny"),
    ("consume", "RabbitMQ", _r(rf"\.queue\(\s*{S}"), "bunny"),
]
RUBY_DB = [
    (r"<\s*(?:ApplicationRecord|ActiveRecord::Base)\b", "ActiveRecord"),
    (r"include\s+Mongoid::Document", "Mongoid"),
    (r"Sequel\.connect|Sequel::Model", "Sequel"),
    (r"Redis\.new", "Redis client"),
]
RUBY_HTTP = _r(
    r"""(?:HTTParty\.\w+|Faraday\.new|URI(?:\.parse)?|RestClient\.\w+|Net::HTTP\.\w+)\(\s*(?:url:\s*)?["'](https?://[^"'\s]+)"""
)
RUBY_QUEUE_OPT = _r(r"(?:sidekiq_options|queue_as)\s*(?:queue:\s*)?[:\"']([\w-]+)")

CS_RULES: list[Rule] = [
    ("produce", "Azure Service Bus", _r(rf"\.CreateSender\(\s*{S}"), "ServiceBus"),
    ("consume", "Azure Service Bus", _r(rf"\.Create(?:Processor|Receiver)\(\s*{S}"), "ServiceBus"),
    ("produce", "Kafka", _r(rf"\.Produce(?:Async)?\(\s*{S}"), "Kafka"),
    ("consume", "Kafka", _r(rf"\.Subscribe\(\s*{S}"), "Kafka"),
    (
        "produce",
        "RabbitMQ",
        _r(rf"\.BasicPublish\(\s*(?:exchange\s*:\s*)?{S}\s*,\s*(?:routingKey\s*:\s*)?{S}"),
        "RabbitMQ",
    ),
    ("consume", "RabbitMQ", _r(rf"\.BasicConsume\(\s*(?:queue\s*:\s*)?{S}"), "RabbitMQ"),
    ("produce", "SQS", _r(r"\.SendMessageAsync\(()"), "SQS"),
    ("consume", "SQS", _r(r"\.ReceiveMessageAsync\(()"), "SQS"),
    ("schedule", "Hangfire", _r(r"RecurringJob\.AddOrUpdate\b[^;]*?,\s*(Cron\.\w+\([^)]*\)|\"[^\"]+\")"), None),
]
CS_DB = [
    (r"\bDbContext\b|EntityFrameworkCore", "Entity Framework Core"),
    (r"\bDapper\b", "Dapper"),
    (r"MongoDB\.Driver", "MongoDB driver"),
    (r"StackExchange\.Redis", "Redis client"),
    (r"Npgsql", "PostgreSQL driver"),
]
CS_HTTP = _r(
    r"""(?:GetAsync|PostAsync|PutAsync|DeleteAsync|GetStringAsync|GetFromJsonAsync|new\s+Uri)\(\s*\$?"(https?://[^"\s]+)"""
)

REGEX_LANGS: dict[str, tuple[list[Rule], list[tuple[str, str]], re.Pattern[str]]] = {
    "go": (GO_RULES, GO_DB, GO_HTTP),
    "java": (JAVA_RULES, JAVA_DB, JAVA_HTTP),
    "ruby": (RUBY_RULES, RUBY_DB, RUBY_HTTP),
    "csharp": (CS_RULES, CS_DB, CS_HTTP),
}


def _apply_rules(text: str, rules: list[Rule], lower: str) -> list[Signal]:
    out: list[Signal] = []
    seen: set[tuple[str, str, int]] = set()
    for kind, tech, pat, gate in rules:
        if gate and gate.lower() not in lower:
            continue
        for m in pat.finditer(text):
            groups = [g for g in m.groups() if g]
            raw = groups[-1] if groups else ""
            if tech in ("SQS", "SNS"):
                name = _queue_name_from_url(raw.strip().strip("\"'`") if raw else None, tech.lower())
                if not re.fullmatch(r"[\w.-]+", name):
                    name = tech.lower()
            elif kind == "schedule":
                name = raw.strip()[:80] or "scheduled"
            else:
                name = _clean(raw) if raw else "default"
            ln = _line(text, m.start())
            key = (kind, tech, ln)
            if key in seen:  # a generic fallback rule matched the same call
                continue
            seen.add(key)
            out.append(Signal(kind, tech, name, ln))
    return out


def _db_imports(text: str, imports: list[tuple[str, int]], table: list[tuple[str, str]]) -> list[Signal]:
    out: dict[str, Signal] = {}
    for mod, ln in imports:
        for pat, label in table:
            if label not in out and re.fullmatch(rf"(?:.*/)?(?:{pat})(?:/.*)?", mod):
                out[label] = Signal("db", label, label, ln)
    return list(out.values())


def _db_text(text: str, table: list[tuple[str, str]]) -> list[Signal]:
    out: list[Signal] = []
    for pat, label in table:
        if m := re.search(pat, text):
            out.append(Signal("db", label, label, _line(text, m.start())))
    return out


def _http(text: str, pat: re.Pattern[str]) -> list[Signal]:
    out: list[Signal] = []
    for m in pat.finditer(text):
        if host := _host(m.group(1)):
            out.append(Signal("http", "HTTP", host, _line(text, m.start())))
    return out


def _js(text: str) -> list[Signal]:
    lower = text.lower()
    out = _apply_rules(text, JS_RULES, lower)
    imports = [(m.group(1), _line(text, m.start())) for m in JS_IMPORT.finditer(text)]
    out += _db_imports(text, imports, JS_DB)
    out += _ai_signals(imports)
    out += _http(text, JS_HTTP)
    return out


def _regex_lang(lang: str, text: str) -> list[Signal]:
    rules, db, http = REGEX_LANGS[lang]
    out = _apply_rules(text, rules, text.lower())
    if lang == "go":
        imports = [(m.group(1), _line(text, m.start())) for m in GO_IMPORT.finditer(text)]
        out += _db_imports(text, imports, GO_DB)
        out += _ai_signals(imports)
    else:
        out += _db_text(text, db)
    if lang == "ruby" and (qm := RUBY_QUEUE_OPT.search(text)):
        out = [
            Signal(s.kind, s.tech, qm.group(1), s.line) if s.kind == "consume" and s.tech == "Sidekiq" else s
            for s in out
        ]
    out += _http(text, http)
    return out


def _workflow(text: str) -> list[Signal]:
    if not re.search(r"(?m)^\s*schedule\s*:", text):
        return []
    return [
        Signal("schedule", "GitHub Actions schedule", m.group(1), _line(text, m.start()))
        for m in re.finditer(r"""(?m)^\s*-\s*cron\s*:\s*["']([^"']+)["']""", text)
    ]


def _sidekiq_cron_yaml(text: str) -> list[Signal]:
    return [
        Signal("schedule", "sidekiq-cron", m.group(1), _line(text, m.start()))
        for m in re.finditer(r"""(?m)^\s+cron\s*:\s*["']([^"']+)["']""", text)
    ]


def scan_file(path: str, text: str) -> list[Signal]:
    """Signals for one file. Pure and side-effect free; exposed for tests."""
    lower_path = path.lower()
    if lower_path.startswith(".github/workflows/") and lower_path.endswith((".yml", ".yaml")):
        return _workflow(text)
    if posixpath.basename(lower_path) in ("schedule.yml", "sidekiq_cron.yml", "sidekiq-cron.yml"):
        return _sidekiq_cron_yaml(text)
    lang = LANG_BY_EXT.get(posixpath.splitext(lower_path)[1])
    if lang is None:
        return []
    if lang == "python":
        return _python(text)
    if lang == "js":
        return _js(text)
    return _regex_lang(lang, text)


# --- graph integration ------------------------------------------------------------------------


def _candidates(snap: Snapshot) -> list[FileEntry]:
    out: list[FileEntry] = []
    for f in snap.text_files():
        p = f.path.lower()
        is_sched = p.startswith(".github/workflows/") or posixpath.basename(p) in (
            "schedule.yml",
            "sidekiq_cron.yml",
            "sidekiq-cron.yml",
        )
        if not is_sched and (posixpath.splitext(p)[1] not in LANG_BY_EXT or TEST_PATH.search(f.path)):
            continue
        if p.endswith((".min.js", ".d.ts")) or len(f.text or "") > MAX_FILE_CHARS:
            continue
        out.append(f)
    out.sort(key=lambda f: (f.path.count("/"), f.path))
    return out


def _ev_line(g: _Graph, src: str, dst: str, path: str, line: int) -> None:
    e = g.edges.get((src, dst))
    if not e:
        return
    for ev in e["evidence"]:
        if ev.get("path") == path and "line" not in ev:
            ev["line"] = line
            return


def _append(n: dict[str, Any], key: str, item: dict[str, Any]) -> None:
    lst = n.setdefault(key, [])
    if item not in lst and len(lst) < MAX_PER_NODE_LIST:
        lst.append(item)


def enrich(g: _Graph, snap: Snapshot) -> dict[str, int]:
    """Add code-level queues, schedules, outbound hosts and data access to ``g`` in place."""
    files = _candidates(snap)
    stats = {"files_scanned": 0, "signals": 0, "skipped": max(0, len(files) - MAX_FILES)}
    apps = g.apps()
    fallback = apps[0]["id"] if len(apps) == 1 else ""
    queues: dict[tuple[str, str], str] = {}
    producers: dict[str, list[tuple[str, str, int]]] = {}
    consumers: dict[str, list[tuple[str, str, int]]] = {}
    hosts: dict[str, str] = {}
    budget = MAX_TOTAL_CHARS
    for f in files[:MAX_FILES]:
        text = f.text or ""
        budget -= len(text)
        if budget < 0:
            stats["skipped"] += 1
            g.truncated = True
            continue
        stats["files_scanned"] += 1
        signals = scan_file(f.path, text)
        if not signals:
            continue
        stats["signals"] += len(signals)
        owners = _owner(g, f.path) or ([fallback] if fallback else [])
        for s in signals:
            ev = {"path": f.path, "line": s.line}
            if s.kind == "schedule":
                if len(g.jobs) < 40:
                    g.jobs.append({"name": s.name[:80], "kind": s.tech, "schedule": s.name[:80], "evidence": [ev]})
                for o in owners:
                    _append(g.nodes[o], "schedules", {"tech": s.tech, "schedule": s.name[:80], **ev})
                continue
            if s.kind == "ai":
                cloud = next((c for _d, _e, label, c in AI_SERVICES if label == s.tech), None)
                aid = _ai_node(g, s.tech, cloud, f.path, "code")
                for o in owners:
                    g.edge(o, aid, "calls", "inferred", f.path)
                    _ev_line(g, o, aid, f.path, s.line)
                continue
            if s.kind == "db":
                for o in owners:
                    _append(g.nodes[o], "data_access", {"tech": s.tech, **ev})
                store = CODE_STORES.get(s.tech)
                if store:  # a search / cache client in code means that store is part of the architecture
                    sid = g.data(*store, f.path)
                    for o in owners:
                        g.edge(o, sid, "uses", "inferred", f.path)
                        _ev_line(g, o, sid, f.path, s.line)
                continue
            if s.kind == "http":
                for o in owners:
                    _append(g.nodes[o], "outbound_hosts", {"host": s.name, **ev})
                if s.name not in hosts and len(hosts) < MAX_HOST_NODES:
                    hosts[s.name] = g.node(s.name, "external", "External HTTP API", f.path, origin="code")
                hid = hosts.get(s.name)
                for o in owners:
                    if hid:
                        g.edge(o, hid, "calls", "inferred", f.path)
                        _ev_line(g, o, hid, f.path, s.line)
                continue
            key = (s.tech, s.name)
            if key not in queues and s.name in (s.tech.lower(), "default"):
                # an unnamed SQS / SNS / ... client: reuse a queue declared in IaC instead of a duplicate
                same = [n["id"] for n in g.nodes.values() if n["kind"] == "queue" and s.tech in str(n["tech"])]
                if len(same) >= 1:
                    queues[key] = same[0]
            if key not in queues:
                if len(queues) >= MAX_QUEUE_NODES:
                    g.truncated = True
                    continue
                label = "topic" if s.tech in ("Kafka", "SNS", "Pub/Sub") else "queue"
                nid = g.node(f"{s.tech} {label} {s.name}", "queue", s.tech, f.path, origin="code", topic=s.name)
                if not nid:
                    continue
                queues[key] = nid
            qid = queues[key]
            g._ev(g.nodes[qid], f.path)
            bucket = producers if s.kind == "produce" else consumers
            bucket.setdefault(qid, []).extend((o, f.path, s.line) for o in owners)
    for qid, items in producers.items():
        for o, path, line in items:
            g.edge(o, qid, "publishes", "inferred", path)
            _ev_line(g, o, qid, path, line)
    for qid, items in consumers.items():
        for o, path, line in items:
            g.edge(qid, o, "consumes", "inferred", path)
            _ev_line(g, qid, o, path, line)
    return stats
