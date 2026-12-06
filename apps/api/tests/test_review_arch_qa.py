"""Regression fixtures for live-QA architecture defects. The fixtures are trimmed copies of the layout of
public sample repositories (GoogleCloudPlatform/microservices-demo, dockersamples/example-voting-app,
aws-samples/aws-serverless-shopping-cart, terraform-aws-modules/terraform-aws-vpc). Never executed."""

import json

from acf.domains.review import cloud_map
from acf.domains.review.analyzers import architecture
from acf.domains.review.analyzers.base import load_zip
from tests.test_review_analyzers import make_zip


def graph_of(files):
    return architecture.extract(load_zip(make_zip(files)))


def nodes(g):
    return {n["id"]: n for n in g["nodes"]}


def edges(g):
    return {(e["source"], e["target"]): e for e in g["edges"]}


# --- 1. no fake externals from manifest metadata ------------------------------------------------------

METADATA_REPO = {
    "Dockerfile": "FROM node:22\n",
    "package.json": json.dumps(
        {
            "name": "shop",
            "repository": {"type": "git", "url": "https://github.com/acme/shop.git"},
            "bugs": "https://github.com/acme/shop/issues",
            "homepage": "https://github.com/acme/shop#readme",
            "dependencies": {"express": "^5", "left-pad": "https://github.com/acme/left-pad/tarball/v1"},
        }
    ),
    "svc/go.mod": "module github.com/acme/shop/svc\n\ngo 1.23\n\nrequire (\n"
    "\tgithub.com/gorilla/mux v1.8.1\n\tgithub.com/sirupsen/logrus v1.9.3\n)\n",
    "svc/Dockerfile": "FROM golang:1.23 AS build\nFROM gcr.io/distroless/static\n",
    "lib/build.gradle": "plugins { id 'java' }\nrepositories { maven { url 'https://maven.pkg.github.com/acme/x' } }\n"
    "dependencies {\n  implementation 'io.grpc:grpc-netty:1.60.0'\n}\n",
    "README.md": "See https://github.com/acme/shop and the Stripe docs.\n",
    "docker-compose.yml": "services:\n  web:\n    build: .\n  svc:\n    build: ./svc\n",
}


def test_manifest_metadata_and_module_paths_never_create_github_external():
    g = graph_of(METADATA_REPO)
    assert not [n for n in g["nodes"] if n["kind"] == "external"], g["nodes"]


def test_real_sdk_dependency_and_env_still_create_externals():
    files = {
        **METADATA_REPO,
        "package.json": json.dumps({"dependencies": {"express": "^5", "@octokit/rest": "^21", "stripe": "^17"}}),
    }
    g = graph_of(files)
    n = nodes(g)
    assert n["github_api"]["kind"] == "external" and n["stripe"]["kind"] == "external"
    assert ("web", "github_api") in edges(g)


def test_dependency_names_ignore_urls():
    names = architecture.dependency_names(
        "package.json",
        json.dumps({"repository": "github:acme/x", "dependencies": {"stripe": "1"}, "devDependencies": {"jest": "1"}}),
    )
    assert names == ["stripe", "jest"]
    go = architecture.dependency_names(
        "go.mod", "module github.com/me/app\nrequire github.com/stripe/stripe-go v76.0.0\n"
    )
    assert go == ["github.com/stripe/stripe-go"]


# --- 2. microservices-demo: env-value edges, per-component tech, gRPC, AI, tooling ------------------------


def _deployment(name: str, env: dict[str, str], port: int) -> str:
    env_yaml = "".join(f'        - name: {k}\n          value: "{v}"\n' for k, v in env.items())
    return f"""apiVersion: apps/v1
kind: Deployment
metadata:
  name: {name}
spec:
  selector:
    matchLabels:
      app: {name}
  template:
    metadata:
      labels:
        app: {name}
    spec:
      containers:
      - name: server
        image: {name}
        ports:
        - containerPort: {port}
        env:
{env_yaml}---
apiVersion: v1
kind: Service
metadata:
  name: {name}
spec:
  selector:
    app: {name}
  ports:
  - port: {port}
"""


