"""Cloud connectors. AWS is mocked with moto (no real AWS calls); Azure/GCP with httpx.MockTransport."""

import json
import os
from urllib.parse import parse_qs, urlparse

import boto3
import httpx
import jwt
import pytest
import yaml
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from moto import mock_aws
from pydantic import SecretStr

from acf.config import get_settings
from acf.domains.integrations import aws, federated
from tests.test_rbac import _invite
from tests.test_reviews_api import setup_project, wait_review

ACCOUNT = "123456789012"  # moto's default account
PRINCIPAL = "arn:aws:iam::999999999999:role/acf-platform"


class _CfnLoader(yaml.SafeLoader):
    pass


_CfnLoader.add_multi_constructor("!", lambda loader, suffix, node: {suffix: loader.construct_scalar(node)})


@pytest.fixture
def aws_env():
    s = get_settings()
    saved = s.aws_platform_principal_arn
    s.aws_platform_principal_arn = PRINCIPAL
    env = {
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_SESSION_TOKEN": "testing",
        "AWS_DEFAULT_REGION": "us-east-1",
    }
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    with mock_aws():
        yield s
    for k, v in old.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    s.aws_platform_principal_arn = saved


def _role() -> str:
    iam = boto3.client("iam", region_name="us-east-1")
    return iam.create_role(RoleName="AcfReadOnly", AssumeRolePolicyDocument="{}")["Role"]["Arn"]


def _seed_account() -> None:
    ec2 = boto3.client("ec2", region_name="us-east-1")
    ec2.run_instances(ImageId="ami-12c6146b", MinCount=1, MaxCount=1, InstanceType="t2.micro")
    ec2.create_volume(AvailabilityZone="us-east-1a", Size=10, VolumeType="gp2")
    sg = ec2.create_security_group(GroupName="db-open", Description="x")["GroupId"]
    ec2.authorize_security_group_ingress(
        GroupId=sg,
        IpPermissions=[{"IpProtocol": "tcp", "FromPort": 5432, "ToPort": 5432, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]}],
    )
    ssh = ec2.create_security_group(GroupName="ssh-open", Description="x")["GroupId"]
    ec2.authorize_security_group_ingress(
        GroupId=ssh,
        IpPermissions=[{"IpProtocol": "tcp", "FromPort": 22, "ToPort": 22, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]}],
    )
    boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="acme-open-data")
    boto3.client("rds", region_name="us-east-1").create_db_instance(
        DBInstanceIdentifier="shop-db",
        DBInstanceClass="db.t3.micro",
        Engine="postgres",
        AllocatedStorage=20,
        MasterUsername="admin",
        MasterUserPassword="password123",
        PubliclyAccessible=True,
        MultiAZ=False,
        StorageEncrypted=False,
    )
    iam = boto3.client("iam", region_name="us-east-1")
    iam.create_user(UserName="alice")
    iam.create_login_profile(UserName="alice", Password="Passw0rd!Passw0rd")


async def _connect_aws(client, u) -> tuple[dict, str]:
    r = await client.post("/api/v1/integrations/aws/connect", json={"account_id": ACCOUNT}, headers=u.h())
    assert r.status_code == 201, r.text
    body = r.json()
    q = parse_qs(urlparse(body["quick_create_url"]).fragment.split("?", 1)[1])
    return body, q["param_ExternalId"][0]


def test_template_is_read_only_with_external_id():
    doc = yaml.load(aws.template(), Loader=_CfnLoader)
    resources = doc["Resources"]
    assert list(resources) == ["ReadOnlyRole"]  # nothing but the role
    role = resources["ReadOnlyRole"]
    assert role["Type"] == "AWS::IAM::Role"
    props = role["Properties"]
    assert set(props["ManagedPolicyArns"]) == {
        "arn:aws:iam::aws:policy/SecurityAudit",
        "arn:aws:iam::aws:policy/job-function/ViewOnlyAccess",
    }
    stmt = props["AssumeRolePolicyDocument"]["Statement"]
    assert len(stmt) == 1 and stmt[0]["Action"] == "sts:AssumeRole"
    assert stmt[0]["Principal"] == {"AWS": {"Ref": "TrustedPrincipalArn"}}
    assert stmt[0]["Condition"] == {"StringEquals": {"sts:ExternalId": {"Ref": "ExternalId"}}}
    actions = [a for p in props["Policies"] for s in p["PolicyDocument"]["Statement"] for a in s["Action"]]
    assert actions == ["ce:GetCostAndUsage"]
    text = aws.template()
    assert "AdministratorAccess" not in text and "ReadOnlyAccess\n" not in text and "*:*" not in text


