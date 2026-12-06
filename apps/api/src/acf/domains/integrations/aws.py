"""AWS read-only connector: cross-account IAM role with a per-connection external id.

Flow: the customer launches a CloudFormation quick-create stack that creates a role trusting the
platform principal (``ACF_AWS_PLATFORM_PRINCIPAL_ARN``) only when the caller presents the external id
issued for this connection. The platform assumes it with its own environment credentials for each
scan; temporary credentials are used in memory and never stored. Only the role ARN and external id
(not secrets) are persisted. All calls below are read-only (Describe/List/Get).

Functions here are synchronous (boto3) and run in a worker thread.
"""

from __future__ import annotations

import re
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from acf.config import Settings
from acf.domains.review.analyzers.base import RawFinding

ACCOUNT_RE = re.compile(r"^\d{12}$")
ROLE_ARN_RE = re.compile(r"^arn:aws(?:-[a-z]+)*:iam::(\d{12}):role/[\w+=,.@/-]{1,512}$")
REGION_RE = re.compile(r"^[a-z]{2}(-[a-z]+)+-\d$")
READ_ONLY_POLICIES = (
    "arn:aws:iam::aws:policy/SecurityAudit",
    "arn:aws:iam::aws:policy/job-function/ViewOnlyAccess",
)
ADMIN_PORTS = {22: "SSH", 3389: "RDP"}
DB_PORTS = {
    3306: "MySQL",
    5432: "PostgreSQL",
    1433: "SQL Server",
    1521: "Oracle",
    27017: "MongoDB",
    6379: "Redis",
    9200: "Elasticsearch",
    5984: "CouchDB",
}
OLD_GENERATIONS = ("t1.", "t2.", "m1.", "m2.", "m3.", "m4.", "c1.", "c3.", "c4.", "r3.", "r4.", "i2.")
KEY_MAX_AGE_DAYS = 90
REGION_WORKERS = 8
_BOTO = Config(retries={"max_attempts": 3, "mode": "standard"}, connect_timeout=10, read_timeout=30)


class AwsError(Exception):
    """A user-presentable failure (never contains credentials)."""


def new_external_id() -> str:
    return "acf-" + secrets.token_urlsafe(24)


def template() -> str:
    """CloudFormation template for the read-only role. Static: no per-customer data inside."""
    policies = "\n".join(f"        - {p}" for p in READ_ONLY_POLICIES)
    return f"""AWSTemplateFormatVersion: "2010-09-09"
Description: Read-only access for Agentic Cloud Factory product reviews (no write permissions).
Parameters:
  ExternalId:
    Type: String
    MinLength: 16
    Description: Per-connection external id issued by Agentic Cloud Factory.
  TrustedPrincipalArn:
    Type: String
    Description: The Agentic Cloud Factory principal allowed to assume this role.
Resources:
  ReadOnlyRole:
    Type: AWS::IAM::Role
    Properties:
      Description: Read-only role for Agentic Cloud Factory reviews
      MaxSessionDuration: 3600
      AssumeRolePolicyDocument:
        Version: "2012-10-17"
        Statement:
          - Effect: Allow
            Principal:
              AWS: !Ref TrustedPrincipalArn
            Action: sts:AssumeRole
            Condition:
              StringEquals:
                sts:ExternalId: !Ref ExternalId
      ManagedPolicyArns:
{policies}
      Policies:
        - PolicyName: CostExplorerRead
          PolicyDocument:
            Version: "2012-10-17"
            Statement:
              - Effect: Allow
                Action:
                  - ce:GetCostAndUsage
                Resource: "*"
Outputs:
  RoleArn:
    Description: Paste this into Agentic Cloud Factory to verify the connection.
    Value: !GetAtt ReadOnlyRole.Arn
"""


def template_url(settings: Settings) -> str:
    return settings.aws_template_url or settings.public_api_url.rstrip("/") + "/api/v1/integrations/aws/template.yaml"


def quick_create_url(settings: Settings, external_id: str, region: str = "us-east-1") -> str:
    query = urlencode(
        {
            "templateURL": template_url(settings),
            "stackName": "AgenticCloudFactoryReadOnly",
            "param_ExternalId": external_id,
            "param_TrustedPrincipalArn": settings.aws_platform_principal_arn or "",
        }
    )
    return f"https://console.aws.amazon.com/cloudformation/home?region={region}#/stacks/quickcreate?{query}"


