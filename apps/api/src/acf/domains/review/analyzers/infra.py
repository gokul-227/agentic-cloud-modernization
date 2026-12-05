"""Container, IaC and runtime checks (Dockerfile, Terraform, Kubernetes, runtime end-of-life)."""

from __future__ import annotations

import posixpath
import re

from acf.domains.review.analyzers.base import RawFinding, Snapshot, line_of, snippet

# End-of-life majors as of 2026-12 (python.org devguide, nodejs.org release schedule).
EOL = {"python": (3, 9), "node": (20,)}


def _ev(path: str, text: str, idx: int) -> dict[str, object]:
    ln = line_of(text, idx)
    return {"type": "code", "path": path, "line": ln, "snippet": snippet(text, ln)}


def scan(snap: Snapshot) -> list[RawFinding]:
    out: list[RawFinding] = []
    groups: dict[str, list[dict[str, object]]] = {}

    def hit(rule: str, path: str, text: str, idx: int) -> None:
        groups.setdefault(rule, []).append(_ev(path, text, idx))

    for f in snap.text_files():
        t = f.text or ""
        base = posixpath.basename(f.path).lower()
        if base.startswith("dockerfile"):
            if not re.search(r"(?m)^\s*USER\s+(?!root\b)\S+", t):
                hit("iac.docker-root", f.path, t, 0)
            for m in re.finditer(r"(?mi)^\s*FROM\s+(\S+)", t):
                image = m.group(1)
                if ":" not in image.split("/")[-1] or image.endswith(":latest"):
                    hit("iac.docker-latest", f.path, t, m.start())
                for rt, last in EOL.items():
                    mm = re.match(rf"(?:.*/)?{rt}:(\d+)(?:\.(\d+))?", image)
                    if mm:
                        ver = tuple(int(x) for x in mm.groups() if x is not None)[: len(last)]
                        if ver <= last:
                            hit(f"iac.eol-{rt}", f.path, t, m.start())
            if re.search(r"(?mi)^\s*(ENV|ARG)\s+\w*(PASSWORD|SECRET|TOKEN|API_KEY)\w*[= ]\S+", t):
                hit(
                    "iac.docker-secret",
                    f.path,
                    t,
                    re.search(r"(?mi)^\s*(ENV|ARG)\s+\w*(PASSWORD|SECRET|TOKEN|API_KEY)", t).start(),
                )  # type: ignore[union-attr]
        elif f.path.endswith(".tf"):
            for m in re.finditer(r"cidr_blocks\s*=\s*\[\s*\"0\.0\.0\.0/0\"", t):
                block = t[max(0, m.start() - 600) : m.start()]
                if re.search(r"from_port\s*=\s*(22|3389|3306|5432|6379|27017|9200)\b|ingress", block):
                    hit("iac.tf-open-ingress", f.path, t, m.start())
            for m in re.finditer(r"acl\s*=\s*\"public-read(-write)?\"|block_public_acls\s*=\s*false", t):
                hit("iac.tf-public-bucket", f.path, t, m.start())
            for m in re.finditer(r"(storage_encrypted|encrypted)\s*=\s*false", t):
                hit("iac.tf-unencrypted", f.path, t, m.start())
            for m in re.finditer(r"publicly_accessible\s*=\s*true", t):
                hit("iac.tf-public-db", f.path, t, m.start())
            for m in re.finditer(r"(type|volume_type)\s*=\s*\"gp2\"", t):
                hit("cost.gp2", f.path, t, m.start())
            for m in re.finditer(
                r"resource\s+\"aws_(instance|db_instance|nat_gateway|eks_cluster|lb)\"\s+\"\w+\"\s*\{", t
            ):
                body = t[m.end() : m.end() + 3000].split("\nresource ")[0]
                if "tags" not in body:
                    hit("cost.untagged", f.path, t, m.start())
        elif f.path.endswith((".yml", ".yaml")) and re.search(
            r"(?m)^\s*kind:\s*(Deployment|StatefulSet|DaemonSet|Pod)\b", t
        ):
            for m in re.finditer(r"privileged:\s*true", t):
                hit("iac.k8s-privileged", f.path, t, m.start())
            if "containers:" in t and "resources:" not in t:
                hit("iac.k8s-no-limits", f.path, t, t.index("containers:"))
            if "containers:" in t and not re.search(r"(readiness|liveness)Probe", t):
                hit("iac.k8s-no-probes", f.path, t, t.index("containers:"))

    meta = {
        "iac.docker-root": (
            "security",
            "medium",
            "Container runs as root",
            "The image has no non-root USER, so a container escape or RCE runs as root.",
            "Add a dedicated user and `USER` instruction.",
            "S",
        ),
        "iac.docker-latest": (
            "architecture",
            "low",
            "Unpinned base image",
            "Base images without a fixed tag change underneath builds.",
            "Pin images to a version tag (ideally a digest).",
            "S",
        ),
        "iac.eol-python": (
            "security",
            "high",
            "End-of-life Python runtime",
            "Python 3.9 and older no longer receive security fixes.",
            "Upgrade to Python 3.13 or newer and test.",
            "M",
        ),
        "iac.eol-node": (
            "security",
            "high",
            "End-of-life Node.js runtime",
            "Node.js 20 and older are past end-of-life and no longer receive security fixes.",
            "Upgrade to the current LTS (Node.js 24) and test.",
            "M",
        ),
        "iac.docker-secret": (
            "security",
            "high",
            "Secret baked into image",
            "Secrets in ENV/ARG are stored in image layers and visible to anyone who can pull the image.",
            "Inject secrets at runtime from the platform's secret store.",
            "S",
        ),
        "iac.tf-open-ingress": (
            "security",
            "critical",
            "Network open to the internet",
            "A security group allows ingress from 0.0.0.0/0, in some cases on administrative or database ports.",
            "Restrict sources to known CIDRs or use a bastion/SSM/private endpoints.",
            "S",
        ),
        "iac.tf-public-bucket": (
            "security",
            "critical",
            "Public storage bucket",
            "Bucket ACLs or public-access settings allow public access.",
            "Enable Block Public Access and serve content through a CDN with origin access control.",
            "S",
        ),
        "iac.tf-unencrypted": (
            "security",
            "high",
            "Storage not encrypted",
            "Encryption at rest is explicitly disabled.",
            "Enable encryption (KMS-managed keys).",
            "S",
        ),
        "iac.tf-public-db": (
            "security",
            "critical",
            "Database publicly accessible",
            "A managed database is reachable from the internet.",
            "Place it in private subnets; connect via private networking.",
            "S",
        ),
        "cost.gp2": (
            "cost",
            "low",
            "gp2 volumes instead of gp3",
            "AWS gp3 volumes cost about 20% less per GB than gp2 and include baseline IOPS.",
            "Change volume type to gp3 (online migration).",
            "S",
        ),
        "cost.untagged": (
            "cost",
            "low",
            "Billable resources without tags",
            "Resources without tags cannot be attributed to a team, product or environment in cost reports.",
            "Apply default tags (provider default_tags) for owner, environment and cost-centre.",
            "S",
        ),
        "iac.k8s-privileged": (
            "security",
            "high",
            "Privileged Kubernetes container",
            "Privileged containers have full access to the node.",
            "Remove privileged mode; grant only needed capabilities.",
            "S",
        ),
        "iac.k8s-no-limits": (
            "performance",
            "medium",
            "No Kubernetes resource requests/limits",
            "Pods without requests/limits cause noisy-neighbour problems and poor bin packing (cost).",
            "Set CPU/memory requests and memory limits from observed usage.",
            "S",
        ),
        "iac.k8s-no-probes": (
            "architecture",
            "medium",
            "No health probes",
            "Without readiness/liveness probes, broken pods keep receiving traffic.",
            "Add readiness and liveness probes.",
            "S",
        ),
    }
    for rule, ev in groups.items():
        area, sev, title, desc, rec, effort = meta[rule]
        out.append(RawFinding(area, sev, title, desc, rec, rule, ev[:25], effort))
    return out