MICRO = {
    "kubernetes-manifests/frontend.yaml": _deployment(
        "frontend",
        {
            "PORT": "8080",
            "PRODUCT_CATALOG_SERVICE_ADDR": "productcatalogservice:3550",
            "CART_SERVICE_ADDR": "cartservice:7070",
            "SHOPPING_ASSISTANT_SERVICE_ADDR": "shoppingassistantservice:80",
            "CURRENCY_SERVICE_ADDR": "currency.default.svc.cluster.local:7000",
        },
        8080,
    ),
    "kubernetes-manifests/productcatalogservice.yaml": _deployment("productcatalogservice", {"PORT": "3550"}, 3550),
    "kubernetes-manifests/cartservice.yaml": _deployment("cartservice", {"REDIS_ADDR": "redis-cart:6379"}, 7070)
    + """---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: redis-cart
spec:
  template:
    spec:
      containers:
      - name: redis
        image: redis:alpine
""",
    "kubernetes-manifests/currencyservice.yaml": _deployment("currencyservice", {"PORT": "7000"}, 7000).replace(
        "  name: currencyservice\nspec:\n  selector:\n    app: currencyservice\n  ports",
        "  name: currency\nspec:\n  selector:\n    app: currencyservice\n  ports",
    ),
    "kubernetes-manifests/shoppingassistantservice.yaml": _deployment("shoppingassistantservice", {}, 8080),
    "kubernetes-manifests/loadgenerator.yaml": _deployment(
        "loadgenerator", {"FRONTEND_ADDR": "frontend:80", "USERS": "10"}, 8089
    ),
    "src/frontend/Dockerfile": "FROM --platform=$BUILDPLATFORM golang:1.23-alpine AS builder\n"
    "FROM gcr.io/distroless/static\nEXPOSE 8080\n",
    "src/frontend/go.mod": "module github.com/GoogleCloudPlatform/microservices-demo/src/frontend\n\nrequire (\n"
    "\tgithub.com/gorilla/mux v1.8.1\n\tgoogle.golang.org/grpc v1.70.0\n)\n",
    "src/productcatalogservice/Dockerfile": "FROM golang:1.23-alpine AS builder\nFROM gcr.io/distroless/static\n",
    "src/productcatalogservice/go.mod": "module github.com/x/productcatalogservice\n",
    "src/cartservice/src/Dockerfile": "FROM mcr.microsoft.com/dotnet/sdk:9.0 AS builder\n"
    "FROM mcr.microsoft.com/dotnet/runtime-deps:9.0\n",
    "src/cartservice/src/cartservice.csproj": '<Project Sdk="Microsoft.NET.Sdk.Web">\n'
    '  <ItemGroup><PackageReference Include="Grpc.AspNetCore" Version="2.67.0" /></ItemGroup>\n</Project>\n',
    "src/cartservice/src/protos/Cart.proto": 'syntax = "proto3";\n',
    "src/currencyservice/Dockerfile": "FROM node:22-alpine AS builder\nFROM alpine:3.20\n",
    "src/currencyservice/package.json": json.dumps({"dependencies": {"@grpc/grpc-js": "^1"}}),
    "src/shoppingassistantservice/Dockerfile": "FROM python:3.12-slim AS base\nFROM base\n",
    "src/shoppingassistantservice/requirements.in": "flask\nlangchain-google-genai\n",
    "src/shoppingassistantservice/requirements.txt": "flask==3.1.0\ngrpcio==1.70.0\n    # via google-api-core\n",
    "src/shoppingassistantservice/app.py": "from langchain_google_genai import ChatGoogleGenerativeAI\n"
    "from flask import Flask\n",
    "src/loadgenerator/Dockerfile": "FROM python:3.12-slim\n",
    "src/loadgenerator/locustfile.py": "from locust import HttpUser\n",
    "protos/demo.proto": 'syntax = "proto3";\n',
}


def test_env_values_resolve_service_to_service_edges():
    g = graph_of(MICRO)
    e = edges(g)
    assert e[("frontend", "productcatalogservice")]["kind"] == "calls"
    assert e[("frontend", "productcatalogservice")]["basis"] == "declared"
    assert ("frontend", "cartservice") in e and ("frontend", "shoppingassistantservice") in e
    assert ("frontend", "currencyservice") in e  # via the Kubernetes Service name "currency"
    assert e[("cartservice", "redis_cart")]["kind"] == "uses"
    assert e[("frontend", "cartservice")]["protocol"] == "gRPC"
    assert any(ev.get("env") == "CART_SERVICE_ADDR" for ev in e[("frontend", "cartservice")]["evidence"])
    dumped = json.dumps(g)
    assert "productcatalogservice:3550" not in dumped and "redis-cart:6379" not in dumped  # values never stored


