"""Container, IaC and runtime checks (Dockerfile, Terraform, Kubernetes, runtime end-of-life)."""

from __future__ import annotations

import posixpath
import re

from acf.domains.review.analyzers.base import RawFinding, Snapshot, line_of, nonprod_reason, snippet

# End-of-life majors as of 2026-12 (python.org devguide, nodejs.org release schedule).
EOL = {"python": (3, 9), "node": (20,)}


def _ev(path: str, text: str, idx: int) -> dict[str, object]:
    ln = line_of(text, idx)
    return {"type": "code", "path": path, "line": ln, "snippet": snippet(text, ln)}


WORKLOAD = re.compile(r"(?m)^\s*kind:\s*(Deployment|StatefulSet|DaemonSet|Pod|Job|CronJob|ReplicaSet)\b")
# required_version / required_providers (usually in versions.tf) pin Terraform and provider versions.
TF_CONSTRAINT = re.compile(r"(?m)^\s*required_version\s*=|required_providers\s*\{[^}]*version\s*=", re.S)


def _is_kustomize(base: str, text: str) -> bool:
    """Kustomization files and Kustomize Components reference/patch workloads; they are not workloads."""
    return base in ("kustomization.yaml", "kustomization.yml") or bool(
        re.search(r"(?m)^apiVersion:\s*kustomize\.config\.k8s\.io/|^kind:\s*(Kustomization|Component)\s*$", text)
    )


def _yaml_docs(text: str) -> list[tuple[int, str]]:
    """(offset, document) for each ``---``-separated YAML document."""
    starts = [0] + [m.end() for m in re.finditer(r"(?m)^---[^\n]*(\n|$)", text)]
    ends = [m.start() for m in re.finditer(r"(?m)^---[^\n]*(\n|$)", text)] + [len(text)]
    return [(s, text[s:e]) for s, e in zip(starts, ends, strict=True)]


def _image_matches(dirname: str, images: set[str]) -> bool:
    """A Dockerfile in ``result/`` builds e.g. ``result`` or ``examplevotingapp_result``."""
    return bool(dirname) and any(
        img == dirname or dirname in re.split(r"[_.\-]", img) or img.endswith(dirname) for img in images
    )


def _k8s_runtime_users(files: list) -> tuple[set[str], int]:
    """Image names (last path segment, no tag) of Kubernetes workloads that force a non-root user
    (runAsNonRoot: true or runAsUser > 0), and the number of distinct workload images seen."""
    nonroot: set[str] = set()
    images: set[str] = set()
    for f in files:
        if not f.path.endswith((".yml", ".yaml")):
            continue
        for _, doc in _yaml_docs(f.text or ""):
            if not WORKLOAD.search(doc):
                continue
            names = {
                m.group(1).split("/")[-1].split("@")[0].split(":")[0].lower()
                for m in re.finditer(r"(?m)^\s*-?\s*image:\s*[\"']?([^\s\"']+)", doc)
            }
            images |= names
            safe = re.search(r"runAsNonRoot:\s*true", doc) or any(
                int(u) > 0 for u in re.findall(r"runAsUser:\s*(\d+)", doc)
            )
            if safe and not re.search(r"runAsUser:\s*0\b", doc):
                nonroot |= names
    return nonroot, len(images)


FROM_RE = re.compile(r"(?mi)^[ \t]*FROM\s+(?:--\S+\s+)*(\S+)(?:\s+AS\s+(\S+))?")
ARG_RE = re.compile(r"(?mi)^[ \t]*ARG\s+(\w+)(?:=(\S+))?")
USER_RE = re.compile(r"(?mi)^[ \t]*USER\s+(\S+)")


def _dockerfile_stages(text: str) -> tuple[list[tuple[int, str]], int | None]:
    """External base images as (offset, resolved image) - build-stage aliases, ``scratch`` and ARG images
    without a default are skipped, ARG defaults are substituted - and the offset of the final stage's root
    evidence (its last ``USER root`` or its FROM line), or None when the final stage runs as a non-root user."""
    args = {m.group(1): m.group(2) for m in ARG_RE.finditer(text) if m.group(2)}
    stages: dict[str, bool] = {}  # alias -> runs as non-root at the end of that stage
    froms: list[tuple[int, str]] = []
    matches = list(FROM_RE.finditer(text))
    final_root: int | None = None
    for i, m in enumerate(matches):
        image, alias = m.group(1), (m.group(2) or "").lower()
        body = text[m.end() : matches[i + 1].start() if i + 1 < len(matches) else len(text)]
        nonroot = stages.get(image.lower(), False)
        root_user_at = None
        for u in USER_RE.finditer(body):
            is_root = re.match(r"(?:root|0)(?::|$)", u.group(1)) is not None
            nonroot = not is_root
            root_user_at = m.end() + u.start() if is_root else None
        if alias:
            stages[alias] = nonroot
        final_root = None if nonroot else (root_user_at if root_user_at is not None else m.start())
        if image.lower() in stages or image.lower() == "scratch":
            continue
        resolved = re.sub(r"\$\{?(\w+)(?::-([^}]*))?\}?", lambda a: args.get(a.group(1)) or a.group(2) or "\0", image)
        if "\0" in resolved:
            continue  # ARG without a default: the actual image is chosen at build time
        froms.append((m.start(), resolved))
    return froms, (final_root if matches else None)


