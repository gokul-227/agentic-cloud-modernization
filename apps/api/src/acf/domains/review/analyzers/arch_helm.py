"""Helm chart extraction for the current-state architecture graph.

Charts are read statically: ``Chart.yaml`` (and Helm 2 ``requirements.yaml``) dependencies, ``values.yaml``
and ``templates/*.yaml``. Helm is never run and no template is executed. Go template directives are
neutralised line by line: control lines (if/else/range/with/end/define) are dropped or used to skip a
branch whose condition is a plain ``.Values.x`` lookup, ``toYaml .Values.x | nindent N`` is replaced by
the YAML of that value, simple ``.Values.x`` / chart-name expressions are substituted and anything else
becomes a fixed placeholder. The rendered text is parsed best effort with ``yaml.safe_load``.
"""

from __future__ import annotations

import posixpath
import re
from typing import Any

import yaml

from acf.domains.review.analyzers.base import RawFinding, Snapshot

MAX_CHARTS = 10
MAX_TEMPLATES = 60
MAX_TEMPLATE_BYTES = 200_000
PLACEHOLDER = "helm-value"
WORKLOAD_KINDS = ("Deployment", "StatefulSet", "DaemonSet", "CronJob", "Job")

_ACTION = re.compile(r"\{\{-?\s*(.*?)\s*-?\}\}", re.S)
_COMMENT = re.compile(r"\{\{-?\s*/\*.*?\*/\s*-?\}\}", re.S)
_CONTROL = re.compile(r"^(else if|if|else|range|with|end|define|block)\b")
_VALUES_REF = re.compile(r"^\$?\.Values((?:\.[A-Za-z_][\w-]*)+)$")
_NAME_EXPR = re.compile(r"(include|template)\s+\"[^\"]*(fullname|name)\"|\.Release\.Name|\.Chart\.Name")
_TOYAML = re.compile(r"^toYaml\s+(\$?\.Values(?:\.[A-Za-z_][\w-]*)+)\s*\|\s*n?indent\s+(\d+)$")
_DEFAULT = re.compile(
    r"^(\$?\.Values(?:\.[A-Za-z_][\w-]*)+)\s*\|\s*default\s+(\S+)$|^default\s+(\S+)\s+(\$?\.Values(?:\.[A-Za-z_][\w-]*)+)$"
)


def _load(text: str) -> Any:
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError:
        return None


def _lookup(values: dict[str, Any], path: str) -> tuple[bool, Any]:
    cur: Any = values
    for part in path.strip(".").split("."):
        if not isinstance(cur, dict) or part not in cur:
            return False, None
        cur = cur[part]
    return True, cur


def _values_path(expr: str) -> str | None:
    m = _VALUES_REF.match(expr.strip())
    return m.group(1) if m else None


def _scalar(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if v is None:
        return '""'
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, str):
        return v if re.fullmatch(r"[\w./:@-]+", v) else repr(v)
    return PLACEHOLDER


def _eval_expr(expr: str, values: dict[str, Any], chart: str) -> str:
    expr = re.sub(r"\|\s*(quote|squote|trim|lower|upper|toString|trunc\s+\d+|trimSuffix\s+\"-\")\s*", "", expr).strip()
    expr = re.sub(r"\|\s*$", "", expr).strip()
    path = _values_path(expr)
    if path:
        ok, v = _lookup(values, path)
        return _scalar(v) if ok else PLACEHOLDER
    m = _DEFAULT.match(expr)
    if m:
        p, dflt = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
        ok, v = _lookup(values, p[p.index(".Values") + 7 :])
        if ok and v not in (None, ""):
            return _scalar(v)
        return dflt.strip("\"'")
    if _NAME_EXPR.search(expr):
        return chart
    return PLACEHOLDER


def _cond(expr: str, values: dict[str, Any]) -> bool | None:
    """Truthiness of a plain ``.Values.x`` / ``not .Values.x`` condition; None when unknown."""
    neg = expr.startswith("not ")
    path = _values_path(expr[4:] if neg else expr)
    if not path:
        return None
    ok, v = _lookup(values, path)
    truth = bool(v) if ok else False
    return not truth if neg else truth


