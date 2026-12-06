"""Infrastructure-as-code -> architecture components and edges.

Pure text parsing of Terraform (.tf), CloudFormation / SAM (YAML or JSON, with !Ref / !GetAtt / !Sub
tags), Azure Bicep and ARM templates, and Pulumi programs (TypeScript / Python resource constructors).
Nothing is executed: no terraform/pulumi/az binary, no network, no module resolution.

Only resource TYPES, logical NAMES and references between resources are read. Attribute values are
never copied: Terraform variables (sensitive or not), CloudFormation/ARM parameters and their
defaults, and Bicep params are not part of the output.

Each resource that maps to an architecture category becomes an ``IacResource``; ``merge`` adds them to
the architecture graph with ``provider``, ``resource_type``, ``category``, ``equivalence`` and
``iac`` fields so ``cloud_map`` can map them to the other clouds.
"""

from __future__ import annotations

import json
import posixpath
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import yaml

from acf.domains.review.analyzers.base import Snapshot

MAX_RESOURCES = 30  # the architecture graph is capped at 40 nodes; IaC must not crowd everything out

# (provider, regex over the normalised type, category, equivalence key, graph kind, display tech)
# The normalised type is lowercase alphanumerics only, so aws_lambda_function, AWS::Lambda::Function
# and aws.lambda.Function all become "awslambdafunction". First match wins.
RULES: list[tuple[str, str, str, str, str, str]] = [
    # --- AWS
    (
        "aws",
        r"^aws(serverless)?(lambda)?function$|^awslambdafunction$",
        "compute",
        "function",
        "function",
        "AWS Lambda",
    ),
    ("aws", r"^awsecs(service|taskdefinition)$", "compute", "container", "service", "Amazon ECS"),
    ("aws", r"^awsapprunnerservice$", "compute", "container", "service", "AWS App Runner"),
    ("aws", r"^awseks(cluster)?$|^awseksnodegroup$", "compute", "kubernetes", "service", "Amazon EKS"),
    ("aws", r"^aws(ec2)?instance$|^awsautoscalinggroup$", "compute", "vm", "service", "Amazon EC2"),
    ("aws", r"^awselasticbeanstalkenvironment$", "compute", "appservice", "service", "AWS Elastic Beanstalk"),
    ("aws", r"^awsrds(db)?(cluster|instance)$|^awsdbinstance$", "db", "sql", "database", "Amazon RDS"),
    ("aws", r"^aws(serverless)?(dynamodb)?(table|simpletable)$", "db", "nosql", "database", "Amazon DynamoDB"),
    (
        "aws",
        r"^awselasticache\w*(cluster|replicationgroup|serverlesscache)$",
        "cache",
        "cache",
        "cache",
        "Amazon ElastiCache",
    ),
    ("aws", r"^awssqsqueue$", "queue", "queue", "queue", "Amazon SQS"),
    ("aws", r"^awssnstopic$", "queue", "topic", "queue", "Amazon SNS"),
    ("aws", r"^awskinesis(stream)?$|^awskinesisstream$", "queue", "stream", "queue", "Amazon Kinesis"),
    ("aws", r"^awss3bucket$", "storage", "storage", "storage", "Amazon S3"),
    ("aws", r"^awscloudfront(distribution)?$", "cdn", "cdn", "cdn", "Amazon CloudFront"),
    (
        "aws",
        r"^aws(elasticloadbalancingv2)?(lb|alb|elb|loadbalancer)$",
        "lb",
        "lb",
        "ingress",
        "Elastic Load Balancing",
    ),
    (
        "aws",
        r"^aws(serverless)?(apigateway\w*)?(restapi|httpapi|api|apigatewayv2api)$",
        "lb",
        "apigw",
        "ingress",
        "Amazon API Gateway",
    ),
    ("aws", r"^awsroute53(zone|record|hostedzone|recordset)$", "dns", "dns", "dns", "Amazon Route 53"),
    ("aws", r"^awssecretsmanagersecret$", "secrets", "secrets", "secrets", "AWS Secrets Manager"),
    ("aws", r"^awsssmparameter$", "config", "config", "config", "AWS Systems Manager Parameter Store"),
    ("aws", r"^awscognito(userpool|identitypool)$", "identity", "identity", "identity", "Amazon Cognito"),
    # network: grouped into one component per kind in ``merge`` (a VPC module has dozens of resources)
    ("aws", r"^aws(ec2)?vpcendpoint\w*$", "network", "endpoints", "network", "VPC endpoints (PrivateLink)"),
    ("aws", r"^aws(ec2)?flowlog$", "network", "flowlogs", "network", "VPC Flow Logs"),
    ("aws", r"^aws(ec2)?natgateway$", "network", "nat", "network", "NAT gateway"),
    ("aws", r"^aws(ec2)?(egressonly)?internetgateway\w*$", "network", "igw", "network", "Internet gateway"),
    (
        "aws",
        r"^aws(ec2)?(vpngateway\w*|customergateway|vpnconnection\w*|transitgateway\w*)$",
        "network",
        "vpn",
        "network",
        "VPN / Transit Gateway",
    ),
    (
        "aws",
        r"^aws(ec2)?(default)?(vpc)?securitygroup\w*$",
        "network",
        "firewall",
        "network",
        "Security groups",
    ),
    (
        "aws",
        r"^aws(ec2)?(default)?(vpc|subnet\w*|routetable\w*|route|networkacl\w*|vpcipv\dcidrblockassociation"
        r"|vpcdhcpoptions\w*|vpccidrblock|eip)$",
        "network",
        "network",
        "network",
        "Amazon VPC",
    ),
    ("aws", r"^awsiamrole$", "iam", "iam", "iam", "AWS IAM role"),
    (
        "aws",
        r"^aws(scheduler|events)?(schedule|rule|cloudwatcheventrule)$",
        "compute",
        "scheduler",
        "cron",
        "Amazon EventBridge",
    ),
    # --- Azure (Terraform azurerm_*, ARM/Bicep Microsoft.*, Pulumi azure-native / azure)
    ("azure", r"functionapp|microsoftwebsitesfunctions", "compute", "function", "function", "Azure Functions"),
    (
        "azure",
        r"containerapp$|microsoftappcontainerapps$|containergroup",
        "compute",
        "container",
        "service",
        "Azure Container Apps",
    ),
    ("azure", r"kubernetescluster|managedclusters?$", "compute", "kubernetes", "service", "Azure Kubernetes Service"),
    ("azure", r"(linux|windows)?virtualmachine(scaleset)?s?$", "compute", "vm", "service", "Azure Virtual Machines"),
    (
        "azure",
        r"(linux|windows)?webapp$|appservice$|microsoftwebsites$",
        "compute",
        "appservice",
        "service",
        "Azure App Service",
    ),
    (
        "azure",
        r"postgresql\w*server|mysql\w*server|mssqlserver|mssqldatabase|microsoftsqlservers|sqldatabase|microsoftdbfor\w+servers",
        "db",
        "sql",
        "database",
        "Azure SQL / Azure Database",
    ),
    ("azure", r"cosmosdb|documentdbdatabaseaccounts", "db", "nosql", "database", "Azure Cosmos DB"),
    ("azure", r"rediscache|microsoftcacheredis|^azure\w*redis$", "cache", "cache", "cache", "Azure Cache for Redis"),
    ("azure", r"servicebusqueue|servicebusnamespacesqueues", "queue", "queue", "queue", "Azure Service Bus queue"),
    (
        "azure",
        r"servicebustopic|servicebusnamespacestopics|eventgridtopic",
        "queue",
        "topic",
        "queue",
        "Azure Service Bus topic",
    ),
    ("azure", r"servicebusnamespace$|microsoftservicebusnamespaces$", "queue", "queue", "queue", "Azure Service Bus"),
    ("azure", r"eventhub", "queue", "stream", "queue", "Azure Event Hubs"),
    (
        "azure",
        r"storageaccounts?$|storagecontainer$|blobcontainers?$",
        "storage",
        "storage",
        "storage",
        "Azure Blob Storage",
    ),
    (
        "azure",
        r"cdnprofiles?$|cdnfrontdoor\w*profile|frontdoors?$|microsoftcdnprofiles",
        "cdn",
        "cdn",
        "cdn",
        "Azure Front Door",
    ),
    (
        "azure",
        r"applicationgateways?$|^azurermlb$|loadbalancers?$",
        "lb",
        "lb",
        "ingress",
        "Azure Application Gateway / Load Balancer",
    ),
    ("azure", r"apimanagement|microsoftapimanagementservice", "lb", "apigw", "ingress", "Azure API Management"),
    ("azure", r"dnszones?$|privatednszones?$|dnsarecord", "dns", "dns", "dns", "Azure DNS"),
    ("azure", r"keyvault$|keyvaults$|microsoftkeyvaultvaults$", "secrets", "secrets", "secrets", "Azure Key Vault"),
    ("azure", r"userassignedidentit(y|ies)$", "iam", "iam", "iam", "Azure managed identity"),
    ("azure", r"natgateways?$", "network", "nat", "network", "Azure NAT Gateway"),
    ("azure", r"privateendpoints?$", "network", "endpoints", "network", "Azure Private Endpoint"),
    ("azure", r"networksecuritygroups?$", "network", "firewall", "network", "Network security groups"),
    (
        "azure",
        r"virtualnetworks?$|virtualnetworkssubnets$|^azurermsubnet$",
        "network",
        "network",
        "network",
        "Azure Virtual Network",
    ),
    # --- Google Cloud (Terraform google_*, Pulumi gcp.*)
    ("gcp", r"cloudfunctions2?function$", "compute", "function", "function", "Cloud Run functions"),
    ("gcp", r"cloudrun(v2)?service$|cloudrunv2job$", "compute", "container", "service", "Cloud Run"),
    ("gcp", r"container(cluster|nodepool)$", "compute", "kubernetes", "service", "Google Kubernetes Engine"),
    ("gcp", r"computeinstance(template|groupmanager)?$", "compute", "vm", "service", "Compute Engine"),
    ("gcp", r"appengine\w*(application|version)$", "compute", "appservice", "service", "App Engine"),
    ("gcp", r"sql(database)?instance$", "db", "sql", "database", "Cloud SQL"),
    (
        "gcp",
        r"firestore\w*database$|bigtableinstance$|spannerinstance$",
        "db",
        "nosql",
        "database",
        "Firestore / Bigtable",
    ),
    ("gcp", r"redisinstance$|memcacheinstance$", "cache", "cache", "cache", "Memorystore"),
    ("gcp", r"pubsubsubscription$", "queue", "queue", "queue", "Pub/Sub subscription"),
    ("gcp", r"pubsubtopic$", "queue", "topic", "queue", "Pub/Sub topic"),
    ("gcp", r"storagebucket$", "storage", "storage", "storage", "Cloud Storage"),
    ("gcp", r"computebackendbucket$", "cdn", "cdn", "cdn", "Cloud CDN"),
    (
        "gcp",
        r"compute(global)?forwardingrule$|computeurlmap$|computebackendservice$",
        "lb",
        "lb",
        "ingress",
        "Cloud Load Balancing",
    ),
    ("gcp", r"apigateway(api|gateway)$", "lb", "apigw", "ingress", "API Gateway"),
    ("gcp", r"dns(managedzone|recordset)$", "dns", "dns", "dns", "Cloud DNS"),
    ("gcp", r"secretmanagersecret$", "secrets", "secrets", "secrets", "Secret Manager"),
    ("gcp", r"serviceaccount$", "iam", "iam", "iam", "IAM service account"),
    ("gcp", r"cloudschedulerjob$", "compute", "scheduler", "cron", "Cloud Scheduler"),
    ("gcp", r"computerouternat$", "network", "nat", "network", "Cloud NAT"),
    ("gcp", r"computefirewall$", "network", "firewall", "network", "VPC firewall rules"),
    ("gcp", r"compute(network|subnetwork)$", "network", "network", "network", "VPC network"),
    ("gcp", r"identityplatform\w*config$", "identity", "identity", "identity", "Identity Platform"),
]
_COMPILED = [(p, re.compile(rx), c, eq, k, t) for p, rx, c, eq, k, t in RULES]