def assume(role_arn: str, external_id: str) -> dict[str, str]:
    """Assume the customer's role with the platform's own credentials. Returns temporary credentials."""
    try:
        sts = boto3.client("sts", config=_BOTO)
        r = sts.assume_role(RoleArn=role_arn, RoleSessionName="acf-review", ExternalId=external_id, DurationSeconds=900)
    except ClientError as exc:
        raise AwsError(f"AssumeRole was denied ({exc.response['Error'].get('Code', 'error')})") from exc
    except BotoCoreError as exc:
        raise AwsError(f"AssumeRole failed ({type(exc).__name__})") from exc
    c = r["Credentials"]
    return {
        "aws_access_key_id": c["AccessKeyId"],
        "aws_secret_access_key": c["SecretAccessKey"],
        "aws_session_token": c["SessionToken"],
    }


def verify(role_arn: str, external_id: str) -> str:
    """Assume the role and confirm the identity; returns the account id seen from inside the role."""
    creds = assume(role_arn, external_id)
    try:
        return str(boto3.client("sts", config=_BOTO, **creds).get_caller_identity()["Account"])
    except (ClientError, BotoCoreError) as exc:
        raise AwsError("Assumed role could not identify itself") from exc


# ---------------------------------------------------------------- scanner


def _ev(region: str, resource: str, **extra: object) -> list[dict[str, object]]:
    return [{"type": "cloud", "provider": "aws", "region": region, "resource": resource, **extra}]