def render(text: str, values: dict[str, Any], chart: str) -> str:
    """Neutralise Go template directives without executing anything."""
    text = _COMMENT.sub("", text)
    out: list[str] = []
    # Stack of (active, kind): an inactive frame suppresses lines until its matching end/else.
    stack: list[list[Any]] = []

    def active() -> bool:
        return all(f[0] is not False for f in stack)

    for line in text.splitlines():
        stripped = line.strip()
        whole = _ACTION.fullmatch(stripped)
        if whole:
            body = whole.group(1).strip()
            ctl = _CONTROL.match(body)
            if ctl:
                word = ctl.group(1)
                if word == "if":
                    c = _cond(body[2:].strip(), values)
                    stack.append([c, "if", c is True])
                elif word in ("range", "with", "define", "block"):
                    # define bodies are helpers, never document content.
                    stack.append([False if word == "define" else None, word, False])
                elif word.startswith("else") and stack and stack[-1][1] == "if":
                    top = stack[-1]
                    if top[2]:
                        top[0] = False
                    elif word == "else if":
                        c = _cond(body[7:].strip(), values)
                        top[0] = None if top[0] is None or c is None else c
                        top[2] = c is True
                    else:
                        top[0] = None if top[0] is None else True
                elif word == "end" and stack:
                    stack.pop()
                continue
            if not active():
                continue
            m = _TOYAML.match(body)
            if m:
                ok, v = _lookup(values, m.group(1)[m.group(1).index(".Values") + 7 :])
                if ok and v not in (None, {}, []):
                    dumped = yaml.safe_dump(v, default_flow_style=False, sort_keys=False).rstrip()
                    pad = " " * int(m.group(2))
                    out.extend(pad + ln for ln in dumped.splitlines())
                continue
            continue  # other whole-line actions (include helpers, labels) are dropped
        if not active():
            continue
        if "{{" in line:
            key_toyaml = re.match(r"^(\s*[\w.-]+:\s*)\{\{-?\s*(toYaml\s+[^}]*?)\s*-?\}\}\s*$", line)
            if key_toyaml:
                m = _TOYAML.match(key_toyaml.group(2))
                if m:
                    ok, v = _lookup(values, m.group(1)[m.group(1).index(".Values") + 7 :])
                    out.append(key_toyaml.group(1).rstrip())
                    if ok and v not in (None, {}, []):
                        dumped = yaml.safe_dump(v, default_flow_style=False, sort_keys=False).rstrip()
                        pad = " " * int(m.group(2))
                        out.extend(pad + ln for ln in dumped.splitlines())
                    continue
            line = _ACTION.sub(lambda m: _eval_expr(m.group(1), values, chart), line)
        out.append(line)
    return "\n".join(out)


def _docs(text: str) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for part in re.split(r"(?m)^---\s*$", text):
        d = _load(part)
        if isinstance(d, dict) and isinstance(d.get("kind"), str):
            docs.append(d)
    return docs


def _charts(snap: Snapshot) -> list[tuple[str, dict[str, Any]]]:
    roots: list[tuple[str, dict[str, Any]]] = []
    for f in snap.by_name("Chart.yaml"):
        root = posixpath.dirname(f.path)
        if re.search(r"(^|/)charts/", root):  # vendored subcharts are described by their parent's dependencies
            continue
        meta = _load(f.text or "")
        if isinstance(meta, dict) and meta.get("name"):
            roots.append((root, meta))
    return sorted(roots, key=lambda r: r[0])[:MAX_CHARTS]


def _join(root: str, name: str) -> str:
    return f"{root}/{name}" if root else name


def _probes(containers: list[dict[str, Any]]) -> bool:
    return any(c.get("readinessProbe") or c.get("livenessProbe") for c in containers)


def _limits(containers: list[dict[str, Any]]) -> bool:
    return bool(containers) and all(
        isinstance(c.get("resources"), dict) and c["resources"].get("limits") for c in containers
    )