@dataclass
class IacResource:
    name: str  # logical name in the template (never an attribute value)
    rtype: str  # type as written: aws_lambda_function, AWS::S3::Bucket, Microsoft.Web/sites, aws.s3.Bucket
    provider: str  # aws | azure | gcp
    category: str  # compute, db, cache, queue, storage, cdn, lb, dns, secrets, iam
    equivalence: str  # cross-cloud key, see cloud_map.IAC_EQUIVALENTS
    kind: str  # architecture graph kind
    tech: str
    fmt: str  # terraform | cloudformation | bicep | arm | pulumi
    path: str
    line: int
    refs: list[tuple[str, str]] = field(default_factory=list)  # (target key, "uses" | "depends_on")

    @property
    def key(self) -> str:
        if self.fmt == "terraform":  # Terraform names are unique per type only (aws_vpc.this, aws_subnet.this)
            return f"terraform:{self.path}:{self.rtype}.{self.name}"
        return f"{self.fmt}:{self.path}:{self.name}"


def _norm(rtype: str) -> str:
    return re.sub(r"[^a-z0-9]", "", rtype.lower().split("@")[0])


def _provider_of(norm: str) -> str | None:
    if norm.startswith("aws"):
        return "aws"
    if norm.startswith(("azurerm", "microsoft", "azure")):
        return "azure"
    if norm.startswith(("google", "gcp")):
        return "gcp"
    return None