async def test_aws_not_configured_and_template_public(client, make_user):
    u = await make_user("awsn")
    await u.create_org()
    r = await client.post("/api/v1/integrations/aws/connect", json={"account_id": ACCOUNT}, headers=u.h())
    assert r.status_code == 409 and r.json()["code"] == "aws_not_configured"
    t = await client.get("/api/v1/integrations/aws/template.yaml")
    assert t.status_code == 200 and "sts:ExternalId" in t.text


async def test_aws_connect_verify_scan_and_review(client, make_user, aws_env):
    u = await make_user("aws")
    pid = await setup_project(u)
    cat = {c["key"]: c for c in (await client.get("/api/v1/integrations/catalogue", headers=u.h())).json()}
    assert cat["aws"]["status"] == "available"

    body, ext = await _connect_aws(client, u)
    integ = body["integration"]
    assert integ["status"] == "pending" and integ["provider"] == "aws"
    assert body["quick_create_url"].startswith("https://console.aws.amazon.com/cloudformation/home")
    q = parse_qs(urlparse(body["quick_create_url"]).fragment.split("?", 1)[1])
    assert q["param_TrustedPrincipalArn"] == [PRINCIPAL] and q["templateURL"][0].endswith("/aws/template.yaml")
    assert len(ext) > 20 and "sts:ExternalId" in body["template"]
    # Each connection gets its own external id.
    _, ext2 = await _connect_aws(client, u)
    assert ext2 != ext

    # Not active yet: a review cannot use it.
    bad = await client.post(f"/api/v1/integrations/{integ['id']}/verify", json={"role_arn": "nope"}, headers=u.h())
    assert bad.status_code == 422
    other = await client.post(
        f"/api/v1/integrations/{integ['id']}/verify",
        json={"role_arn": "arn:aws:iam::111111111111:role/X"},
        headers=u.h(),
    )
    assert other.status_code == 422 and other.json()["code"] == "account_mismatch"

    role_arn = _role()
    _seed_account()
    ok = await client.post(f"/api/v1/integrations/{integ['id']}/verify", json={"role_arn": role_arn}, headers=u.h())
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == "active" and ok.json()["config"]["role_arn"] == role_arn
    assert "secret" not in json.dumps(ok.json()).lower()

    r = await client.put(f"/api/v1/projects/{pid}/cloud", json={"integration_id": integ["id"]}, headers=u.h())
    assert r.status_code == 200 and r.json()["cloud"]["provider"] == "aws"
    got = (await client.get(f"/api/v1/projects/{pid}/cloud", headers=u.h())).json()
    assert got["cloud"]["integration_id"] == integ["id"]
    rv = await client.post(f"/api/v1/projects/{pid}/reviews", json={}, headers=u.h())  # cloud-only review
    assert rv.status_code == 202, rv.text
    done = await wait_review(u, rv.json()["id"])
    assert done["status"] == "completed", done
    cov = done["coverage"]["cloud"]
    assert cov["checked"] is True and cov["provider"] == "aws" and cov["account"] == ACCOUNT
    assert cov["inventory"]["ec2_instances"] == 1 and cov["inventory"]["rds_instances"] == 1
    assert done["scores"]["cloud"] is not None and done["scores"]["cost"] is not None
    assert "cloud" not in done["coverage"]["not_analysed"]
    findings = (await client.get(f"/api/v1/reviews/{rv.json()['id']}/findings", headers=u.h())).json()
    rules = {f["rule_id"] for f in findings}
    assert {
        "aws.ebs.gp2",
        "aws.ebs.unattached",
        "aws.sg.open_admin_db",
        "aws.s3.public_access_block",
        "aws.rds.public",
        "aws.rds.unencrypted",
        "aws.rds.single_az",
        "aws.iam.root_mfa",
        "aws.iam.user_no_mfa",
        "aws.ec2.old_generation",
    } <= rules
    sg = [f for f in findings if f["rule_id"] == "aws.sg.open_admin_db"]
    assert {f["severity"] for f in sg} == {"critical", "high"}  # DB port critical, SSH high
    ev = next(f for f in findings if f["rule_id"] == "aws.rds.public")["evidence"][0]
    assert ev == {
        "type": "cloud",
        "provider": "aws",
        "region": "us-east-1",
        "resource": "shop-db",
        "instance_class": "db.t3.micro",
    }
    assert {f["area"] for f in findings} >= {"cloud", "cost", "security"}