def test_per_component_tech_from_dockerfile_and_manifests():
    n = nodes(graph_of(MICRO))
    assert n["frontend"]["root"] == "src/frontend" and n["frontend"]["language"] == "Go"
    assert n["frontend"]["tech"] == "Go (gRPC)"
    assert n["cartservice"]["root"] == "src/cartservice" and n["cartservice"]["language"] == ".NET (C#)"
    assert n["cartservice"]["protocol"] == "gRPC" and n["cartservice"]["tech"] == "ASP.NET Core (gRPC)"
    assert n["currencyservice"]["tech"] == "Node.js (gRPC)"
    assert n["productcatalogservice"]["language"] == "Go"
    # gRPC only from the component's own direct deps / protos, not a pip-compiled lock file
    assert n["shoppingassistantservice"]["tech"] == "Flask" and "protocol" not in n["shoppingassistantservice"]


def test_ai_sdk_usage_becomes_ai_dependency():
    g = graph_of(MICRO)
    n = nodes(g)
    assert n["gemini_api"]["kind"] == "ai" and n["gemini_api"]["ai_provider"] == "gcp"
    assert ("shoppingassistantservice", "gemini_api") in edges(g)
    t = cloud_map.target_architectures(g, {"has_kubernetes": True})
    rows = {r["component"]: r for r in t["clouds"]["aws"]["rows"]}
    assert rows["gemini_api"]["service"] == "Amazon Bedrock"
    assert {r["component"]: r for r in t["clouds"]["gcp"]["rows"]}["gemini_api"].get("existing") is True


def test_ai_detection_from_code_and_env():
    g = graph_of(
        {
            "Dockerfile": "FROM python:3.12\n",
            "requirements.txt": "fastapi\nboto3\n",
            "app.py": "import boto3\nclient = boto3.client('bedrock-runtime')\n",
            "worker/Dockerfile": "FROM node:22\n",
            "worker/package.json": json.dumps({"dependencies": {"@azure/openai": "^2"}}),
            "docker-compose.yml": "services:\n  api:\n    build: .\n    environment:\n      OPENAI_API_KEY: x\n"
            "  worker:\n    build: ./worker\n",
        }
    )
    n = nodes(g)
    assert n["amazon_bedrock"]["kind"] == "ai" and n["openai_api"]["kind"] == "ai"
    assert n["azure_openai"]["ai_provider"] == "azure"
    e = edges(g)
    assert ("api", "amazon_bedrock") in e and ("api", "openai_api") in e and ("worker", "azure_openai") in e


def test_load_generator_is_tooling_not_target():
    g = graph_of(MICRO)
    assert "loadgenerator" not in nodes(g)
    assert any(t["name"] == "loadgenerator" for t in g["tooling"])
    assert not any("loadgenerator" in (e["source"], e["target"]) for e in g["edges"])
    t = cloud_map.target_architectures(g, {"has_kubernetes": True})
    assert "loadgenerator" not in {r["component"] for r in t["clouds"]["aws"]["rows"]}
    assert t["tooling"] == ["loadgenerator"]


# --- 3. example-voting-app: test compose, healthchecks, volumes, one-off jobs -------------------------------

VOTING = {
    "docker-compose.yml": """
services:
  vote:
    build:
      context: ./vote
    depends_on:
      redis:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost"]
    ports: ["8080:80"]
  result:
    build: ./result
    depends_on:
      db:
        condition: service_healthy
  worker:
    build:
      context: ./worker
    depends_on:
      redis:
        condition: service_healthy
      db:
        condition: service_healthy
  redis:
    image: redis:alpine
    volumes:
      - "./healthchecks:/healthchecks"
    healthcheck:
      test: /healthchecks/redis.sh
  db:
    image: postgres:15-alpine
    volumes:
      - "db-data:/var/lib/postgresql/data"
    healthcheck:
      test: /healthchecks/postgres.sh
  seed:
    build: ./seed-data
    profiles: ["seed"]
    depends_on:
      vote:
        condition: service_healthy
    restart: "no"
volumes:
  db-data:
""",
    "result/docker-compose.test.yml": """
services:
  test:
    build: ./tests
    depends_on: [vote, result, worker]
  sut:
    build: ./tests/
    depends_on: [vote]
  vote:
    build: ../vote
  result:
    build: .
  worker:
    build: ../worker
""",
    "vote/Dockerfile": "FROM python:3.11-slim AS base\n",
    "vote/requirements.txt": "Flask\nRedis\n",
    "result/Dockerfile": "FROM node:18-slim\n",
    "result/package.json": json.dumps({"dependencies": {"express": "^4", "pg": "^8"}}),
    "result/tests/Dockerfile": "FROM node:8.9-slim\n",
    "worker/Dockerfile": "FROM mcr.microsoft.com/dotnet/sdk:7.0 AS build\n",
    "worker/Worker.csproj": '<Project Sdk="Microsoft.NET.Sdk"><ItemGroup>'
    '<PackageReference Include="Npgsql" Version="7.0.0" /></ItemGroup></Project>\n',
    "seed-data/Dockerfile": "FROM python:3.9-slim\n",
    "k8s-specifications/worker-deployment.yaml": """apiVersion: apps/v1
kind: Deployment
metadata:
  name: worker
spec:
  replicas: 1
  template:
    spec:
      containers:
      - image: dockersamples/examplevotingapp_worker
        name: worker
""",
    "k8s-specifications/vote-deployment.yaml": """apiVersion: apps/v1
kind: Deployment
metadata:
  name: vote
spec:
  template:
    spec:
      containers:
      - image: dockersamples/examplevotingapp_vote
        name: vote
""",
    "k8s-specifications/seed-job.yaml": """apiVersion: batch/v1
kind: Job
metadata:
  name: migrate-db
spec:
  template:
    spec:
      containers:
      - image: acme/migrate
""",
}