class _Scan:
    def __init__(self, session: boto3.Session, account: str) -> None:
        self.s, self.account = session, account
        self.findings: list[RawFinding] = []
        self.inventory: dict[str, int] = {}
        self.errors: dict[str, str] = {}
        self.checked: list[str] = []
        self._lock = threading.Lock()  # regions are scanned concurrently

    def client(self, name: str, region: str) -> Any:
        with self._lock:  # boto3 sessions are not thread-safe when creating clients
            return self.s.client(name, region_name=region, config=_BOTO)

    def count(self, key: str, n: int) -> None:
        with self._lock:
            self.inventory[key] = self.inventory.get(key, 0) + n

    def add(
        self,
        area: str,
        severity: str,
        title: str,
        description: str,
        recommendation: str,
        rule: str,
        region: str,
        resource: str,
        effort: str = "small",
        **extra: object,
    ) -> None:
        finding = RawFinding(
            area,
            severity,
            title,
            description,
            recommendation,
            f"aws.{rule}",
            _ev(region, resource, **extra),
            effort,
        )
        with self._lock:
            self.findings.append(finding)

    def run(self, check: str, fn: Any, *args: object) -> None:
        try:
            fn(*args)
            with self._lock:
                self.checked.append(check)
        except ClientError as exc:
            with self._lock:
                self.errors[check] = exc.response["Error"].get("Code", "ClientError")
        except BotoCoreError as exc:
            with self._lock:
                self.errors[check] = type(exc).__name__

    def region(self, region: str) -> None:
        self.run(f"ec2:{region}", self.ec2, region)
        self.run(f"ebs:{region}", self.ebs, region)
        self.run(f"security_groups:{region}", self.security_groups, region)
        self.run(f"rds:{region}", self.rds, region)

    # -- EC2 / EBS / security groups
    def ec2(self, region: str) -> None:
        ec2 = self.client("ec2", region)
        n = 0
        for page in ec2.get_paginator("describe_instances").paginate():
            for res in page["Reservations"]:
                for i in res["Instances"]:
                    n += 1
                    iid, itype, state = i["InstanceId"], i.get("InstanceType", ""), i["State"]["Name"]
                    if i.get("PublicIpAddress") and state == "running":
                        self.add(
                            "security",
                            "low",
                            f"EC2 instance {iid} has a public IP address",
                            "Instances reachable from the internet widen the attack surface.",
                            "Use private subnets behind a load balancer, or SSM Session Manager for access.",
                            "ec2.public_ip",
                            region,
                            iid,
                            instance_type=itype,
                        )
                    if itype.startswith(OLD_GENERATIONS):
                        self.add(
                            "cost",
                            "low",
                            f"EC2 instance {iid} uses previous-generation type {itype}",
                            "Older instance families cost more per unit of performance.",
                            "Move to a current generation (e.g. t3/t4g, m7g/m7i) after testing.",
                            "ec2.old_generation",
                            region,
                            iid,
                            instance_type=itype,
                            state=state,
                        )
        self.count("ec2_instances", n)

    def ebs(self, region: str) -> None:
        ec2 = self.client("ec2", region)
        n = 0
        for page in ec2.get_paginator("describe_volumes").paginate():
            for v in page["Volumes"]:
                n += 1
                vid = v["VolumeId"]
                if v.get("State") == "available":
                    self.add(
                        "cost",
                        "medium",
                        f"EBS volume {vid} is not attached",
                        f"Unattached {v.get('Size')} GiB volume is billed but not used.",
                        "Snapshot it if needed, then delete the volume.",
                        "ebs.unattached",
                        region,
                        vid,
                        size_gib=v.get("Size"),
                    )
                if v.get("VolumeType") == "gp2":
                    self.add(
                        "cost",
                        "low",
                        f"EBS volume {vid} uses gp2",
                        "gp3 is about 20% cheaper per GiB and has baseline performance independent of size.",
                        "Modify the volume type to gp3 (online, no downtime).",
                        "ebs.gp2",
                        region,
                        vid,
                        size_gib=v.get("Size"),
                    )
                if not v.get("Encrypted"):
                    self.add(
                        "security",
                        "medium",
                        f"EBS volume {vid} is not encrypted",
                        "Data at rest on this volume is not encrypted.",
                        "Enable EBS encryption by default and migrate the volume via an encrypted snapshot.",
                        "ebs.unencrypted",
                        region,
                        vid,
                    )
        self.count("ebs_volumes", n)

    def security_groups(self, region: str) -> None:
        ec2 = self.client("ec2", region)
        for page in ec2.get_paginator("describe_security_groups").paginate():
            for sg in page["SecurityGroups"]:
                for perm in sg.get("IpPermissions", []):
                    open_world = any(r.get("CidrIp") == "0.0.0.0/0" for r in perm.get("IpRanges", [])) or any(
                        r.get("CidrIpv6") == "::/0" for r in perm.get("Ipv6Ranges", [])
                    )
                    if not open_world:
                        continue
                    proto = perm.get("IpProtocol")
                    if proto == "-1":
                        exposed = {**ADMIN_PORTS, **DB_PORTS}
                    elif proto in ("tcp", "6"):
                        lo, hi = perm.get("FromPort", 0), perm.get("ToPort", 65535)
                        exposed = {p: n for p, n in {**ADMIN_PORTS, **DB_PORTS}.items() if lo <= p <= hi}
                    else:
                        continue
                    if not exposed:
                        continue
                    sev = "critical" if proto == "-1" or any(p in DB_PORTS for p in exposed) else "high"
                    names = ", ".join(f"{n} ({p})" for p, n in sorted(exposed.items()))
                    self.add(
                        "security",
                        sev,
                        f"Security group {sg['GroupId']} allows {names} from the internet",
                        "Admin and database ports open to 0.0.0.0/0 are scanned and brute-forced constantly.",
                        "Restrict sources to known CIDRs or security groups; use SSM or a VPN for admin.",
                        "sg.open_admin_db",
                        region,
                        sg["GroupId"],
                        ports=sorted(exposed),
                    )

    # -- S3 (global)
    def s3(self) -> None:
        s3 = self.client("s3", "us-east-1")
        buckets = s3.list_buckets().get("Buckets", [])
        self.inventory["s3_buckets"] = len(buckets)
        for b in buckets:
            name = b["Name"]
            try:
                cfg = s3.get_public_access_block(Bucket=name)["PublicAccessBlockConfiguration"]
                blocked = all(
                    cfg.get(k)
                    for k in ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")
                )
            except ClientError as exc:
                if exc.response["Error"].get("Code") != "NoSuchPublicAccessBlockConfiguration":
                    raise
                blocked = False
            if not blocked:
                self.add(
                    "security",
                    "high",
                    f"S3 bucket {name} does not fully block public access",
                    "Without all four Block Public Access settings a policy or ACL change can expose data.",
                    "Enable all Block Public Access settings on the bucket (and at account level).",
                    "s3.public_access_block",
                    "global",
                    name,
                )
            try:
                s3.get_bucket_encryption(Bucket=name)
            except ClientError as exc:
                if exc.response["Error"].get("Code") != "ServerSideEncryptionConfigurationNotFoundError":
                    raise
                self.add(
                    "security",
                    "medium",
                    f"S3 bucket {name} has no default encryption configured",
                    "Objects may be stored without server-side encryption.",
                    "Configure default encryption (SSE-S3 or SSE-KMS).",
                    "s3.encryption",
                    "global",
                    name,
                )

    # -- RDS
    def rds(self, region: str) -> None:
        rds = self.client("rds", region)
        n = 0
        for page in rds.get_paginator("describe_db_instances").paginate():
            for db in page["DBInstances"]:
                n += 1
                dbid, cls = db["DBInstanceIdentifier"], db.get("DBInstanceClass", "")
                if db.get("PubliclyAccessible"):
                    self.add(
                        "security",
                        "critical",
                        f"RDS instance {dbid} is publicly accessible",
                        "The database endpoint resolves to a public address.",
                        "Set PubliclyAccessible=false and reach it from private subnets only.",
                        "rds.public",
                        region,
                        dbid,
                        instance_class=cls,
                    )
                if not db.get("StorageEncrypted"):
                    self.add(
                        "security",
                        "high",
                        f"RDS instance {dbid} storage is not encrypted",
                        "Data at rest, backups and snapshots are unencrypted.",
                        "Restore from an encrypted snapshot copy into an encrypted instance.",
                        "rds.unencrypted",
                        region,
                        dbid,
                        effort="medium",
                    )
                if not db.get("MultiAZ"):
                    self.add(
                        "cloud",
                        "medium",
                        f"RDS instance {dbid} is single-AZ",
                        "An availability-zone failure or maintenance causes downtime.",
                        "Enable Multi-AZ for production databases.",
                        "rds.single_az",
                        region,
                        dbid,
                        instance_class=cls,
                    )
                if cls.startswith(tuple("db." + g for g in OLD_GENERATIONS)):
                    self.add(
                        "cost",
                        "low",
                        f"RDS instance {dbid} uses previous-generation class {cls}",
                        "Older instance classes cost more per unit of performance.",
                        "Move to a current generation (e.g. db.t4g, db.m7g).",
                        "rds.old_generation",
                        region,
                        dbid,
                        instance_class=cls,
                    )
        self.count("rds_instances", n)

    # -- IAM (global)
    def iam(self) -> None:
        iam = self.client("iam", "us-east-1")
        summary = iam.get_account_summary()["SummaryMap"]
        if not summary.get("AccountMFAEnabled"):
            self.add(
                "security",
                "critical",
                "Root user has no MFA",
                "The root user can do anything in the account, including closing it.",
                "Enable MFA (hardware or passkey) on the root user and lock away its credentials.",
                "iam.root_mfa",
                "global",
                f"arn:aws:iam::{self.account}:root",
            )
        cutoff = datetime.now(UTC) - timedelta(days=KEY_MAX_AGE_DAYS)
        users = 0
        for page in iam.get_paginator("list_users").paginate():
            for u in page["Users"]:
                users += 1
                name = u["UserName"]
                try:
                    iam.get_login_profile(UserName=name)
                    console = True
                except ClientError as exc:
                    if exc.response["Error"].get("Code") != "NoSuchEntity":
                        raise
                    console = False
                if console and not iam.list_mfa_devices(UserName=name)["MFADevices"]:
                    self.add(
                        "security",
                        "high",
                        f"IAM user {name} can sign in to the console without MFA",
                        "A leaked password alone gives console access.",
                        "Require MFA for all console users, or move people to IAM Identity Center.",
                        "iam.user_no_mfa",
                        "global",
                        u["Arn"],
                    )
                for k in iam.list_access_keys(UserName=name)["AccessKeyMetadata"]:
                    if k.get("Status") == "Active" and k["CreateDate"] < cutoff:
                        age = (datetime.now(UTC) - k["CreateDate"]).days
                        self.add(
                            "security",
                            "medium",
                            f"IAM user {name} has an access key {age} days old",
                            f"Long-lived keys older than {KEY_MAX_AGE_DAYS} days increase leak impact.",
                            "Rotate the key, or replace it with roles / short-lived credentials.",
                            "iam.old_access_key",
                            "global",
                            u["Arn"],
                            key_id=k["AccessKeyId"],
                            age_days=age,
                        )
        self.inventory["iam_users"] = users

    # -- Cost Explorer (us-east-1 endpoint)
    def cost(self) -> None:
        ce = self.client("ce", "us-east-1")
        end = datetime.now(UTC).date()
        start = end - timedelta(days=30)
        r = ce.get_cost_and_usage(
            TimePeriod={"Start": start.isoformat(), "End": end.isoformat()},
            Granularity="MONTHLY",
            Metrics=["UnblendedCost"],
            GroupBy=[{"Type": "DIMENSION", "Key": "SERVICE"}],
        )
        by_service: dict[str, float] = {}
        unit = "USD"
        for period in r.get("ResultsByTime", []):
            for g in period.get("Groups", []):
                m = g["Metrics"]["UnblendedCost"]
                unit = m.get("Unit", unit)
                by_service[g["Keys"][0]] = by_service.get(g["Keys"][0], 0.0) + float(m["Amount"])
        total = round(sum(by_service.values()), 2)
        top = sorted(by_service.items(), key=lambda kv: -kv[1])[:10]
        self.cost_summary = {
            "period_start": start.isoformat(),
            "period_end": end.isoformat(),
            "unit": unit,
            "total": total,
            "top_services": [{"service": k, "amount": round(v, 2)} for k, v in top],
        }
        if top:
            lines = "; ".join(f"{k}: {v:,.2f} {unit}" for k, v in top[:5])
            self.add(
                "cost",
                "info",
                f"Last 30 days AWS spend: {total:,.2f} {unit}",
                f"Top services by cost: {lines}.",
                "Review the largest services first; check for idle resources and commitments (Savings Plans).",
                "ce.spend_by_service",
                "global",
                f"account/{self.account}",
                cost=self.cost_summary,
            )