def extract_into(
    g: Any,
    snap: Snapshot,
    env_refs: list[tuple[str, str, str]],
    env_vals: list[tuple[str, str, str, str]] | None = None,
) -> bool:
    """Add Helm chart components to the architecture graph ``g`` (architecture._Graph). Literal env values
    are appended to ``env_vals`` only to resolve service-to-service references; they are never stored."""
    from acf.domains.review.analyzers.architecture import _classify_image, _env_pairs, _ports, _slug

    found = False
    for root, meta in _charts(snap):
        found = True
        chart = str(meta["name"])
        chart_path = _join(root, "Chart.yaml")
        values = _load(snap.get(_join(root, "values.yaml")) or snap.get(_join(root, "values.yml")) or "")
        values = values if isinstance(values, dict) else {}
        deps = meta.get("dependencies") if isinstance(meta.get("dependencies"), list) else []
        req = _load(snap.get(_join(root, "requirements.yaml")) or "")
        if isinstance(req, dict) and isinstance(req.get("dependencies"), list):
            deps = deps + req["dependencies"]

        apps: list[str] = []
        services: dict[str, list[int]] = {}
        ingresses: list[tuple[str, list[str]]] = []
        has_pdb = has_hpa = False
        prefix = _join(root, "templates/")
        templates = sorted(
            f
            for f in snap.files
            if f.startswith(prefix) and f.endswith((".yaml", ".yml")) and "/" not in f[len(prefix) :]
        )[:MAX_TEMPLATES]
        for path in templates:
            text = snap.get(path)
            if not text or len(text) > MAX_TEMPLATE_BYTES:
                continue
            for doc in _docs(render(text, values, chart)):
                kind = doc["kind"]
                md = doc.get("metadata") if isinstance(doc.get("metadata"), dict) else {}
                name = str(md.get("name") or chart)
                if name == PLACEHOLDER:
                    name = chart
                spec = doc.get("spec") if isinstance(doc.get("spec"), dict) else {}
                if kind == "PodDisruptionBudget":
                    has_pdb = True
                elif kind == "HorizontalPodAutoscaler":
                    has_hpa = True
                elif kind == "Service":
                    services[_slug(name)] = _ports(spec.get("ports"))
                elif kind == "Ingress":
                    ingresses.append((path, re.findall(r"'name':\s*'([^']+)'", str(spec.get("rules") or ""))))
                elif kind in WORKLOAD_KINDS:
                    pod = spec
                    if kind == "CronJob":
                        jt = spec.get("jobTemplate") if isinstance(spec.get("jobTemplate"), dict) else {}
                        pod = jt.get("spec") if isinstance(jt.get("spec"), dict) else {}
                    tpl = pod.get("template") if isinstance(pod.get("template"), dict) else {}
                    pspec = tpl.get("spec") if isinstance(tpl.get("spec"), dict) else {}
                    containers = [c for c in pspec.get("containers") or [] if isinstance(c, dict)]
                    image = str(containers[0].get("image") or "") if containers else ""
                    if PLACEHOLDER in image:
                        image = ""
                    cls = _classify_image(image) if image else None
                    if cls:
                        nkind, tech = cls
                    elif kind in ("CronJob", "Job"):
                        nkind, tech = "cron", image or "Container image"
                    else:
                        nkind = "worker" if re.search(r"worker|consumer", name) else "service"
                        tech = image or "Container image"
                    replicas = spec.get("replicas")
                    if not isinstance(replicas, int):
                        ok, rc = _lookup(values, "replicaCount")
                        replicas = rc if ok and isinstance(rc, int) else 1
                    nid = g.node(
                        name,
                        nkind,
                        tech,
                        path,
                        origin="helm",
                        root=root or ".",
                        helm_chart=chart,
                        workload_kind=kind,
                        replicas=replicas if kind in ("Deployment", "StatefulSet") else None,
                        healthcheck=_probes(containers),
                        resource_limits=_limits(containers),
                    )
                    if not nid:
                        continue
                    n = g.nodes[nid]
                    if image and not cls and n.get("image") is None:
                        n["image"] = image[:120]
                    if n.get("origin") != "helm":
                        continue  # already described by a plain manifest; keep that description
                    if kind == "CronJob":
                        g.jobs.append(
                            {
                                "name": name,
                                "kind": "Kubernetes CronJob (Helm)",
                                "schedule": str(spec.get("schedule") or ""),
                                "evidence": [{"path": path}],
                            }
                        )
                    for c in containers:
                        n["ports"] = sorted({*n["ports"], *_ports(c.get("ports"))})
                        for env, val in _env_pairs(c.get("env")):
                            env_refs.append((nid, env, path))
                            if val and PLACEHOLDER not in val and env_vals is not None:
                                env_vals.append((nid, env, val, path))
                    if n["kind"] in ("service", "frontend", "worker") and (
                        kind == "StatefulSet" or "persistentVolumeClaim" in str(pspec.get("volumes") or "")
                    ):
                        n["stateful"] = True
                    if n["kind"] in ("service", "frontend", "worker", "cron"):
                        apps.append(nid)

        if not apps and isinstance(values.get("image"), dict) and values["image"].get("repository"):
            image = str(values["image"]["repository"])
            cls = _classify_image(image)
            nid = g.node(
                chart,
                cls[0] if cls else "service",
                cls[1] if cls else image,
                _join(root, "values.yaml"),
                origin="helm",
                root=root or ".",
                helm_chart=chart,
                replicas=values.get("replicaCount") if isinstance(values.get("replicaCount"), int) else 1,
            )
            if nid and not cls:
                apps.append(nid)

        autoscaling = values.get("autoscaling") if isinstance(values.get("autoscaling"), dict) else {}
        for nid in apps:
            n = g.nodes[nid]
            n["pdb"] = has_pdb
            if has_hpa or autoscaling.get("enabled") is True:
                n["autoscaled"] = True
            for port in services.get(nid, []):
                if port not in n["ports"]:
                    n["ports"] = sorted([*n["ports"], port])[:8]

        for dep in deps:
            if not isinstance(dep, dict) or not dep.get("name"):
                continue
            cond = str(dep.get("condition") or "").split(",")[0].strip()
            if cond:
                ok, v = _lookup(values, cond)
                if ok and v is False:
                    continue
            cls = _classify_image(str(dep["name"]))
            if not cls or cls[0] == "ingress":
                continue
            display = str(dep.get("alias") or dep["name"])
            nid = g.node(display, cls[0], cls[1], chart_path, origin="helm", helm_chart=chart, helm_dependency=True)
            for app in apps:
                g.edge(app, nid, "uses", "declared", chart_path)

        for path, backends in ingresses:
            ing = g.node("Ingress", "ingress", "Kubernetes Ingress", path, origin="helm")
            for b in backends or ([chart] if apps else []):
                target = _slug(b if b != PLACEHOLDER else chart)
                if target in g.nodes:
                    g.edge(ing, target, "routes", "declared", path)
    return found