def classify(rtype: str) -> tuple[str, str, str, str, str] | None:
    """(provider, category, equivalence, kind, tech) for a resource type, or None if not architectural."""
    norm = _norm(rtype)
    provider = _provider_of(norm)
    if provider is None:
        return None
    for p, rx, cat, eq, kind, tech in _COMPILED:
        if p == provider and rx.search(norm):
            return p, cat, eq, kind, tech
    return None


def _line(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _block(text: str, start: int) -> str:
    """Text of a {...} block starting at text[start] == '{', skipping strings and comments."""
    depth, i, n = 0, start, len(text)
    quote: str | None = None
    while i < n:
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#" or text.startswith("//", i):
            nl = text.find("\n", i)
            i = n if nl < 0 else nl
            continue
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end < 0 else end + 2
            continue
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
        i += 1
    return text[start:]


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"(?m)(^|\s)(#|//).*$", r"\1", text)


def _make(name: str, rtype: str, fmt: str, path: str, line: int) -> IacResource | None:
    cls = classify(rtype)
    if cls is None:
        return None
    provider, cat, eq, kind, tech = cls
    return IacResource(name[:80], rtype[:120], provider, cat, eq, kind, tech, fmt, path, line)


# --- Terraform -----------------------------------------------------------------------------------

TF_RESOURCE = re.compile(r'(?m)^\s*resource\s+"([\w-]+)"\s+"([\w-]+)"\s*\{')
TF_REF = re.compile(r"\b((?:aws|azurerm|google|google-beta)_[a-z0-9_]+)\.([A-Za-z_][\w-]*)\b")