def test_scanner_old_keys_and_isolated_failures(aws_env):
    role_arn = _role()
    iam = boto3.client("iam", region_name="us-east-1")
    iam.create_user(UserName="ci")
    iam.create_access_key(UserName="ci")
    aws.KEY_MAX_AGE_DAYS, saved = -1, aws.KEY_MAX_AGE_DAYS  # every key counts as old
    try:
        findings, stats = aws.scan(role_arn, "acf-external", ["us-east-1"])
    finally:
        aws.KEY_MAX_AGE_DAYS = saved
    assert any(f.rule_id == "aws.iam.old_access_key" for f in findings)
    assert "iam" in stats["checks_ok"] and stats["account"] == ACCOUNT


def test_scanner_covers_all_enabled_regions(aws_env):
    role_arn = _role()
    boto3.client("ec2", region_name="us-east-1").run_instances(ImageId="ami-12c6146b", MinCount=1, MaxCount=1)
    euw = boto3.client("ec2", region_name="eu-west-1")
    euw.run_instances(ImageId="ami-12c6146b", MinCount=1, MaxCount=1, InstanceType="m4.large")
    boto3.client("ec2", region_name="ap-southeast-2").create_volume(AvailabilityZone="ap-southeast-2a", Size=5)
    findings, stats = aws.scan(role_arn, "acf-external", ["us-east-1"])  # configured region is only the start
    assert stats["region_discovery"] == {"source": "describe_regions"}
    assert {"us-east-1", "eu-west-1", "ap-southeast-2"} <= set(stats["regions"]) and len(stats["regions"]) > 3
    assert stats["inventory"]["ec2_instances"] == 2 and stats["inventory"]["ebs_volumes"] >= 1
    assert {f"ec2:{r}" for r in stats["regions"]} <= set(stats["checks_ok"])
    assert stats["checks_ok"].count("iam") == 1 and stats["checks_ok"].count("s3") == 1  # global services once
    regions = {e["region"] for f in findings for e in f.evidence}
    assert {"eu-west-1", "ap-southeast-2"} <= regions
    assert not stats["errors"] and stats["regions_with_errors"] == []


def test_scanner_allowlist_scans_only_configured_regions(aws_env):
    role_arn = _role()
    boto3.client("ec2", region_name="eu-west-1").run_instances(ImageId="ami-12c6146b", MinCount=1, MaxCount=1)
    boto3.client("ec2", region_name="ap-southeast-2").run_instances(ImageId="ami-12c6146b", MinCount=1, MaxCount=1)
    findings, stats = aws.scan(role_arn, "acf-external", ["eu-west-1", "us-east-1"], allowlist=True)
    assert stats["regions"] == ["eu-west-1", "us-east-1"]
    assert stats["region_mode"] == "allowlist" and stats["region_discovery"] == {"source": "allowlist"}
    assert stats["inventory"]["ec2_instances"] == 1  # ap-southeast-2 was not scanned
    assert not any(c.endswith("ap-southeast-2") for c in stats["checks_ok"])
    _, all_stats = aws.scan(role_arn, "acf-external", ["us-east-1"])
    assert all_stats["region_mode"] == "all_enabled" and len(all_stats["regions"]) > 2


