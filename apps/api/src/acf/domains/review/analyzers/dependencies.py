"""Known-vulnerability check of pinned dependencies against OSV.dev (free, public).

Covers PyPI (==-pinned requirements, poetry.lock, uv.lock, pdm.lock, Pipfile.lock), npm (package-lock.json,
exact versions in an unlocked package.json), Maven (explicit / property-resolved pom.xml and build.gradle
versions, gradle lockfiles), RubyGems (Gemfile.lock), NuGet (packages.lock.json, literal or centrally managed
PackageReference versions, packages.config), Go (go.mod, go.sum), Packagist (composer.lock) and crates.io
(Cargo.lock). Manifests whose versions cannot be resolved without a build are listed in the coverage as not
analysed, with the reason.

Only ecosystem, package name and version leave the platform, never source code.
"""

from __future__ import annotations

import json
import logging
import posixpath
import re
import tomllib
from dataclasses import dataclass
from typing import Any

import httpx

from acf.domains.review.analyzers.base import RawFinding, Snapshot

log = logging.getLogger(__name__)
OSV = "https://api.osv.dev/v1"
SEV_ORDER = ["critical", "high", "medium", "low"]
MAX_QUERIES = 3000
LOCK_FILE = re.compile(
    r"(\.lock|lock\.json|shrinkwrap\.json|\.lockfile|go\.(mod|sum)|gems\.locked|packages\.config)$", re.I
)
BATCH = 500
# Ecosystem names as OSV.dev expects them.
PYPI, NPM, MAVEN, NUGET, GO = "PyPI", "npm", "Maven", "NuGet", "Go"
GEMS, PACKAGIST, CRATES = "RubyGems", "Packagist", "crates.io"


@dataclass(frozen=True)
class Declared:
    """One dependency declaration. ``version`` is the exact version when ``exact``; otherwise the version a
    range names (``~> 8.1.2`` -> ``8.1.2``) or ``""``."""

    eco: str
    name: str
    version: str
    path: str
    exact: bool


_VERSION = re.compile(r"\d+(?:\.\d+)*(?:[-+][0-9A-Za-z][0-9A-Za-z.+-]*)?")


def spec_version(spec: str | None) -> str:
    """The version a requirement spec names (``^15.1.0``, ``~> 8.1``, ``>=6.0,<6.1``, ``[1.2,2.0)``), or ``""``
    when it only bounds from above or is unresolved (``${x}``, ``*``, ``latest``)."""
    s = str(spec or "").strip().strip("\"'")
    if not s or "$" in s or s.startswith("<"):
        return ""
    m = _VERSION.search(s)
    return m.group(0).rstrip(".,") if m else ""


def _exact(spec: str) -> bool:
    return re.fullmatch(r"v?\d+(\.\d+)+([-.+][0-9A-Za-z.+-]+)?", spec.strip()) is not None


def _pin(spec: str) -> str | None:
    m = re.fullmatch(r"==\s*([0-9][^\s,;*]*)", spec.strip())
    return m.group(1) if m else None


def _toml(text: str) -> dict[str, Any]:
    try:
        return tomllib.loads(text)
    except (tomllib.TOMLDecodeError, ValueError):
        return {}