TF_LOCALS = re.compile(r"(?m)^\s*locals\s*\{")
TF_LOCAL_REF = re.compile(r"\blocal\.([A-Za-z_][\w-]*)")


def _tf_locals(text: str) -> dict[str, set[str]]:
    """local name -> resource addresses its expression references (one level; enough for ``local.vpc_id``)."""
    out: dict[str, set[str]] = {}
    for m in TF_LOCALS.finditer(text):
        body = _strip_comments(_block(text, m.end() - 1))
        current = ""
        for line in body.splitlines()[1:]:
            am = re.match(r"^\s{0,4}([A-Za-z_][\w-]*)\s*=", line)
            if am:
                current = am.group(1)
            if current:
                out.setdefault(current, set()).update(f"{a}.{b}" for a, b in TF_REF.findall(line))
    return out


def _terraform(path: str, text: str, local_refs: dict[str, set[str]] | None = None) -> list[IacResource]:
    out: list[IacResource] = []
    local_refs = local_refs or {}
    for m in TF_RESOURCE.finditer(text):
        rtype, name = m.group(1), m.group(2)
        body = _block(text, m.end() - 1)
        res = _make(name, rtype, "terraform", path, _line(text, m.start()))
        if res is None:
            # keep unclassified resources addressable so edges through them are not lost
            out.append(IacResource(name, rtype, "", "", "", "", "", "terraform", path, _line(text, m.start())))
            res = out[-1]
        else:
            out.append(res)
        clean = _strip_comments(body)
        dep = re.search(r"depends_on\s*=\s*\[([^\]]*)\]", clean)
        deps = {f"{a}.{b}" for a, b in TF_REF.findall(dep.group(1))} if dep else set()
        addrs = [f"{a}.{b}" for a, b in TF_REF.findall(clean)]
        for local in TF_LOCAL_REF.findall(clean):
            addrs += sorted(local_refs.get(local, ()))
        for addr in dict.fromkeys(addrs):
            if addr != f"{rtype}.{name}":
                res.refs.append((f"terraform:{addr}", "depends_on" if addr in deps else "uses"))
    # Terraform addresses are global across a module's files; keys use the address, not the path.
    return out