async def test_legacy_aws_connection_without_region_mode_scans_all_enabled(client, make_user, aws_env, monkeypatch):
    """Connections created before region_mode existed keep scanning every enabled region (owner decision)."""
    import uuid

    from sqlalchemy import select

    from acf.api.deps import _bind
    from acf.db import sessionmaker
    from acf.domains.integrations import cloud
    from acf.domains.integrations.models import Integration

    u = await make_user("awsleg")
    await u.create_org()
    body, _ = await _connect_aws(client, u)
    iid, org = uuid.UUID(body["integration"]["id"]), uuid.UUID(u.org)
    async with sessionmaker()() as s, s.begin():
        await _bind(s, org=org, user=None, principal="system:test")
        row = (await s.execute(select(Integration).where(Integration.id == iid))).scalar_one()
        row.config = {"account_id": ACCOUNT, "role_arn": _role(), "regions": ["eu-west-1"]}  # legacy: no region_mode
        row.status = "active"
    seen: dict = {}

    def fake_scan(role_arn, external_id, regions, *, allowlist=False):
        seen.update(regions=regions, allowlist=allowlist)
        return [], {"region_mode": "allowlist" if allowlist else "all_enabled"}

    monkeypatch.setattr(aws, "scan", fake_scan)
    _, stats = await cloud.scan_for_review(get_settings(), org, iid)
    assert seen == {"regions": ["eu-west-1"], "allowlist": False} and stats["region_mode"] == "all_enabled"


async def test_aws_connect_records_region_mode(client, make_user, aws_env):
    u = await make_user("awsr")
    await u.create_org()
    body, _ = await _connect_aws(client, u)
    assert body["integration"]["config"]["region_mode"] == "all_enabled"
    r = await client.post(
        "/api/v1/integrations/aws/connect",
        json={"account_id": ACCOUNT, "regions": ["eu-west-1"]},
        headers=u.h(),
    )
    assert r.status_code == 201, r.text
    cfg = r.json()["integration"]["config"]
    assert cfg["region_mode"] == "allowlist" and cfg["regions"] == ["eu-west-1"]
    assert "region=eu-west-1" in r.json()["quick_create_url"]
    bad = await client.post(
        "/api/v1/integrations/aws/connect", json={"account_id": ACCOUNT, "regions": []}, headers=u.h()
    )
    assert bad.status_code == 422


def test_scanner_falls_back_and_records_region_failures(aws_env, monkeypatch):
    from botocore.exceptions import ClientError

    role_arn = _role()
    real_client, real_ec2 = aws._Scan.client, aws._Scan.ec2

    class Denied:
        def describe_regions(self, **_):
            raise ClientError({"Error": {"Code": "UnauthorizedOperation"}}, "DescribeRegions")

    def client(self, name, region):
        if name == "ec2" and region == "eu-central-1" and not getattr(self, "_probed", False):
            self._probed = True
            return Denied()
        return real_client(self, name, region)

    def ec2(self, region):
        if region == "eu-west-2":
            raise ClientError({"Error": {"Code": "AuthFailure"}}, "DescribeInstances")
        return real_ec2(self, region)

    monkeypatch.setattr(aws._Scan, "client", client)
    monkeypatch.setattr(aws._Scan, "ec2", ec2)
    _, stats = aws.scan(role_arn, "acf-external", ["eu-central-1", "eu-west-2"])
    assert stats["regions"] == ["eu-central-1", "eu-west-2"]
    assert stats["region_discovery"] == {
        "source": "connection",
        "reason": "DescribeRegions denied (UnauthorizedOperation)",
    }
    assert stats["errors"] == {"ec2:eu-west-2": "AuthFailure"} and stats["regions_with_errors"] == ["eu-west-2"]
    assert "ebs:eu-west-2" in stats["checks_ok"] and "ec2:eu-central-1" in stats["checks_ok"]


