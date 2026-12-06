"""IaC -> architecture graph (Terraform, CloudFormation/SAM, Bicep, ARM, Pulumi) and cross-cloud mapping.
Fixtures are tiny text files; nothing is executed."""

import json

from acf.domains.review import cloud_map
from acf.domains.review.analyzers import arch_iac, architecture
from acf.domains.review.analyzers.base import load_zip
from tests.test_review_analyzers import make_zip

SENTINEL = "do-not-leak-sentinel"

TERRAFORM = {
    "infra/main.tf": f"""
variable "db_password" {{
  type      = string
  sensitive = true
  default   = "{SENTINEL}"
}}

resource "aws_dynamodb_table" "orders" {{
  name     = "orders"
  hash_key = "id"
}}

resource "aws_sqs_queue" "jobs" {{}}

resource "aws_iam_role" "api_role" {{
  name = "api"
}}

resource "aws_lambda_function" "api" {{
  function_name = "api"
  role          = aws_iam_role.api_role.arn
  environment {{
    variables = {{
      TABLE = aws_dynamodb_table.orders.name # comment aws_s3_bucket.ignored
      PASSWORD = var.db_password
    }}
  }}
  depends_on = [aws_sqs_queue.jobs]
}}
""",
    "infra/edge.tf": """
resource "aws_cloudfront_distribution" "cdn" {
  origin { domain_name = aws_s3_bucket.site.bucket_regional_domain_name }
}
resource "aws_s3_bucket" "site" {}
resource "aws_route53_record" "www" {
  alias { name = aws_cloudfront_distribution.cdn.domain_name }
}
resource "aws_secretsmanager_secret" "db" {}
""",
}

CFN = {
    "template.yaml": f"""
AWSTemplateFormatVersion: '2010-09-09'
Transform: AWS::Serverless-2016-10-31
Parameters:
  DbPassword:
    Type: String
    NoEcho: true
    Default: {SENTINEL}
Resources:
  OrdersTable:
    Type: AWS::DynamoDB::Table
  UploadBucket:
    Type: AWS::S3::Bucket
  ApiFunction:
    Type: AWS::Serverless::Function
    DependsOn: UploadBucket
    Properties:
      Environment:
        Variables:
          TABLE: !Ref OrdersTable
          PW: !Ref DbPassword
          ARN: !GetAtt OrdersTable.Arn
  Topic:
    Type: AWS::SNS::Topic
  Worker:
    Type: AWS::Lambda::Function
    Properties:
      Environment:
        Variables:
          T: !Sub "${{Topic}}"
""",
    "cfn/stack.json": json.dumps(
        {
            "Resources": {
                "Cache": {"Type": "AWS::ElastiCache::ReplicationGroup"},
                "Svc": {"Type": "AWS::ECS::Service", "Properties": {"X": {"Fn::GetAtt": ["Cache", "Endpoint"]}}},
            }
        }
    ),
}

BICEP = {
    "main.bicep": f"""
@secure()
param adminPassword string = '{SENTINEL}'

resource kv 'Microsoft.KeyVault/vaults@2023-07-01' = {{
  name: 'kv-app'
}}

resource db 'Microsoft.DBforPostgreSQL/flexibleServers@2023-06-01-preview' = {{
  name: 'pg-app'
  properties: {{ administratorLoginPassword: adminPassword }}
}}

resource app 'Microsoft.Web/sites@2023-01-01' = {{
  name: 'web-app'
  properties: {{
    siteConfig: {{ appSettings: [ {{ name: 'KV', value: kv.properties.vaultUri }} ] }}
  }}
  dependsOn: [ db ]
}}
""",
}

ARM = {
    "azuredeploy.json": json.dumps(
        {
            "$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentTemplate.json#",
            "parameters": {"sqlPassword": {"type": "securestring", "defaultValue": SENTINEL}},
            "resources": [
                {"type": "Microsoft.Storage/storageAccounts", "name": "stapp"},
                {"type": "Microsoft.Cache/redis", "name": "[parameters('cacheName')]"},
                {
                    "type": "Microsoft.Web/sites",
                    "name": "webapp",
                    "dependsOn": [
                        "[resourceId('Microsoft.Storage/storageAccounts', 'stapp')]",
                        "[resourceId('Microsoft.Cache/redis', parameters('cacheName'))]",
                    ],
                },
            ],
        }
    ),
}

PULUMI = {
    "index.ts": """
import * as gcp from "@pulumi/gcp";
const bucket = new gcp.storage.Bucket("assets", { location: "US" });
const topic = new gcp.pubsub.Topic("events");
const fn = new gcp.cloudfunctions.Function("handler", {
  sourceArchiveBucket: bucket.name,
  eventTrigger: { resource: topic.id },
});
const region = gcp.config.region;
""",
    "py/__main__.py": """
import pulumi
import pulumi_aws as aws
from pulumi_aws import s3

table = aws.dynamodb.Table("users", hash_key="id")
fn = aws.lambda_.Function("worker", environment={"variables": {"T": table.name}},
    opts=pulumi.ResourceOptions(depends_on=[table]))
""",
}


def graph_of(files):
    return architecture.extract(load_zip(make_zip(files)))


def by_type(g):
    return {n["resource_type"]: n for n in g["nodes"] if n.get("iac")}