# --- CloudFormation / SAM ---------------------------------------------------------------------------


class _CfnLoader(yaml.SafeLoader):
    pass


def _cfn_tag(loader: yaml.SafeLoader, suffix: str, node: yaml.Node) -> Any:
    if isinstance(node, yaml.ScalarNode):
        value: Any = loader.construct_scalar(node)
    elif isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node, deep=True)
    else:
        value = loader.construct_mapping(node, deep=True)  # type: ignore[arg-type]
    if suffix == "Ref":
        return {"Ref": value}
    if suffix == "GetAtt" and isinstance(value, str):
        value = value.split(".", 1)
    return {f"Fn::{suffix}": value}


_CfnLoader.add_multi_constructor("!", _cfn_tag)


def _cfn_targets(value: Any, names: set[str]) -> Iterator[str]:
    if isinstance(value, dict):
        for k, v in value.items():
            if k == "Ref" and isinstance(v, str) and v in names:
                yield v
            elif k == "Fn::GetAtt":
                target = v[0] if isinstance(v, list) and v else str(v).split(".", 1)[0]
                if isinstance(target, str) and target in names:
                    yield target
            elif k == "Fn::Sub":
                tmpl = v[0] if isinstance(v, list) and v else v
                if isinstance(tmpl, str):
                    for ref in re.findall(r"\$\{([\w]+)(?:\.[\w.]+)?\}", tmpl):
                        if ref in names:
                            yield ref
                if isinstance(v, list):
                    yield from _cfn_targets(v[1:], names)
            else:
                yield from _cfn_targets(v, names)
    elif isinstance(value, list):
        for v in value:
            yield from _cfn_targets(v, names)


def _cfn_doc(text: str, path: str) -> dict[str, Any] | None:
    if "Resources" not in text or not re.search(r"AWS::|Microsoft\.", text):
        return None
    try:
        doc = json.loads(text) if path.endswith(".json") else yaml.load(text, Loader=_CfnLoader)  # noqa: S506
    except (ValueError, yaml.YAMLError):
        return None
    if not isinstance(doc, dict) or not isinstance(doc.get("Resources"), dict):
        return None
    return doc


# SAM event source type -> edge kind (the edge points from the event source to the function).
SAM_EVENT_KIND = {"api": "routes", "httpapi": "routes"}
IMPLICIT_API = {
    "api": ("ServerlessRestApi", "AWS::Serverless::Api"),
    "httpapi": ("ServerlessHttpApi", "AWS::Serverless::HttpApi"),
}


def _cloudformation(path: str, text: str, doc: dict[str, Any]) -> list[IacResource]:
    resources: dict[str, Any] = doc["Resources"]
    names = {str(k) for k in resources}
    out: list[IacResource] = []
    implicit: dict[str, IacResource] = {}
    globals_ = doc.get("Globals") if isinstance(doc.get("Globals"), dict) else {}
    global_fn_refs = sorted(set(_cfn_targets(globals_.get("Function"), names)))
    for name, body in resources.items():
        if not isinstance(body, dict) or not isinstance(body.get("Type"), str):
            continue
        m = re.search(rf"(?m)^\s*\"?{re.escape(str(name))}\"?\s*:", text)
        line = _line(text, m.start()) if m else 1
        res = _make(str(name), body["Type"], "cloudformation", path, line) or IacResource(
            str(name), body["Type"], "", "", "", "", "", "cloudformation", path, line
        )
        dep = body.get("DependsOn")
        for d in [dep] if isinstance(dep, str) else dep if isinstance(dep, list) else []:
            if str(d) in names:
                res.refs.append((f"cloudformation:{path}:{d}", "depends_on"))
        props = body.get("Properties") if isinstance(body.get("Properties"), dict) else {}
        plain = {k: v for k, v in props.items() if k != "Events"}
        for target in _cfn_targets({"p": plain, "e": body.get("Events")}, names):
            res.refs.append((f"cloudformation:{path}:{target}", "uses"))
        if body["Type"] == "AWS::Serverless::Function":
            for target in global_fn_refs:
                res.refs.append((f"cloudformation:{path}:{target}", "uses"))
        events = props.get("Events") if isinstance(props.get("Events"), dict) else {}
        for ev in events.values():
            if not isinstance(ev, dict):
                continue
            etype = str(ev.get("Type") or "").lower()
            kind = SAM_EVENT_KIND.get(etype, "triggers")
            targets = list(_cfn_targets(ev.get("Properties"), names))
            if not targets and etype in IMPLICIT_API:  # SAM creates an implicit API for the function
                api_name, api_type = IMPLICIT_API[etype]
                if api_name not in implicit:
                    api = _make(api_name, api_type, "cloudformation", path, line)
                    if api is not None:
                        implicit[api_name] = api
                        out.append(api)
                if api_name in implicit:
                    res.refs.append((implicit[api_name].key, f"rev:{kind}"))
            for target in targets:
                res.refs.append((f"cloudformation:{path}:{target}", f"rev:{kind}"))
        out.append(res)
    return out