async def test_verify_denied_is_reported_not_faked(client, make_user, aws_env, monkeypatch):
    u = await make_user("awsd")
    await u.create_org()
    body, _ = await _connect_aws(client, u)

    def deny(role_arn, external_id):
        raise aws.AwsError("AssumeRole was denied (AccessDenied)")

    monkeypatch.setattr(aws, "verify", deny)
    r = await client.post(
        f"/api/v1/integrations/{body['integration']['id']}/verify",
        json={"role_arn": f"arn:aws:iam::{ACCOUNT}:role/AcfReadOnly"},
        headers=u.h(),
    )
    assert r.status_code == 400 and r.json()["code"] == "verification_failed"
    lst = (await client.get("/api/v1/integrations", headers=u.h())).json()
    assert lst[0]["status"] == "pending"


async def test_inactive_cloud_recorded_in_coverage(client, make_user, aws_env):
    u = await make_user("awsc")
    pid = await setup_project(u)
    body, _ = await _connect_aws(client, u)  # stays pending
    await client.put(f"/api/v1/projects/{pid}/cloud", json={"integration_id": body["integration"]["id"]}, headers=u.h())
    rv = await client.post(f"/api/v1/projects/{pid}/reviews", json={}, headers=u.h())
    done = await wait_review(u, rv.json()["id"])
    assert done["status"] == "completed"
    assert done["coverage"]["cloud"] == {"checked": False, "reason": "cloud connection is pending, not active"}
    assert done["scores"]["cloud"] is None and "cloud" in done["coverage"]["not_analysed"]


async def test_cross_tenant_and_read_only(client, make_user, aws_env):
    a, b = await make_user("awsa"), await make_user("awsb")
    await a.create_org()
    pid_b = await setup_project(b)
    body, _ = await _connect_aws(client, a)
    iid = body["integration"]["id"]
    assert (
        await client.post(f"/api/v1/integrations/{iid}/verify", json={"role_arn": "x"}, headers=b.h())
    ).status_code == 404
    assert (await client.get(f"/api/v1/integrations/{iid}/setup", headers=b.h())).status_code == 404
    r = await client.put(f"/api/v1/projects/{pid_b}/cloud", json={"integration_id": iid}, headers=b.h())
    assert r.status_code == 404
    assert all(i["id"] != iid for i in (await client.get("/api/v1/integrations", headers=b.h())).json())

    viewer = await make_user("awsv")
    await _invite(client, a, viewer, "read_only")
    r = await client.post("/api/v1/integrations/aws/connect", json={"account_id": ACCOUNT}, headers=viewer.h())
    assert r.status_code == 403
    r = await client.post(f"/api/v1/integrations/{iid}/verify", json={"role_arn": "x"}, headers=viewer.h())
    assert r.status_code == 403


# ---------------------------------------------------------------- Azure / GCP (unverified)

AZ = {
    "tenant_id": "11111111-1111-1111-1111-111111111111",
    "client_id": "22222222-2222-2222-2222-222222222222",
    "subscription_id": "33333333-3333-3333-3333-333333333333",
}
GCP = {
    "project_id": "acme-shop",
    "project_number": "123456789",
    "pool_id": "acf-pool",
    "provider_id": "acf-oidc",
    "service_account_email": "acf-reader@acme-shop.iam.gserviceaccount.com",
}


