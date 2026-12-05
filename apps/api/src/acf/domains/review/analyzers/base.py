"""Shared types for analyzers. Analyzers are pure functions over a read-only snapshot; they never
execute, import or build customer code."""

from __future__ import annotations

import io
import posixpath
import stat
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field

MAX_FILE_BYTES = 1_000_000
MAX_MEMBERS = 20_000
MAX_TOTAL_UNCOMPRESSED = 300_000_000
MAX_RATIO = 200  # zip-bomb guard: uncompressed / compressed per member
SKIP_DIRS = {
    "node_modules",
    ".git",
    "vendor",
    "dist",
    "build",
    ".venv",
    "venv",
    "__pycache__",
    ".next",
    "target",
    ".terraform",
    ".idea",
    ".vscode",
    "coverage",
    ".gradle",
    "bin",
    "obj",
    "Pods",
}


class ArchiveError(ValueError):
    pass


@dataclass(frozen=True)
class FileEntry:
    path: str
    size: int
    text: str | None  # None for binary or oversized files


@dataclass
class Snapshot:
    """In-memory view of a code archive. Only small text files are decoded."""

    files: dict[str, FileEntry] = field(default_factory=dict)
    skipped: int = 0

    def text_files(self) -> Iterator[FileEntry]:
        return (f for f in self.files.values() if f.text is not None)

    def get(self, path: str) -> str | None:
        f = self.files.get(path)
        return f.text if f else None

    def by_name(self, *names: str) -> Iterator[FileEntry]:
        lower = {n.lower() for n in names}
        return (f for f in self.text_files() if posixpath.basename(f.path).lower() in lower)


@dataclass
class RawFinding:
    area: str
    severity: str
    title: str
    description: str
    recommendation: str
    rule_id: str
    evidence: list[dict[str, object]] = field(default_factory=list)
    effort: str | None = None
    origin: str = "analyzer"
    confidence: float = 1.0


def _safe_name(name: str) -> str | None:
    if name.startswith("/") or "\\" in name or "\x00" in name:
        return None
    norm = posixpath.normpath(name)
    if norm.startswith("..") or norm == ".":
        return None
    return norm


def load_zip(data: bytes) -> Snapshot:
    """Read a zip archive without extracting it to disk."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ArchiveError("Not a valid zip archive") from exc
    infos = [i for i in zf.infolist() if not i.is_dir()]
    if len(infos) > MAX_MEMBERS:
        raise ArchiveError(f"Archive has more than {MAX_MEMBERS} files")
    if sum(i.file_size for i in infos) > MAX_TOTAL_UNCOMPRESSED:
        raise ArchiveError("Archive is too large when uncompressed")
    names = [n for i in infos if (n := _safe_name(i.filename))]
    # GitHub/GitLab zips wrap everything in one top-level folder; strip it.
    tops = {n.split("/", 1)[0] for n in names}
    strip = len(tops) == 1 and all("/" in n for n in names)
    snap = Snapshot()
    for info in infos:
        name = _safe_name(info.filename)
        if name is None or stat.S_ISLNK(info.external_attr >> 16):
            snap.skipped += 1
            continue
        if strip:
            name = name.split("/", 1)[1]
        parts = name.split("/")
        if any(p in SKIP_DIRS for p in parts[:-1]):
            snap.skipped += 1
            continue
        text: str | None = None
        if info.file_size <= MAX_FILE_BYTES and (
            info.compress_size == 0 or info.file_size / max(info.compress_size, 1) <= MAX_RATIO
        ):
            raw = zf.read(info)
            if b"\x00" not in raw[:8000]:
                try:
                    text = raw.decode("utf-8")
                except UnicodeDecodeError:
                    text = raw.decode("latin-1") if raw.isascii() else None
        snap.files[name] = FileEntry(name, info.file_size, text)
    return snap


def line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def snippet(text: str, line: int, *, max_len: int = 200) -> str:
    lines = text.splitlines()
    return lines[line - 1].strip()[:max_len] if 0 < line <= len(lines) else ""