# --- ARM / Bicep ----------------------------------------------------------------------------------


def _arm_name(raw: Any, rtype: str) -> str:
    name = str(raw or "")
    if not name or name.startswith("["):  # an expression; never evaluate it (parameters may be secret)
        name = rtype.rsplit("/", 1)[-1]
    return name.rsplit("/", 1)[-1]


def _arm(path: str, text: str, doc: dict[str, Any]) -> list[IacResource]:
    out: list[IacResource] = []
    entries: list[tuple[IacResource, list[str]]] = []

    def walk(items: Any, parent: str = "") -> None:
        for r in items if isinstance(items, list) else []:
            if not isinstance(r, dict) or not isinstance(r.get("type"), str):
                continue
            rtype = r["type"] if "/" in r["type"] or not parent else f"{parent}/{r['type']}"
            name = _arm_name(r.get("name"), rtype)
            res = _make(name, rtype, "arm", path, 1) or IacResource(name, rtype, "", "", "", "", "", "arm", path, 1)
            deps = [str(d) for d in r.get("dependsOn") or [] if isinstance(d, str)]
            entries.append((res, deps))
            walk(r.get("resources"), rtype)

    walk(doc.get("resources"))
    for res, deps in entries:
        for d in deps:
            for other, _ in entries:
                if other is res:
                    continue
                if other.rtype.lower() in d.lower() and (other.name in d or d.lower().endswith(other.rtype.lower())):
                    res.refs.append((other.key, "depends_on"))
                    break
        m = re.search(rf"\"type\"\s*:\s*\"{re.escape(res.rtype.rsplit('/', 1)[-1])}", text)
        res.line = _line(text, m.start()) if m else 1
        out.append(res)
    return out


BICEP_RESOURCE = re.compile(
    r"(?m)^\s*resource\s+(\w+)\s+'([^'@]+)(?:@[^']*)?'\s*(?:existing\s*)?=\s*(?:if\s*\([^)]*\)\s*)?\{"
)


def _bicep(path: str, text: str) -> list[IacResource]:
    out: list[IacResource] = []
    found = [(m, _block(text, m.end() - 1)) for m in BICEP_RESOURCE.finditer(text)]
    symbols = {m.group(1) for m, _ in found}
    for m, body in found:
        sym, rtype = m.group(1), m.group(2)
        res = _make(sym, rtype, "bicep", path, _line(text, m.start())) or IacResource(
            sym, rtype, "", "", "", "", "", "bicep", path, _line(text, m.start())
        )
        clean = re.sub(r"'(?:[^'\\]|\\.)*'", "''", _strip_comments(body))  # drop string literals
        dep = re.search(r"dependsOn\s*:\s*\[([^\]]*)\]", clean)
        deps = set(re.findall(r"\b(\w+)\b", dep.group(1))) if dep else set()
        for other in sorted(symbols - {sym}):
            if re.search(rf"\b{re.escape(other)}\b", clean):
                res.refs.append((f"bicep:{path}:{other}", "depends_on" if other in deps else "uses"))
        out.append(res)
    return out


# --- Pulumi ------------------------------------------------------------------------------------------

PULUMI_TS = re.compile(
    r"(?:(?:const|let|var)\s+(\w+)\s*=\s*)?new\s+(aws|awsx|azure|azure_native|azureNative|gcp)\.([\w.]+)\(\s*[\"'`]([^\"'`]+)[\"'`]"
)
PULUMI_PY = re.compile(r"(?m)^\s*(?:(\w+)\s*=\s*)?(aws|azure_native|azure|gcp)\.([\w.]+)\(\s*[\"']([^\"']+)[\"']")


