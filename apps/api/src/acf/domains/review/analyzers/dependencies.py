"""Known-vulnerability check of pinned dependencies against OSV.dev (free, public).

Only ecosystem, package name and version leave the platform, never source code.
"""

from __future__ import annotations

import json
import logging
import posixpath
import re

import httpx

from acf.domains.review.analyzers.base import RawFinding, Snapshot

log = logging.getLogger(__name__)
OSV = "https://api.osv.dev/v1"
SEV_ORDER = ["critical", "high", "medium", "low"]


def collect(snap: Snapshot) -> list[tuple[str, str, str, str]]:
    """(ecosystem, name, version, path) for exactly pinned dependencies."""
    deps: set[tuple[str, str, str, str]] = set()
    for f in snap.text_files():
        base = posixpath.basename(f.path)
        t = f.text or ""
        if base.startswith("requirements") and base.endswith(".txt"):
            for m in re.finditer(r"(?m)^\s*([A-Za-z0-9_.\-]+)(?:\[[^\]]*\])?\s*==\s*([0-9][^\s;#]*)", t):
                deps.add(("PyPI", m.group(1).lower(), m.group(2), f.path))
        elif base == "package-lock.json":
            try:
                data = json.loads(t)
            except ValueError:
                continue
            for key, info in (data.get("packages") or {}).items():
                if (
                    key.startswith("node_modules/")
                    and isinstance(info, dict)
                    and info.get("version")
                    and not info.get("dev")
                ):
                    deps.add(("npm", key.rsplit("node_modules/", 1)[1], str(info["version"]), f.path))
        elif base == "go.mod":
            for m in re.finditer(r"(?m)^\s*(?:require\s+)?([\w.\-]+\.[\w.\-/]+)\s+v([0-9][^\s]*)", t):
                deps.add(("Go", m.group(1), m.group(2), f.path))
    return sorted(deps)[:1000]


def _severity(vuln: dict) -> str:
    s = str((vuln.get("database_specific") or {}).get("severity", "")).lower()
    if s == "moderate":
        s = "medium"
    return s if s in SEV_ORDER else "medium"


async def scan(snap: Snapshot, client: httpx.AsyncClient | None = None) -> tuple[list[RawFinding], dict[str, object]]:
    deps = collect(snap)
    stats: dict[str, object] = {"pinned_dependencies": len(deps), "checked": False}
    if not deps:
        return [], stats
    own = client is None
    client = client or httpx.AsyncClient(timeout=20)
    try:
        hits: dict[str, list[tuple[str, str, str, str]]] = {}
        for i in range(0, len(deps), 500):
            chunk = deps[i : i + 500]
            r = await client.post(
                f"{OSV}/querybatch",
                json={"queries": [{"package": {"ecosystem": e, "name": n}, "version": v} for e, n, v, _ in chunk]},
            )
            r.raise_for_status()
            for dep, res in zip(chunk, r.json().get("results", []), strict=False):
                for v in res.get("vulns") or []:
                    hits.setdefault(v["id"], []).append(dep)
        details: dict[str, dict] = {}
        for vid in list(hits)[:60]:
            d = await client.get(f"{OSV}/vulns/{vid}")
            if d.status_code == 200:
                details[vid] = d.json()
        stats["checked"] = True
    except httpx.HTTPError as exc:
        log.warning("OSV lookup failed: %s", exc)
        stats["error"] = "Vulnerability database unreachable; dependency check incomplete"
        return [], stats
    finally:
        if own:
            await client.aclose()
    per_pkg: dict[tuple[str, str, str, str], list[tuple[str, str, str]]] = {}
    for vid, pkgs in hits.items():
        d = details.get(vid, {})
        for p in pkgs:
            per_pkg.setdefault(p, []).append((vid, _severity(d), d.get("summary") or vid))
    out = []
    for (eco, name, ver, path), vulns in per_pkg.items():
        worst = min((v[1] for v in vulns), key=SEV_ORDER.index)
        ids = ", ".join(v[0] for v in vulns[:5]) + (" …" if len(vulns) > 5 else "")
        out.append(
            RawFinding(
                "security",
                worst,
                f"Vulnerable dependency: {name} {ver}",
                f"{eco} package {name}@{ver} has {len(vulns)} known vulnerabilit{'y' if len(vulns) == 1 else 'ies'} "
                f"({ids}). {vulns[0][2]}",
                f"Upgrade {name} to a fixed version (see the advisories) and re-run tests.",
                "dep.osv",
                [
                    {"type": "code", "path": path, "snippet": f"{name}=={ver}"},
                    *[
                        {"type": "advisory", "id": v[0], "url": f"https://osv.dev/vulnerability/{v[0]}"}
                        for v in vulns[:5]
                    ],
                ],
                "S",
            )
        )
    stats["vulnerable_packages"] = len(out)
    return out, stats