# --- gaps -----------------------------------------------------------------------------------


def _infra_flags(text: str) -> set[str]:
    """Mirror infra.py's text rules so the same template is not reported twice."""
    out: set[str] = set()
    if re.search(r"(?m)^\s*kind:\s*(Deployment|StatefulSet|DaemonSet|Pod)\b", text) and "containers:" in text:
        if "resources:" not in text:
            out.add("limits")
        if not re.search(r"(readiness|liveness)Probe", text):
            out.add("probes")
    return out


def _ev(nodes: list[dict[str, Any]]) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    for n in nodes:
        for e in n.get("evidence") or []:
            item = {"type": "code", "path": e["path"]}
            if item not in out:
                out.append(item)
    return out[:10]


def gaps(graph: dict[str, Any], snap: Snapshot, existing: list[RawFinding]) -> list[RawFinding]:
    nodes = [
        n
        for n in graph.get("nodes") or []
        if n.get("origin") == "helm" and n["kind"] in ("service", "frontend", "worker")
    ]
    if not nodes:
        return []
    flagged = {str(e.get("path")) for f in existing if f.rule_id == "arch.spof-replicas" for e in f.evidence}

    def infra(n: dict[str, Any], flag: str) -> bool:
        return any(flag in _infra_flags(snap.get(e["path"]) or "") for e in n.get("evidence") or [])

    def names(ns: list[dict[str, Any]]) -> str:
        return ", ".join(n["name"] for n in ns[:6])

    out: list[RawFinding] = []
    single = [
        n
        for n in nodes
        if (n.get("replicas") or 1) < 2
        and not n.get("autoscaled")
        and not any(e["path"] in flagged for e in n.get("evidence") or [])
    ]
    if single:
        out.append(
            RawFinding(
                "architecture",
                "high" if len(single) == len(nodes) else "medium",
                "Helm chart runs a single replica",
                f"{len(single)} Helm workload(s) default to one replica (replicaCount 1) without autoscaling "
                f"({names(single)}). A node drain, crash or rollout takes them offline.",
                "Set replicaCount to at least 2 (or enable autoscaling) and spread pods across zones.",
                "arch.helm-single-replica",
                _ev(single),
                "S",
            )
        )
    no_probes = [n for n in nodes if n.get("healthcheck") is False and not infra(n, "probes")]
    if no_probes:
        out.append(
            RawFinding(
                "architecture",
                "medium",
                "No health probes in Helm workloads",
                f"The rendered chart templates define no readiness or liveness probe for: {names(no_probes)}. "
                "Broken pods keep receiving traffic and hung processes are not restarted.",
                "Add readinessProbe and livenessProbe to the templates (configurable through values.yaml).",
                "arch.helm-no-probes",
                _ev(no_probes),
                "S",
            )
        )
    no_limits = [n for n in nodes if n.get("resource_limits") is False and not infra(n, "limits")]
    if no_limits:
        out.append(
            RawFinding(
                "performance",
                "medium",
                "No resource limits in Helm values",
                f"values.yaml leaves resources empty (or without limits) for: {names(no_limits)}. "
                "Pods without requests and limits cause noisy-neighbour problems and poor bin packing.",
                "Set CPU/memory requests and memory limits in values.yaml from observed usage.",
                "arch.helm-no-limits",
                _ev(no_limits),
                "S",
            )
        )
    no_pdb = [n for n in nodes if n.get("pdb") is False]
    if no_pdb:
        out.append(
            RawFinding(
                "architecture",
                "low",
                "No PodDisruptionBudget in Helm chart",
                f"The chart has no PodDisruptionBudget for: {names(no_pdb)}. Node drains and cluster upgrades "
                "can evict every pod at once.",
                "Add a PodDisruptionBudget template (minAvailable 1 or maxUnavailable 1) alongside multiple replicas.",
                "arch.helm-no-pdb",
                _ev(no_pdb),
                "S",
            )
        )
    return out