def _pulumi(path: str, text: str) -> list[IacResource]:
    rx = PULUMI_PY if path.endswith(".py") else PULUMI_TS
    matches = list(rx.finditer(text))
    out: list[IacResource] = []
    var_to_key: dict[str, str] = {}
    for i, m in enumerate(matches):
        var, ns, member, logical = m.group(1), m.group(2), m.group(3), m.group(4)
        if not member.split(".")[-1][:1].isupper():  # a function call (aws.getRegion), not a resource class
            continue
        rtype = f"{ns}.{member}"
        res = _make(logical, rtype.replace("azureNative", "azure-native"), "pulumi", path, _line(text, m.start()))
        res = res or IacResource(logical, rtype, "", "", "", "", "", "pulumi", path, _line(text, m.start()))
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = _strip_comments(text[m.end() : end])
        for v, key in var_to_key.items():
            if re.search(rf"\b{re.escape(v)}\s*\.", body) or re.search(rf"dependsOn[^\n]*\b{re.escape(v)}\b", body):
                kind = "depends_on" if re.search(rf"depends_?[oO]n[^\n]*\b{re.escape(v)}\b", body) else "uses"
                res.refs.append((key, kind))
        if var:
            var_to_key[var] = res.key
        out.append(res)
    return out


# --- driver ------------------------------------------------------------------------------------------


def parse(snap: Snapshot) -> list[IacResource]:
    """All IaC resources in the snapshot (classified and unclassified), with resolved reference keys."""
    out: list[IacResource] = []
    local_refs: dict[str, dict[str, set[str]]] = {}  # module directory -> locals
    for f in snap.text_files():
        if f.path.lower().endswith(".tf") and "locals" in (f.text or ""):
            for k, v in _tf_locals(f.text or "").items():
                local_refs.setdefault(posixpath.dirname(f.path), {}).setdefault(k, set()).update(v)
    for f in snap.text_files():
        text = f.text or ""
        lower = f.path.lower()
        base = posixpath.basename(lower)
        if lower.endswith(".tf"):
            out += _terraform(f.path, text, local_refs.get(posixpath.dirname(f.path)))
        elif lower.endswith(".bicep"):
            out += _bicep(f.path, text)
        elif lower.endswith((".yaml", ".yml", ".json", ".template")) and base not in (
            "package.json",
            "package-lock.json",
            "serverless.yml",
            "serverless.yaml",
        ):
            if lower.endswith(".json") and "deploymenttemplate.json" in text.lower():
                try:
                    doc = json.loads(text)
                except ValueError:
                    continue
                if isinstance(doc, dict):
                    out += _arm(f.path, text, doc)
                continue
            doc = _cfn_doc(text, f.path)
            if doc is not None and any(
                isinstance(r, dict) and str(r.get("Type", "")).startswith(("AWS::", "Custom::"))
                for r in doc["Resources"].values()
            ):
                out += _cloudformation(f.path, text, doc)
        elif lower.endswith((".ts", ".js", ".mjs")) and "@pulumi/" in text:
            out += _pulumi(f.path, text)
        elif lower.endswith(".py") and re.search(r"(?m)^\s*import pulumi|^\s*from pulumi", text):
            out += _pulumi(f.path, text)
    by_key = {r.key: r for r in out}
    tf_addr = {f"terraform:{r.rtype}.{r.name}": r.key for r in out if r.fmt == "terraform"}
    for r in out:
        resolved: list[tuple[str, str]] = []
        for target, kind in r.refs:
            key = tf_addr.get(target, target)
            if key in by_key and key != r.key and (key, kind) not in resolved:
                resolved.append((key, kind))
        r.refs = resolved
    return out


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "node"


# Resources of these equivalences collapse into one component per (provider, equivalence): always for
# network plumbing, and from GROUP_MIN resources on for roles, parameters and secrets.
GROUP_ALWAYS = {"network", "endpoints", "flowlogs", "nat", "igw", "vpn", "firewall"}
GROUP_MANY = {"iam", "config", "secrets"}
GROUP_MIN = 3
GROUP_LABEL = {
    "network": "{tech} (subnets, routing)",
    "endpoints": "{tech}",
    "flowlogs": "{tech}",
    "nat": "{tech}s",
    "igw": "{tech}s",
    "vpn": "{tech}",
    "firewall": "{tech}",
    "iam": "{tech}s",
    "config": "{tech} parameters",
    "secrets": "{tech} secrets",
}