def edge_set(g):
    return {(e["source"], e["target"]): e for e in g["edges"]}


def test_terraform_components_and_edges():
    g = graph_of(TERRAFORM)
    t = by_type(g)
    assert t["aws_lambda_function"]["category"] == "compute" and t["aws_lambda_function"]["kind"] == "function"
    assert t["aws_dynamodb_table"]["category"] == "db" and t["aws_dynamodb_table"]["provider"] == "aws"
    assert t["aws_cloudfront_distribution"]["category"] == "cdn"
    assert t["aws_route53_record"]["category"] == "dns"
    assert t["aws_secretsmanager_secret"]["category"] == "secrets"
    assert t["aws_iam_role"]["category"] == "iam"
    ev = t["aws_lambda_function"]["evidence"][0]
    assert ev["path"] == "infra/main.tf" and ev["line"] > 1
    e = edge_set(g)
    assert e[("api", "orders")]["kind"] == "uses" and e[("api", "orders")]["basis"] == "declared"
    assert e[("api", "jobs")]["kind"] == "depends_on"
    assert ("api", "api_role") in e
    assert ("cdn", "site") in e and ("www", "cdn") in e
    assert not any(n.get("resource_type") == "aws_s3_bucket" and n["name"] == "ignored" for n in g["nodes"])
    assert SENTINEL not in json.dumps(g)


def test_cloudformation_yaml_tags_and_json():
    g = graph_of(CFN)
    t = by_type(g)
    assert t["AWS::Serverless::Function"]["category"] == "compute"
    assert t["AWS::ElastiCache::ReplicationGroup"]["category"] == "cache"
    assert t["AWS::ECS::Service"]["kind"] == "service"
    e = edge_set(g)
    assert e[("apifunction", "orderstable")]["kind"] == "uses"
    assert e[("apifunction", "uploadbucket")]["kind"] == "depends_on"
    assert ("worker", "topic") in e
    assert ("svc", "cache") in e
    assert SENTINEL not in json.dumps(g)


def test_bicep():
    g = graph_of(BICEP)
    t = by_type(g)
    assert t["Microsoft.KeyVault/vaults"]["category"] == "secrets"
    assert t["Microsoft.DBforPostgreSQL/flexibleServers"]["category"] == "db"
    assert t["Microsoft.Web/sites"]["provider"] == "azure"
    e = edge_set(g)
    assert e[("app", "kv")]["kind"] == "uses" and e[("app", "db")]["kind"] == "depends_on"
    assert SENTINEL not in json.dumps(g)


def test_arm():
    g = graph_of(ARM)
    t = by_type(g)
    assert t["Microsoft.Storage/storageAccounts"]["category"] == "storage"
    assert t["Microsoft.Cache/redis"]["category"] == "cache"
    e = edge_set(g)
    assert ("webapp", "stapp") in e and ("webapp", "redis") in e
    assert SENTINEL not in json.dumps(g)


def test_pulumi_ts_and_python():
    g = graph_of(PULUMI)
    t = by_type(g)
    assert t["gcp.storage.Bucket"]["category"] == "storage" and t["gcp.storage.Bucket"]["provider"] == "gcp"
    assert t["gcp.pubsub.Topic"]["category"] == "queue"
    assert t["gcp.cloudfunctions.Function"]["kind"] == "function"
    assert t["aws.dynamodb.Table"]["category"] == "db"
    assert t["aws.lambda_.Function"]["kind"] == "function"
    e = edge_set(g)
    assert ("handler", "assets") in e and ("handler", "events") in e
    assert e[("worker", "users")]["kind"] == "depends_on"


def test_classify_and_unknown():
    assert arch_iac.classify("aws_lambda_function")[1] == "compute"
    assert arch_iac.classify("AWS::Lambda::Function")[2] == "function"
    assert arch_iac.classify("google_sql_database_instance")[1] == "db"
    assert arch_iac.classify("azurerm_key_vault")[1] == "secrets"
    assert arch_iac.classify("random_password") is None
    assert arch_iac.classify("aws_iam_policy") is None


def test_cross_cloud_equivalents():
    g = graph_of(TERRAFORM)
    t = cloud_map.target_architectures(g, {})
    rows = {r["name"]: r for r in t["clouds"]["aws"]["rows"]}
    assert rows["orders"]["service"] == "Amazon DynamoDB" and rows["orders"]["existing"] is True
    azure = {r["name"]: r for r in t["clouds"]["azure"]["rows"]}
    gcp = {r["name"]: r for r in t["clouds"]["gcp"]["rows"]}
    assert azure["orders"]["service"] == "Azure Cosmos DB" and gcp["orders"]["service"].startswith("Firestore")
    assert azure["api"]["service"] == "Azure Functions" and gcp["cdn"]["service"] == "Cloud CDN"
    assert gcp["www"]["service"] == "Cloud DNS" and azure["db"]["service"] == "Azure Key Vault"
    bicep = cloud_map.target_architectures(graph_of(BICEP), {})
    assert {r["name"]: r for r in bicep["clouds"]["azure"]["rows"]}["kv"]["service"] == "Azure Key Vault"
    assert {r["name"]: r for r in bicep["clouds"]["aws"]["rows"]}["kv"]["service"] == "AWS Secrets Manager"
    assert "flowchart LR" in t["clouds"]["gcp"]["mermaid"]