@pytest.fixture
def federation():
    s = get_settings()
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    saved = (s.cloud_oidc_issuer, s.cloud_oidc_private_key)
    s.cloud_oidc_issuer, s.cloud_oidc_private_key = "https://api.example.test/oidc/cloud", SecretStr(pem)
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        host, path = req.url.host, req.url.path
        if host == "login.microsoftonline.com":
            form = parse_qs(req.content.decode())
            claims = jwt.decode(
                form["client_assertion"][0], key.public_key(), algorithms=["RS256"], audience=federated.AZURE_AUDIENCE
            )
            assert claims["iss"] == s.cloud_oidc_issuer and claims["sub"].startswith("acf:integration:")
            return httpx.Response(200, json={"access_token": "az-token"})
        if host == "management.azure.com":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "/sub/x/sa1",
                            "name": "sa1",
                            "type": "Microsoft.Storage/storageAccounts",
                            "location": "eastus",
                            "properties": {"allowBlobPublicAccess": True, "supportsHttpsTrafficOnly": True},
                        },
                        {
                            "id": "/sub/x/d1",
                            "name": "d1",
                            "type": "Microsoft.Compute/disks",
                            "location": "eastus",
                            "properties": {"diskState": "Unattached"},
                        },
                    ]
                },
            )
        if host == "sts.googleapis.com":
            return httpx.Response(200, json={"access_token": "fed-token"})
        if host == "iamcredentials.googleapis.com":
            assert req.headers["authorization"] == "Bearer fed-token"
            return httpx.Response(200, json={"accessToken": "gcp-token"})
        if host == "cloudasset.googleapis.com" and path.endswith(":searchAllResources"):
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "name": "//compute/vm1",
                            "assetType": "compute.googleapis.com/Instance",
                            "displayName": "vm1",
                            "location": "us-central1-a",
                            "additionalAttributes": {"externalIPs": ["34.1.2.3"]},
                        }
                    ]
                },
            )
        return httpx.Response(404)

    federated.transport = httpx.MockTransport(handler)
    yield seen
    federated.transport = None
    s.cloud_oidc_issuer, s.cloud_oidc_private_key = saved


async def test_azure_and_gcp_unverified_flow(client, make_user, federation):
    u = await make_user("fed")
    pid = await setup_project(u)
    cat = {c["key"]: c for c in (await client.get("/api/v1/integrations/catalogue", headers=u.h())).json()}
    assert cat["azure"]["extra"] == {"verification": "unverified"} and cat["gcp"]["status"] == "available"
    jwks = (await client.get("/oidc/cloud/jwks.json")).json()
    assert jwks["keys"][0]["kty"] == "RSA" and "d" not in jwks["keys"][0]

    az = await client.post("/api/v1/integrations/azure/connect", json=AZ, headers=u.h())
    assert az.status_code == 201 and az.json()["unverified"] is True
    assert any("Reader" in s for s in az.json()["instructions"])
    azid = az.json()["integration"]["id"]
    v = await client.post(f"/api/v1/integrations/{azid}/verify", json={}, headers=u.h())
    assert v.status_code == 200 and v.json()["status"] == "active" and v.json()["config"]["unverified"] is True

    await client.put(f"/api/v1/projects/{pid}/cloud", json={"integration_id": azid}, headers=u.h())
    rv = await client.post(f"/api/v1/projects/{pid}/reviews", json={}, headers=u.h())
    done = await wait_review(u, rv.json()["id"])
    assert done["coverage"]["cloud"]["unverified"] is True and done["coverage"]["cloud"]["resources"] == 2
    rules = {
        f["rule_id"] for f in (await client.get(f"/api/v1/reviews/{rv.json()['id']}/findings", headers=u.h())).json()
    }
    assert {"azure.storage.public_blob", "azure.disk.unattached"} <= rules

    g = await client.post("/api/v1/integrations/gcp/connect", json=GCP, headers=u.h())
    assert g.status_code == 201
    gid = g.json()["integration"]["id"]
    assert (await client.post(f"/api/v1/integrations/{gid}/verify", json={}, headers=u.h())).status_code == 200
    sts = next(r for r in federation if r.url.host == "sts.googleapis.com")
    assert json.loads(sts.content)["audience"] == federated.gcp_audience(GCP)
    findings, stats = await federated.gcp_scan(get_settings(), GCP, gid)
    assert stats["unverified"] and findings[0].rule_id == "gcp.compute.external_ip"


async def test_federation_not_configured(client, make_user):
    u = await make_user("fedn")
    await u.create_org()
    r = await client.post("/api/v1/integrations/azure/connect", json=AZ, headers=u.h())
    assert r.status_code == 409 and r.json()["code"] == "federation_not_configured"