def _group_key(r: IacResource, counts: dict[tuple[str, str], int]) -> tuple[str, str] | None:
    key = (r.provider, r.equivalence)
    if r.equivalence in GROUP_ALWAYS or (r.equivalence in GROUP_MANY and counts.get(key, 0) >= GROUP_MIN):
        return key
    return None


def merge(g: Any, snap: Snapshot) -> None:
    """Add classified IaC resources and their references to an architecture ``_Graph``."""
    resources = parse(snap)
    by_key = {r.key: r for r in resources}
    counts: dict[tuple[str, str], int] = {}
    for r in resources:
        if r.category:
            counts[(r.provider, r.equivalence)] = counts.get((r.provider, r.equivalence), 0) + 1
    ids: dict[str, str] = {}
    groups: dict[tuple[str, str], str] = {}
    for r in resources:
        if not r.category:
            continue
        gkey = _group_key(r, counts)
        if gkey and gkey in groups:
            nid = groups[gkey]
            n = g.nodes[nid]
            n["resource_count"] = n.get("resource_count", 1) + 1
            g._ev(n, r.path)
            ids[r.key] = nid
            continue
        if len(set(ids.values())) >= MAX_RESOURCES:
            continue
        name = GROUP_LABEL.get(r.equivalence, "{tech}").format(tech=r.tech) if gkey else r.name
        if not gkey and r.fmt == "terraform" and r.name in ("this", "main", "default", "self", "example"):
            name = f"{r.rtype}.{r.name}"
        existing = g.nodes.get(_slug(name))
        if existing is not None and existing.get("iac") and existing.get("resource_type") != r.rtype and not gkey:
            name = f"{r.name} {r.category}"
        nid = g.node(
            name,
            r.kind,
            r.tech,
            r.path,
            origin=r.fmt,
            provider=r.provider,
            resource_type=r.rtype,
            category=r.category,
            equivalence=r.equivalence,
            iac=r.fmt,
            **({"grouped": True, "resource_count": 1} if gkey else {}),
        )
        if not nid:
            continue
        n = g.nodes[nid]
        for ev in n["evidence"]:
            if ev.get("path") == r.path and "line" not in ev:
                ev["line"] = r.line
                break
        ids[r.key] = nid
        if gkey:
            groups[gkey] = nid
        if r.equivalence == "identity":
            approach = f"Hosted identity provider ({r.tech})"
            a = g.auth.setdefault(approach, {"approach": approach, "evidence": []})
            if {"path": r.path} not in a["evidence"] and len(a["evidence"]) < 6:
                a["evidence"].append({"path": r.path})
    # Edges: follow references through unclassified resources (one hop) so lambda -> policy -> table
    # still links lambda to table. ``rev:<kind>`` references point from the target to the resource
    # (an event source triggering a function, an API routing to it).
    for r in resources:
        src = ids.get(r.key)
        if not src:
            if _norm(r.rtype) in ("awslambdaeventsourcemapping", "awslambdaeventsourcemappings"):
                _event_source_mapping(g, r, ids, by_key)
            continue
        for target, kind in r.refs:
            dst = ids.get(target)
            if dst and kind.startswith("rev:"):
                g.edge(dst, src, kind[4:], "declared", r.path)
                continue
            if dst:
                g.edge(src, dst, kind, "declared", r.path)
                continue
            mid = by_key.get(target)
            for t2, _k2 in mid.refs if mid is not None and not mid.category and not kind.startswith("rev:") else []:
                if ids.get(t2):
                    g.edge(src, ids[t2], "uses", "declared", r.path)


def _event_source_mapping(g: Any, r: IacResource, ids: dict[str, str], by_key: dict[str, IacResource]) -> None:
    """aws_lambda_event_source_mapping / AWS::Lambda::EventSourceMapping: queue or stream -> function."""
    targets = [t for t, _ in r.refs if t in ids]
    fns = [t for t in targets if by_key[t].equivalence == "function"]
    for fn in fns:
        for t in targets:
            if t not in fns:
                g.edge(ids[t], ids[fn], "triggers", "declared", r.path)
