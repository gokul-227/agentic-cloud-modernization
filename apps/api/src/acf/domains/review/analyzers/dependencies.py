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
    return group(hits, details), {
        **stats,
        "vulnerable_packages": len({(d[0], d[1]) for ds in hits.values() for d in ds}),
    }


def group(hits: dict[str, list[tuple[str, str, str, str]]], details: dict[str, dict]) -> list[RawFinding]:
    """One finding per (ecosystem, package) listing every manifest/version and advisory; severity is the
    worst advisory's. A package pinned in several manifests (monorepos, lockfile + requirements) is one issue."""
    pkgs: dict[tuple[str, str], dict[str, object]] = {}
    for vid, deps in hits.items():
        d = details.get(vid, {})
        for eco, name, ver, path in deps:
            g = pkgs.setdefault((eco, name), {"locs": {}, "vulns": {}})
            g["locs"][(path, ver)] = None  # type: ignore[index]
            g["vulns"][vid] = (_severity(d), d.get("summary") or vid)  # type: ignore[index]
    out = []
    for (eco, name), g in sorted(pkgs.items()):
        locs: list[tuple[str, str]] = list(g["locs"])  # type: ignore[call-overload]
        vulns: dict[str, tuple[str, str]] = g["vulns"]  # type: ignore[assignment]
        ordered = sorted(vulns.items(), key=lambda kv: (SEV_ORDER.index(kv[1][0]), kv[0]))
        worst = ordered[0][1][0]
        versions = sorted({v for _, v in locs})
        manifests = sorted({p for p, _ in locs})
        ids = ", ".join(v for v, _ in ordered[:10]) + (" …" if len(ordered) > 10 else "")
        n = len(ordered)
        out.append(
            RawFinding(
                "security",
                worst,
                f"Vulnerable dependency: {name} {', '.join(versions[:3])}{' …' if len(versions) > 3 else ''}",
                f"{eco} package {name} ({', '.join(versions)}) has {n} known vulnerabilit{'y' if n == 1 else 'ies'} "
                f"({ids}), pinned in {len(manifests)} manifest{'s' if len(manifests) != 1 else ''}: "
                f"{', '.join(manifests[:5])}{' …' if len(manifests) > 5 else ''}. Worst: {ordered[0][1][1]}",
                f"Upgrade {name} to a fixed version (see the advisories) in every listed manifest and re-run tests.",
                "dep.osv",
                [
                    *[{"type": "code", "path": p, "snippet": f"{name}=={v}"} for p, v in locs[:10]],
                    *[
                        {"type": "advisory", "id": v, "url": f"https://osv.dev/vulnerability/{v}"}
                        for v, _ in ordered[:10]
                    ],
                ],
                "S" if len(manifests) == 1 else "M",
            )
        )
    return out