def test_test_compose_files_do_not_merge_into_production():
    g = graph_of(VOTING)
    n = nodes(g)
    assert set(n) >= {"vote", "result", "worker", "redis", "db"}
    assert "sut" not in n and "test" not in n
    assert {t["name"] for t in g["tooling"]} >= {"sut", "test"}
    assert ("sut", "vote") not in edges(g)
    assert n["result"]["root"] == "result"  # not result/tests from the test compose file


def test_compose_healthcheck_named_volume_and_one_off_jobs():
    g = graph_of(VOTING)
    n = nodes(g)
    assert n["db"]["healthcheck"] is True and n["db"]["stateful"] is True
    assert n["redis"]["healthcheck"] is True and n["redis"]["stateful"] is False  # bind mount only
    assert n["vote"]["healthcheck"] is True
    assert "seed" not in n and "migrate_db" not in n
    jobs = {j["name"]: j for j in g["jobs"]}
    assert jobs["seed"]["kind"] == "One-off job (Compose)" and jobs["migrate-db"]["kind"] == "Kubernetes Job"
    assert n["vote"]["tech"] == "Flask" and n["result"]["tech"] == "Express"
    assert n["worker"]["language"] == ".NET (C#)"


# --- 4. one compute platform per cloud --------------------------------------------------------------------


def test_all_long_running_containers_share_one_platform():
    g = graph_of(VOTING)
    t = cloud_map.target_architectures(g, {"has_kubernetes": True, "has_docker": True})
    assert t["platform"]["key"] == "kubernetes" and "Kubernetes" in t["platform"]["reason"]
    for cloud in cloud_map.CLOUDS:
        rows = {r["component"]: r["service"] for r in t["clouds"][cloud]["rows"]}
        assert rows["vote"] == rows["result"] == rows["worker"] == t["clouds"][cloud]["platform"]
    compose_only = graph_of({k: v for k, v in VOTING.items() if not k.startswith("k8s-")})
    t2 = cloud_map.target_architectures(compose_only, {"has_docker": True})
    assert t2["platform"]["key"] == "containers"
    for cloud in cloud_map.CLOUDS:
        services = {
            r["service"].split(" (")[0] for r in t2["clouds"][cloud]["rows"] if r["kind"] in ("service", "worker")
        }
        assert services == {t2["clouds"][cloud]["platform"]}, services


# --- 5. SAM in sub-directories and the terraform-aws-vpc module -------------------------------------------