def scan(snap: Snapshot) -> list[RawFinding]:
    out: list[RawFinding] = []
    groups: dict[str, list[dict[str, object]]] = {}

    def hit(rule: str, path: str, text: str, idx: int) -> None:
        groups.setdefault(rule, []).append(_ev(path, text, idx))

    files = list(snap.code_files())
    nonroot_images, workloads = _k8s_runtime_users(files)
    tf_files = [f for f in files if f.path.endswith(".tf")]
    if tf_files and not any(TF_CONSTRAINT.search(f.text or "") for f in tf_files):
        first = tf_files[0]
        hit("iac.tf-no-version-constraints", first.path, first.text or "", 0)
    for f in files:
        t = f.text or ""
        if nonprod_reason(f.path, t):
            continue  # dev containers, test fixtures, Helm hooks and migrations are not production infra
        base = posixpath.basename(f.path).lower()
        if base.startswith("dockerfile"):
            froms, root_at = _dockerfile_stages(t)
            if root_at is not None:
                name = posixpath.basename(posixpath.dirname(f.path)).lower()
                mitigated = _image_matches(name, nonroot_images) or (
                    not name and workloads > 0 and len(nonroot_images) == workloads
                )
                hit("iac.docker-root-mitigated" if mitigated else "iac.docker-root", f.path, t, root_at)
            for at, image in froms:
                if ":" not in image.split("/")[-1] or image.endswith(":latest"):
                    hit("iac.docker-latest", f.path, t, at)
                for rt, last in EOL.items():
                    mm = re.match(rf"(?:.*/)?{rt}:(\d+)(?:\.(\d+))?", image)
                    if mm:
                        ver = tuple(int(x) for x in mm.groups() if x is not None)[: len(last)]
                        if ver <= last:
                            hit(f"iac.eol-{rt}", f.path, t, at)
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
        elif f.path.endswith((".yml", ".yaml")) and not _is_kustomize(base, t):
            for start, doc in _yaml_docs(t):
                if not WORKLOAD.search(doc):
                    continue
                for m in re.finditer(r"privileged:\s*true", doc):
                    hit("iac.k8s-privileged", f.path, t, start + m.start())
                if "containers:" not in doc:
                    continue
                at = start + doc.index("containers:")
                if "resources:" not in doc:
                    hit("iac.k8s-no-limits", f.path, t, at)
                run_to_completion = re.search(r"(?m)^\s*kind:\s*(Job|CronJob)\b", doc)
                if not run_to_completion and not re.search(r"(readiness|liveness|startup)Probe", doc):
                    hit("iac.k8s-no-probes", f.path, t, at)

    meta = {
        "iac.docker-root": (
            "security",
            "medium",
            "Container runs as root",
            "The image has no non-root USER, so a container escape or RCE runs as root.",
            "Add a dedicated user and `USER` instruction.",
            "S",
        ),
        "iac.docker-root-mitigated": (
            "security",
            "info",
            "Image defaults to root (non-root enforced in Kubernetes)",
            "The Dockerfile has no non-root USER, but the Kubernetes workload running this image sets "
            "runAsNonRoot/runAsUser to a non-zero user, so the container does not run as root there. Other "
            "runtimes (docker run, Compose) would still start it as root.",
            "Add a `USER` instruction so the image is non-root everywhere, not only in Kubernetes.",
            "S",
        ),
        "iac.tf-no-version-constraints": (
            "architecture",
            "low",
            "Terraform and provider versions are not constrained",
            "No required_version or required_providers version constraints were found (usually in versions.tf), "
            "so a new Terraform or provider major version can change plans unexpectedly.",
            "Add a terraform { required_version = ... required_providers { ... version = ... } } block.",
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