def _json(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return None


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def is_requirements(path: str) -> bool:
    """requirements*.txt / .in anywhere, and *.txt / *.in inside a requirements/ directory."""
    base = posixpath.basename(path).lower()
    parent = posixpath.basename(posixpath.dirname(path)).lower()
    return bool(re.fullmatch(r"requirements[\w.-]*\.(txt|in)", base)) or (
        parent in ("requirements", "reqs") and base.endswith((".txt", ".in"))
    )


# --- parsers ---------------------------------------------------------------------------------------


def _pep508(specs: list[Any], path: str) -> list[Declared]:
    out = []
    for raw in specs:
        line = str(raw).split(" #", 1)[0].strip()
        if not line or line.startswith(("#", "-", "[")) or "://" in line:
            continue
        m = re.match(r"([A-Za-z0-9_.\-]+)(?:\[[^\]]*\])?\s*\(?([^;)]*)", line)
        if m:
            spec = m.group(2).strip()
            pin = _pin(spec)
            out.append(Declared(PYPI, m.group(1).lower(), pin or spec_version(spec), path, pin is not None))
    return out


def _pyproject(text: str, path: str) -> list[Declared]:
    doc = _toml(text)
    project = _dict(doc.get("project"))
    specs = list(project.get("dependencies") or [])
    for extra in _dict(project.get("optional-dependencies")).values():
        specs += list(extra or [])
    for grp in _dict(doc.get("dependency-groups")).values():
        specs += [x for x in grp or [] if isinstance(x, str)]
    out = _pep508(specs, path)
    poetry = _dict(_dict(doc.get("tool")).get("poetry"))
    tables = [poetry.get("dependencies"), poetry.get("dev-dependencies")]
    tables += [_dict(g).get("dependencies") for g in _dict(poetry.get("group")).values()]
    for table in tables:
        for name, spec in _dict(table).items():
            if name.lower() == "python":
                continue
            v = str(spec.get("version", "")) if isinstance(spec, dict) else str(spec)
            out.append(Declared(PYPI, name.lower(), spec_version(v), path, _exact(v.lstrip("="))))
    return out


def _pipfile(text: str, path: str) -> list[Declared]:
    doc = _toml(text)
    out = []
    for key in ("packages", "dev-packages"):
        for name, spec in _dict(doc.get(key)).items():
            v = str(spec.get("version", "")) if isinstance(spec, dict) else str(spec)
            pin = _pin(v)
            out.append(Declared(PYPI, name.lower(), pin or spec_version(v), path, pin is not None))
    return out


def _toml_lock(text: str, path: str, eco: str) -> list[Declared]:
    """poetry.lock, uv.lock, pdm.lock, Cargo.lock: ``[[package]]`` tables with name and version. The project
    itself (uv editable / virtual source, Cargo workspace members) is skipped."""
    out = []
    for pkg in _toml(text).get("package") or []:
        if not isinstance(pkg, dict) or not pkg.get("name") or not pkg.get("version"):
            continue
        src = pkg.get("source")
        if isinstance(src, dict) and ("editable" in src or "virtual" in src):
            continue
        if eco == CRATES and not (isinstance(src, str) and src.startswith("registry+")):
            continue
        out.append(Declared(eco, str(pkg["name"]).lower(), str(pkg["version"]), path, True))
    return out


def _pipfile_lock(text: str, path: str) -> list[Declared]:
    doc = _dict(_json(text))
    out = []
    for key in ("default", "develop"):
        for name, info in _dict(doc.get(key)).items():
            v = str(_dict(info).get("version") or "")
            if v.startswith("=="):
                out.append(Declared(PYPI, name.lower(), v[2:], path, True))
    return out


def _package_json(text: str, path: str, locked: bool) -> list[Declared]:
    doc = _dict(_json(text))
    out = []
    for key in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
        for name, spec in _dict(doc.get(key)).items():
            spec = str(spec)
            out.append(Declared(NPM, str(name), spec_version(spec), path, not locked and _exact(spec)))
    return out


def _package_lock(text: str, path: str) -> list[Declared]:
    data = _dict(_json(text))
    out = []
    for key, info in _dict(data.get("packages")).items():
        if key.startswith("node_modules/") and isinstance(info, dict) and info.get("version") and not info.get("dev"):
            out.append(Declared(NPM, key.rsplit("node_modules/", 1)[1], str(info["version"]), path, True))
    if not data.get("packages"):  # lockfileVersion 1
        for name, info in _dict(data.get("dependencies")).items():
            if isinstance(info, dict) and info.get("version") and not info.get("dev"):
                out.append(Declared(NPM, str(name), str(info["version"]), path, True))
    return out


def _xml_props(text: str) -> dict[str, str]:
    props: dict[str, str] = {}
    for block in re.findall(r"<(?:properties|PropertyGroup)\b[^>]*>(.*?)</(?:properties|PropertyGroup)>", text, re.S):
        for k, v in re.findall(r"<([\w.-]+)>\s*([^<\s][^<]*?)\s*</\1>", block):
            props.setdefault(k, v)
    return props


def _resolve(value: str, props: dict[str, str]) -> str:
    """Substitute ``${prop}`` (Maven) / ``$(Prop)`` (MSBuild) / ``$prop`` (Gradle) references."""
    for _ in range(3):
        value = re.sub(r"\$[({]([\w.-]+)[)}]|\$(\w+)", lambda m: props.get(m.group(1) or m.group(2), m.group(0)), value)
    return value


def _versioned(eco: str, name: str, v: str, path: str, exact_ok: bool = True) -> Declared:
    resolved = "$" not in v and "[" not in v and "(" not in v
    exact = bool(v) and resolved and exact_ok and _exact(v.split("-", 1)[0])
    return Declared(eco, name, v if resolved else "", path, exact)


def _pom(text: str, path: str) -> list[Declared]:
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    props = _xml_props(text)
    out = []
    for tag in ("parent", "dependency", "plugin"):
        for block in re.findall(rf"<{tag}>(.*?)</{tag}>", text, re.S):
            gid = re.search(r"<groupId>\s*([^<\s]+)", block)
            aid = re.search(r"<artifactId>\s*([^<\s]+)", block)
            ver = re.search(r"<version>\s*([^<\s]+)", block)
            if aid:
                name = f"{gid.group(1) if gid else 'org.apache.maven.plugins'}:{aid.group(1)}"
                out.append(_versioned(MAVEN, name, _resolve(ver.group(1), props) if ver else "", path, tag != "plugin"))
    return out


GRADLE_CONF = (
    r"implementation|api|compileOnly|runtimeOnly|testImplementation|testRuntimeOnly|compile|annotationProcessor"
    r"|developmentOnly|kapt|ksp"
)


def _gradle(text: str, path: str) -> list[Declared]:
    props = dict(re.findall(r"""(?m)^\s*(?:ext\.|val\s+|def\s+)?(\w+)\s*=\s*["']([^"'$]+)["']""", text))
    out = []
    for m in re.finditer(rf"""(?m)^\s*(?:{GRADLE_CONF})\s*\(?\s*["']([\w.-]+):([\w.-]+)(?::([^"'@]+))?["']""", text):
        out.append(_versioned(MAVEN, f"{m.group(1)}:{m.group(2)}", _resolve(m.group(3) or "", props), path))
    for m in re.finditer(r"""id\s*\(?\s*["']([\w.-]+)["']\s*\)?\s*version\s*\(?\s*["']([^"']+)["']""", text):
        out.append(Declared(MAVEN, m.group(1), m.group(2), path, False))  # a Gradle plugin, not a library
    return out


def _gradle_lock(text: str, path: str) -> list[Declared]:
    return [
        Declared(MAVEN, f"{m.group(1)}:{m.group(2)}", m.group(3), path, True)
        for m in re.finditer(r"(?m)^([\w.-]+):([\w.-]+):([^=\s]+)=", text)
    ]


def _gemfile(text: str, path: str) -> list[Declared]:
    out = []
    for m in re.finditer(r"""(?m)^\s*gem\s+["']([\w.-]+)["']\s*(?:,\s*["']([^"']+)["'])?""", text):
        spec = m.group(2) or ""
        out.append(Declared(GEMS, m.group(1), spec_version(spec), path, _exact(spec.lstrip("= "))))
    return out


def _gemfile_lock(text: str, path: str) -> list[Declared]:
    out = []
    for section in re.findall(r"(?ms)^GEM\n.*?^  specs:\n(.*?)(?=^\S|\Z)", text):
        for m in re.finditer(r"(?m)^    ([\w.-]+) \(([^)\s]+)\)", section):
            ver = re.sub(r"-(x86|x64|arm|aarch|universal|java|mingw|mswin|darwin|linux)[\w-]*$", "", m.group(2))
            out.append(Declared(GEMS, m.group(1), ver, path, True))
    return out


def _nuget_central(snap: Snapshot) -> dict[str, dict[str, str]]:
    """Central package management: directory of a Directory.Packages.props -> {package: version}."""
    out: dict[str, dict[str, str]] = {}
    for f in snap.by_name("Directory.Packages.props"):
        text = f.text or ""
        props = _xml_props(text)
        out[posixpath.dirname(f.path)] = {
            m.group(1).lower(): _resolve(m.group(2), props)
            for m in re.finditer(r"""<PackageVersion\s+Include=["']([\w.-]+)["']\s+Version=["']([^"']+)["']""", text)
        }
    return out


def _central_for(central: dict[str, dict[str, str]], path: str) -> dict[str, str]:
    d = posixpath.dirname(path)
    while True:
        if d in central:
            return central[d]
        if not d:
            return {}
        d = posixpath.dirname(d)


def _csproj(text: str, path: str, central: dict[str, dict[str, str]]) -> list[Declared]:
    props = _xml_props(text)
    cpm = _central_for(central, path)
    out = []
    sdk = re.search(r"""<Project\s+Sdk=["']([\w.]+)["']""", text)
    if sdk:
        tfm = re.search(r"<TargetFrameworks?>\s*net(\d+\.\d+)", text)
        out.append(Declared(NUGET, f"sdk:{sdk.group(1).lower()}", tfm.group(1) if tfm else "", path, False))
    for m in re.finditer(r"""<FrameworkReference\s+Include=["']([\w.-]+)["']""", text):
        out.append(Declared(NUGET, m.group(1).lower(), "", path, False))
    for m in re.finditer(r"""<PackageReference\s+([^>]*?)(?:/>|>(.*?)</PackageReference>)""", text, re.S):
        attrs, body = m.group(1), m.group(2) or ""
        inc = re.search(r"""(?:Include|Update)=["']([\w.-]+)["']""", attrs)
        if not inc:
            continue
        ver = re.search(r"""\bVersion=["']([^"']+)["']""", attrs) or re.search(r"<Version>\s*([^<\s]+)", body)
        v = _resolve(ver.group(1), props) if ver else cpm.get(inc.group(1).lower(), "")
        out.append(_versioned(NUGET, inc.group(1).lower(), v, path))
    return out


def _packages_lock(text: str, path: str) -> list[Declared]:
    out = []
    for deps in _dict(_dict(_json(text)).get("dependencies")).values():
        for name, info in _dict(deps).items():
            if isinstance(info, dict) and info.get("resolved") and info.get("type") != "Project":
                out.append(Declared(NUGET, name.lower(), str(info["resolved"]), path, True))
    return out


def _packages_config(text: str, path: str) -> list[Declared]:
    return [
        Declared(NUGET, m.group(1).lower(), m.group(2), path, True)
        for m in re.finditer(r"""<package\s+id=["']([\w.-]+)["']\s+version=["']([^"']+)["']""", text)
    ]


def _go_mod(text: str, path: str) -> list[Declared]:
    return [
        Declared(GO, m.group(1), m.group(2), path, True)
        for m in re.finditer(r"(?m)^\s*(?:require\s+)?([\w.\-]+\.[\w.\-/]+)\s+v([0-9][^\s]*)", text)
    ]


def _go_sum(text: str, path: str) -> list[Declared]:
    latest: dict[str, str] = {}
    for m in re.finditer(r"(?m)^([\w.\-]+\.[\w.\-/]+)\s+v([0-9][^\s/]*)\s+h1:", text):
        latest[m.group(1)] = m.group(2)  # go.sum lists versions in ascending order
    return [Declared(GO, n, v, path, True) for n, v in latest.items()]


def _composer(text: str, path: str) -> list[Declared]:
    doc = _dict(_json(text))
    out = []
    for key in ("require", "require-dev"):
        for name, spec in _dict(doc.get(key)).items():
            if "/" in name:
                out.append(Declared(PACKAGIST, name.lower(), spec_version(str(spec)), path, _exact(str(spec))))
    return out


def _composer_lock(text: str, path: str) -> list[Declared]:
    doc = _dict(_json(text))
    out = []
    for key in ("packages", "packages-dev"):
        for pkg in doc.get(key) or []:
            if isinstance(pkg, dict) and pkg.get("name") and pkg.get("version"):
                ver = str(pkg["version"]).lstrip("v")
                out.append(Declared(PACKAGIST, str(pkg["name"]).lower(), ver, path, True))
    return out


def declared(snap: Snapshot) -> list[Declared]:
    """Every dependency declaration in manifests and lock files (names and versions only)."""
    files = list(snap.text_files())

    def dirs(*names: str) -> set[str]:
        return {posixpath.dirname(f.path) for f in files if posixpath.basename(f.path).lower() in names}

    npm_locked = dirs("package-lock.json", "npm-shrinkwrap.json")
    go_mod = dirs("go.mod")
    central = _nuget_central(snap)
    out: list[Declared] = []
    for f in files:
        base = posixpath.basename(f.path).lower()
        t, p = f.text or "", f.path
        if is_requirements(p):
            out += _pep508(t.splitlines(), p)
        elif base == "pyproject.toml":
            out += _pyproject(t, p)
        elif base == "pipfile":
            out += _pipfile(t, p)
        elif base in ("poetry.lock", "uv.lock", "pdm.lock"):
            out += _toml_lock(t, p, PYPI)
        elif base == "pipfile.lock":
            out += _pipfile_lock(t, p)
        elif base == "package.json":
            out += _package_json(t, p, posixpath.dirname(p) in npm_locked)
        elif base in ("package-lock.json", "npm-shrinkwrap.json"):
            out += _package_lock(t, p)
        elif base == "pom.xml":
            out += _pom(t, p)
        elif base in ("build.gradle", "build.gradle.kts"):
            out += _gradle(t, p)
        elif base.endswith(".lockfile") and "gradle" in base:
            out += _gradle_lock(t, p)
        elif base in ("gemfile", "gems.rb"):
            out += _gemfile(t, p)
        elif base in ("gemfile.lock", "gems.locked"):
            out += _gemfile_lock(t, p)
        elif base.endswith((".csproj", ".fsproj", ".vbproj")):
            out += _csproj(t, p, central)
        elif base == "packages.lock.json":
            out += _packages_lock(t, p)
        elif base == "packages.config":
            out += _packages_config(t, p)
        elif base == "go.mod":
            out += _go_mod(t, p)
        elif base == "go.sum" and posixpath.dirname(p) not in go_mod:
            out += _go_sum(t, p)
        elif base == "composer.json":
            out += _composer(t, p)
        elif base == "composer.lock":
            out += _composer_lock(t, p)
        elif base == "cargo.lock":
            out += _toml_lock(t, p, CRATES)
    return out


def collect(snap: Snapshot, decl: list[Declared] | None = None) -> list[tuple[str, str, str, str]]:
    """(ecosystem, name, version, path) for exactly pinned dependencies (lock files and exact pins)."""
    deps = {(d.eco, d.name, d.version, d.path) for d in (declared(snap) if decl is None else decl) if d.exact}
    return sorted(deps)[:MAX_QUERIES]


# (manifest path pattern, ecosystem, why its versions could not be checked when nothing exact sits next to it)
GAP_REASONS: list[tuple[str, str, str]] = [
    (
        r"(^|/)package\.json$",
        NPM,
        "no package-lock.json next to it (yarn.lock / pnpm-lock.yaml are not parsed) and no exact versions",
    ),
    (
        r"(^|/)(requirements[\w.-]*\.(txt|in)|requirements/[\w.-]+\.(txt|in)|pyproject\.toml|pipfile)$",
        PYPI,
        "no lock file (poetry.lock, uv.lock, Pipfile.lock, pdm.lock) and no ==-pinned requirements",
    ),
    (
        r"(^|/)(pom\.xml|build\.gradle(\.kts)?)$",
        MAVEN,
        "versions come from a parent POM, BOM or plugin and need a build to resolve; no gradle lockfile",
    ),
    (r"(^|/)(gemfile|gems\.rb)$", GEMS, "no Gemfile.lock; Gemfile version ranges cannot be checked"),
    (r"\.(cs|fs|vb)proj$", NUGET, "no packages.lock.json and PackageReference versions are not literal"),
    (r"(^|/)composer\.json$", PACKAGIST, "no composer.lock and no exact versions"),
]


def coverage_gaps(snap: Snapshot, decl: list[Declared] | None = None) -> list[dict[str, object]]:
    """Manifests that declare dependencies none of which could be checked against OSV, with the reason."""
    decl = declared(snap) if decl is None else decl
    covered = {(d.eco, posixpath.dirname(d.path)) for d in decl if d.exact}
    # a lock file (or another manifest) next to it resolves everything the manifest declares
    locked = {(d.eco, posixpath.dirname(d.path), d.path) for d in decl if d.exact and LOCK_FILE.search(d.path)}
    by_path: dict[str, list[Declared]] = {}
    for d in decl:
        if not d.name.startswith("sdk:"):
            by_path.setdefault(d.path, []).append(d)
    out: list[dict[str, object]] = []
    for path in sorted(by_path):
        for pat, eco, reason in GAP_REASONS:
            if not re.search(pat, path.lower()):
                continue
            d = posixpath.dirname(path)
            if (eco, d) not in covered:
                out.append({"path": path, "ecosystem": eco, "reason": reason})
            elif not any(e == eco and dd == d and p != path for e, dd, p in locked):
                loose = [x for x in by_path[path] if not x.exact and (eco != MAVEN or ":" in x.name)]
                if loose:
                    out.append(
                        {
                            "path": path,
                            "ecosystem": eco,
                            "partial": True,
                            "unchecked": len(loose),
                            "reason": f"{len(loose)} of {len(by_path[path])} declared dependencies have no exact "
                            f"version ({reason})",
                        }
                    )
            break
    return out[:50]


def _severity(vuln: dict) -> str:
    s = str((vuln.get("database_specific") or {}).get("severity", "")).lower()
    if s == "moderate":
        s = "medium"
    return s if s in SEV_ORDER else "medium"


async def scan(snap: Snapshot, client: httpx.AsyncClient | None = None) -> tuple[list[RawFinding], dict[str, object]]:
    decl = declared(snap)
    deps = collect(snap, decl)
    ecosystems: dict[str, int] = {}
    for eco, *_ in deps:
        ecosystems[eco] = ecosystems.get(eco, 0) + 1
    stats: dict[str, object] = {"pinned_dependencies": len(deps), "checked": False, "ecosystems": ecosystems}
    gaps = coverage_gaps(snap, decl)
    if gaps:
        stats["not_analysed"] = gaps
    if not deps:
        stats["reason"] = (
            "no exactly pinned dependencies or lock files found" if gaps else "no dependency manifests found"
        )
        return [], stats
    own = client is None
    client = client or httpx.AsyncClient(timeout=20)
    try:
        hits: dict[str, list[tuple[str, str, str, str]]] = {}
        for i in range(0, len(deps), BATCH):
            chunk = deps[i : i + BATCH]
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