SAM_CART = """AWSTemplateFormatVersion: "2010-09-09"
Transform: AWS::Serverless-2016-10-31
Globals:
  Function:
    Runtime: python3.12
    Environment:
      Variables:
        TABLE_NAME: !Ref DynamoDBShoppingCartTable
Resources:
  CartApi:
    Type: AWS::Serverless::Api
    Properties:
      StageName: Prod
  ListCartRole:
    Type: AWS::IAM::Role
  AddToCartRole:
    Type: AWS::IAM::Role
  ApiRole:
    Type: AWS::IAM::Role
  ListCartFunction:
    Type: AWS::Serverless::Function
    Properties:
      Role: !GetAtt ListCartRole.Arn
      Events:
        ListCart:
          Type: Api
          Properties:
            RestApiId: !Ref CartApi
            Path: /cart
            Method: get
  DeleteFromCartFunction:
    Type: AWS::Serverless::Function
    Properties:
      Role: !GetAtt AddToCartRole.Arn
      Events:
        RetrieveFromSQS:
          Type: SQS
          Properties:
            Queue: !GetAtt CartDeleteSQSQueue.Arn
  CartDBStreamHandler:
    Type: AWS::Serverless::Function
    Properties:
      Events:
        Stream:
          Type: DynamoDB
          Properties:
            Stream: !GetAtt DynamoDBShoppingCartTable.StreamArn
            StartingPosition: TRIM_HORIZON
  DynamoDBShoppingCartTable:
    Type: AWS::DynamoDB::Table
  CartDeleteSQSQueue:
    Type: AWS::SQS::Queue
  CartApiUrl:
    Type: AWS::SSM::Parameter
    Properties:
      Value: !Sub "https://${CartApi}.execute-api.${AWS::Region}.amazonaws.com/Prod"
"""
SAM_AUTH = """AWSTemplateFormatVersion: "2010-09-09"
Resources:
  CognitoUserPool:
    Type: AWS::Cognito::UserPool
  UserPoolClient:
    Type: AWS::Cognito::UserPoolClient
    Properties:
      UserPoolId: !Ref CognitoUserPool
  UserPoolSSM:
    Type: AWS::SSM::Parameter
    Properties:
      Value: !Ref CognitoUserPool
  UserPoolArnSSM:
    Type: AWS::SSM::Parameter
    Properties:
      Value: !GetAtt CognitoUserPool.Arn
"""
SAM_PRODUCT = """Transform: AWS::Serverless-2016-10-31
Resources:
  GetProductFunction:
    Type: AWS::Serverless::Function
    Properties:
      Events:
        ListCart:
          Type: Api
          Properties:
            Path: /product/{product_id}
            Method: get
"""


def test_sam_templates_in_subdirectories():
    g = graph_of(
        {
            "backend/shoppingcart-service.yaml": SAM_CART,
            "backend/auth.yaml": SAM_AUTH,
            "backend/product-mock.yaml": SAM_PRODUCT,
        }
    )
    n = nodes(g)
    e = edges(g)
    assert n["listcartfunction"]["kind"] == "function" and n["listcartfunction"]["resource_type"].startswith(
        "AWS::Serverless"
    )
    assert e[("cartapi", "listcartfunction")]["kind"] == "routes"
    assert e[("cartdeletesqsqueue", "deletefromcartfunction")]["kind"] == "triggers"
    assert e[("dynamodbshoppingcarttable", "cartdbstreamhandler")]["kind"] == "triggers"
    assert ("listcartfunction", "dynamodbshoppingcarttable") in e  # Globals environment reference
    assert ("listcartfunction", "cartapi") not in e  # the event is not an outbound call
    assert n["serverlessrestapi"]["kind"] == "ingress" and ("serverlessrestapi", "getproductfunction") in e
    assert n["cognitouserpool"]["kind"] == "identity" and n["cognitouserpool"]["tech"] == "Amazon Cognito"
    assert any("Cognito" in a["approach"] for a in g["auth"])
    params = [x for x in g["nodes"] if x.get("equivalence") == "config"]
    assert len(params) == 1 and params[0]["resource_count"] == 3  # SSM parameters grouped
    roles = [x for x in g["nodes"] if x.get("equivalence") == "iam"]
    assert len(roles) == 1 and roles[0]["resource_count"] == 3
    t = cloud_map.target_architectures(g, {})
    azure = {r["component"]: r["service"] for r in t["clouds"]["azure"]["rows"]}
    assert azure["cognitouserpool"] == "Microsoft Entra External ID"
    assert azure[params[0]["id"]] == "Azure App Configuration"
    assert t["platform"]["key"] == "serverless" and t["clouds"]["aws"]["platform"] == "AWS Lambda"