def enabled_regions(sc: _Scan, fallback: list[str]) -> tuple[list[str], dict[str, object]]:
    """All regions enabled for the account, as seen by the assumed role; the connection's configured
    regions if the role may not call DescribeRegions."""
    home = fallback[0] if fallback else "us-east-1"
    try:
        resp = sc.client("ec2", home).describe_regions(AllRegions=False)
        found = sorted(r["RegionName"] for r in resp.get("Regions", []) if REGION_RE.match(r.get("RegionName", "")))
        if found:
            return found, {"source": "describe_regions"}
        reason = "DescribeRegions returned no regions"
    except ClientError as exc:
        reason = f"DescribeRegions denied ({exc.response['Error'].get('Code', 'error')})"
    except BotoCoreError as exc:
        reason = f"DescribeRegions failed ({type(exc).__name__})"
    return list(fallback) or ["us-east-1"], {"source": "connection", "reason": reason}


def scan(
    role_arn: str, external_id: str, regions: list[str], *, allowlist: bool = False
) -> tuple[list[RawFinding], dict[str, object]]:
    """Assume the role and collect read-only inventory and findings.

    With ``allowlist`` (the connection configured explicit regions) only ``regions`` are scanned;
    otherwise every region enabled for the account is discovered and scanned, ``regions`` being the
    fallback if discovery is denied. The mode is recorded in ``region_mode``.

    Regions are scanned concurrently (bounded pool); each check in each region fails independently
    and is recorded in ``errors``. Global services (IAM, S3 listing, Cost Explorer) run once."""
    creds = assume(role_arn, external_id)
    session = boto3.Session(**creds)
    m = ROLE_ARN_RE.match(role_arn)
    sc = _Scan(session, m.group(1) if m else "unknown")
    if allowlist and regions:
        regions, discovery = sorted(set(regions)), {"source": "allowlist"}
    else:
        regions, discovery = enabled_regions(sc, regions)
    with ThreadPoolExecutor(max_workers=min(REGION_WORKERS, len(regions)), thread_name_prefix="aws-scan") as pool:
        list(pool.map(sc.region, regions))
    sc.run("s3", sc.s3)
    sc.run("iam", sc.iam)
    sc.run("cost_explorer", sc.cost)
    stats: dict[str, object] = {
        "provider": "aws",
        "account": sc.account,
        "regions": regions,
        "region_mode": "allowlist" if discovery["source"] == "allowlist" else "all_enabled",
        "region_discovery": discovery,
        "regions_with_errors": sorted({k.split(":", 1)[1] for k in sc.errors if ":" in k}),
        "checks_ok": sorted(sc.checked),
        "errors": sc.errors,
        "inventory": sc.inventory,
        "findings": len(sc.findings),
    }
    if hasattr(sc, "cost_summary"):
        stats["cost"] = sc.cost_summary
    return sc.findings, stats