VPC_MAIN = """
locals {
  vpc_id = try(aws_vpc_ipv4_cidr_block_association.this[0].vpc_id, aws_vpc.this[0].id, "")
}
resource "aws_vpc" "this" {
  count      = 1
  cidr_block = var.cidr
}
resource "aws_vpc_ipv4_cidr_block_association" "this" {
  vpc_id = aws_vpc.this[0].id
}
resource "aws_subnet" "public" {
  vpc_id = local.vpc_id
}
resource "aws_subnet" "private" {
  vpc_id = local.vpc_id
}
resource "aws_subnet" "database" {
  vpc_id = local.vpc_id
}
resource "aws_route_table" "public" {
  vpc_id = local.vpc_id
}
resource "aws_route" "public_internet_gateway" {
  route_table_id = aws_route_table.public[0].id
  gateway_id     = aws_internet_gateway.this[0].id
}
resource "aws_network_acl" "public" {
  vpc_id = local.vpc_id
}
resource "aws_internet_gateway" "this" {
  vpc_id = local.vpc_id
}
resource "aws_egress_only_internet_gateway" "this" {
  vpc_id = local.vpc_id
}
resource "aws_eip" "nat" {
  domain = "vpc"
}
resource "aws_nat_gateway" "this" {
  allocation_id = aws_eip.nat[0].id
  subnet_id     = aws_subnet.public[0].id
  depends_on    = [aws_internet_gateway.this]
}
resource "aws_default_security_group" "this" {
  vpc_id = aws_vpc.this[0].id
}
"""
VPC_FLOW = """
resource "aws_flow_log" "this" {
  log_destination = aws_cloudwatch_log_group.flow_log[0].arn
  iam_role_arn    = aws_iam_role.vpc_flow_log_cloudwatch[0].arn
  vpc_id          = local.vpc_id
}
resource "aws_cloudwatch_log_group" "flow_log" {
  name = "flow"
}
resource "aws_iam_role" "vpc_flow_log_cloudwatch" {
  name_prefix = "vpc-flow-log-role-"
}
"""
VPC_ENDPOINTS = """
resource "aws_vpc_endpoint" "this" {
  vpc_id             = var.vpc_id
  security_group_ids = [aws_security_group.this[0].id]
}
resource "aws_security_group" "this" {
  vpc_id = var.vpc_id
}
"""


def test_terraform_vpc_module_grouped_network_components():
    g = graph_of(
        {
            "main.tf": VPC_MAIN,
            "vpc-flow-logs.tf": VPC_FLOW,
            "modules/vpc-endpoints/main.tf": VPC_ENDPOINTS,
            "examples/complete/main.tf": 'module "vpc" {\n  source = "../../"\n}\n',
        }
    )
    net = {n["equivalence"]: n for n in g["nodes"] if n.get("category") == "network"}
    assert set(net) == {"network", "igw", "nat", "firewall", "flowlogs", "endpoints"}
    assert net["network"]["resource_count"] >= 8 and net["network"]["grouped"] is True
    assert len(g["nodes"]) <= 8  # not one node per subnet / route / ACL
    e = edges(g)
    vpc = net["network"]["id"]
    assert (net["igw"]["id"], vpc) in e and (net["flowlogs"]["id"], vpc) in e  # through local.vpc_id
    assert e[(net["nat"]["id"], net["igw"]["id"])]["kind"] == "depends_on"
    t = cloud_map.target_architectures(g, {})
    gcp = {r["component"]: r["service"] for r in t["clouds"]["gcp"]["rows"]}
    assert gcp[vpc] == "VPC network" and gcp[net["nat"]["id"]] == "Cloud NAT"


def test_terraform_event_source_mapping_edge():
    g = graph_of(
        {
            "main.tf": """
resource "aws_sqs_queue" "jobs" {}
resource "aws_lambda_function" "worker" {
  function_name = "worker"
}
resource "aws_lambda_event_source_mapping" "jobs" {
  event_source_arn = aws_sqs_queue.jobs.arn
  function_name    = aws_lambda_function.worker.arn
}
"""
        }
    )
    assert edges(g)[("jobs", "worker")]["kind"] == "triggers"


# --- 6. truncation keeps the most connected components ------------------------------------------------------


def test_truncation_keeps_most_connected_components():
    lonely = "\n".join(f"  lonely{i}:\n    image: example/lonely{i}" for i in range(45))
    hub = "  hub:\n    image: example/hub\n    depends_on: [a, b, c]\n"
    spokes = "".join(f"  {x}:\n    image: example/{x}\n" for x in "abc")
    g = graph_of({"docker-compose.yml": f"services:\n{lonely}\n{hub}{spokes}"})
    ids = set(nodes(g))
    assert g["truncated"] is True and len(g["nodes"]) == architecture.MAX_NODES
    assert {"hub", "a", "b", "c"} <= ids
    assert len(g["edges"]) == 3 and g["total_nodes"] == 49
    assert "most connected" in g["truncation"]["label"] and g["truncation"]["shown_nodes"] == 40
