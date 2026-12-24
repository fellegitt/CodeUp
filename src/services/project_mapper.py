from __future__ import annotations
#FP: [V3|svc:C] | Inkrementálny skener štruktúry projektu (.py AST, ostatné jazyky regex) s mtime cache bez repozitárov.
#FD: id=svc.project_mapper | layer=svc | role=generátor kompaktnej mapy projektu .codeup/map.txt
#FD: triggers=scan_project_map,format_map_text,serialize_cache,deserialize_cache
#FD: inputs=root_path,ignore_dirs,cache | outputs=Result[ProjectMapSnapshot],str

import ast
import fnmatch
import logging
import os
import re
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from src.domain.constants import UTF8_ENCODING
from src.domain.result import Result
from src.utils.path_utils import normalize_slashes, validate_relative_path

_LOG = logging.getLogger(__name__)
GIT_STATUS_TIMEOUT_SEC: Final[float] = 5.0

DEFAULT_IGNORE_DIRS: Final[frozenset[str]] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        ".codeup",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        "node_modules",
        "build",
        ".gradle",
        "dist",
    }
)

_FP_PREFIX_RE = re.compile(r"(?:#|//|<!--)\s*FP:\s*(.+?)(?:-->)?\s*$")
_JVM_TYPE_RE = re.compile(r"\b(?:class|interface|object|enum\s+class)\s+([A-Za-z_][A-Za-z0-9_]*)")
_JVM_FUN_RE = re.compile(r"\bfun\s+(?:<[^>]+>\s*)?([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_JAVA_METHOD_RE = re.compile(
    r"^\s*(?:public|private|protected)\s+(?:static\s+)?[\w<>,\s\[\]]+\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(",
    re.MULTILINE,
)
_DART_TYPE_RE = re.compile(r"\b(?:class|mixin|enum)\s+([A-Za-z_][A-Za-z0-9_]*)")
_DART_FUN_RE = re.compile(
    r"^(?:Future<[^>]+>|Stream<[^>]+>|void|int|double|String|bool|[A-Z][A-Za-z0-9_<>?]*)\s+"
    r"([a-z_][A-Za-z0-9_]*)\s*\(",
    re.MULTILINE,
)
_XML_ROOT_RE = re.compile(r"<([A-Za-z_][A-Za-z0-9_.:-]*)")
_XML_ID_RE = re.compile(r'android:id="@\+id/([A-Za-z0-9_]+)"')
_TS_TYPE_RE = re.compile(r"\b(?:export\s+)?(?:class|interface|type|enum)\s+([A-Za-z_][A-Za-z0-9_]*)")
_TS_FUN_RE = re.compile(r"\b(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(")


@dataclass(frozen=True, slots=True)
class FileMapEntry:
    """Nemenný záznam jedného naskenovaného súboru v mape projektu."""

    rel_path: str
    mtime_ns: int
    size_bytes: int
    fp_header: str = ""
    symbols: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ProjectMapSnapshot:
    """Výsledok inkrementálneho skenu projektu vrátane aktualizovanej mtime cache."""

    entries: tuple[FileMapEntry, ...]
    cache: dict[str, FileMapEntry]
    map_text: str
    reused_count: int
    scanned_count: int


def _extract_fp_header(content: str) -> str:
    for line in content.splitlines()[:8]:
        match = _FP_PREFIX_RE.search(line.strip())
        if match:
            return match.group(1).strip()
    return ""


def _scan_python(content: str) -> tuple[str, tuple[str, ...]]:
    fp_header = _extract_fp_header(content)
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return fp_header, ()
    symbols: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            symbols.append(f"class {node.name}")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            symbols.append(f"def {node.name}")
    return fp_header, tuple(sorted(set(symbols)))


def _scan_jvm_like(content: str) -> tuple[str, tuple[str, ...]]:
    fp_header = _extract_fp_header(content)
    symbols = {f"class {m.group(1)}" for m in _JVM_TYPE_RE.finditer(content)}
    symbols.update(f"fun {m.group(1)}" for m in _JVM_FUN_RE.finditer(content))
    symbols.update(f"fun {m.group(1)}" for m in _JAVA_METHOD_RE.finditer(content))
    return fp_header, tuple(sorted(symbols))


def _scan_dart(content: str) -> tuple[str, tuple[str, ...]]:
    fp_header = _extract_fp_header(content)
    symbols = {f"class {m.group(1)}" for m in _DART_TYPE_RE.finditer(content)}
    symbols.update(f"fun {m.group(1)}" for m in _DART_FUN_RE.finditer(content))
    return fp_header, tuple(sorted(symbols))


def _scan_xml(content: str) -> tuple[str, tuple[str, ...]]:
    fp_header = _extract_fp_header(content)
    symbols: set[str] = set()
    root_match = _XML_ROOT_RE.search(content)
    if root_match:
        symbols.add(f"tag {root_match.group(1)}")
    symbols.update(f"id {m.group(1)}" for m in _XML_ID_RE.finditer(content))
    return fp_header, tuple(sorted(symbols))


def _scan_ts(content: str) -> tuple[str, tuple[str, ...]]:
    fp_header = _extract_fp_header(content)
    symbols = {f"type {m.group(1)}" for m in _TS_TYPE_RE.finditer(content)}
    symbols.update(f"fn {m.group(1)}" for m in _TS_FUN_RE.finditer(content))
    return fp_header, tuple(sorted(symbols))


_EXT_SCANNERS: Final[dict[str, Callable[[str], tuple[str, tuple[str, ...]]]]] = {
    ".py": _scan_python,
    ".pyw": _scan_python,
    ".kt": _scan_jvm_like,
    ".java": _scan_jvm_like,
    ".dart": _scan_dart,
    ".xml": _scan_xml,
    ".ts": _scan_ts,
}


def _load_gitignore_patterns(root_path: Path) -> tuple[str, ...]:
    gitignore = root_path / ".gitignore"
    if not gitignore.is_file():
        return ()
    try:
        raw_lines = gitignore.read_text(encoding=UTF8_ENCODING, errors="replace").splitlines()
    except OSError:
        return ()
    patterns: list[str] = []
    for line in raw_lines:
        clean = line.strip()
        if not clean or clean.startswith("#") or clean.startswith("!"):
            continue
        patterns.append(clean)
    return tuple(patterns)


def _matches_ignore(rel_path: str, name: str, patterns: tuple[str, ...]) -> bool:
    for pattern in patterns:
        pat = normalize_slashes(pattern).lstrip("/")
        if not pat:
            continue
        if pat.endswith("/"):
            dir_pat = pat.rstrip("/")
            if name == dir_pat or rel_path == dir_pat or rel_path.startswith(f"{dir_pat}/"):
                return True
        elif "/" in pat:
            if fnmatch.fnmatch(rel_path, pat):
                return True
        elif fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(rel_path, pat):
            return True
    return False


def _iter_supported_files(
    root_path: Path,
    ignore_dirs: frozenset[str],
    ignore_patterns: tuple[str, ...] = (),
) -> list[tuple[str, Path]]:
    collected: list[tuple[str, Path]] = []
    for current_root, dir_names, file_names in os.walk(root_path, onerror=lambda _err: None):
        base_dir = Path(current_root)
        rel_dir = normalize_slashes(str(base_dir.relative_to(root_path))) if base_dir != root_path else ""
        kept_dirs: list[str] = []
        for name in sorted(dir_names):
            dir_rel = f"{rel_dir}/{name}" if rel_dir else name
            if name in ignore_dirs or _matches_ignore(dir_rel, name, ignore_patterns):
                continue
            kept_dirs.append(name)
        dir_names[:] = kept_dirs
        for file_name in sorted(file_names):
            full_path = base_dir / file_name
            if full_path.suffix.lower() not in _EXT_SCANNERS:
                continue
            try:
                rel_path = validate_relative_path(normalize_slashes(str(full_path.relative_to(root_path))))
            except ValueError:
                continue
            if _matches_ignore(rel_path, file_name, ignore_patterns):
                continue
            collected.append((rel_path, full_path))
    return sorted(collected, key=lambda item: item[0])


def _scan_single_file(rel_path: str, file_path: Path) -> FileMapEntry | None:
    try:
        stat_info = file_path.stat()
        content = file_path.read_text(encoding=UTF8_ENCODING, errors="replace")
    except OSError as exc:
        _LOG.warning("Preskakujem nedostupný súbor %s: %s", rel_path, exc)
        return None
    scanner = _EXT_SCANNERS[file_path.suffix.lower()]
    fp_header, symbols = scanner(content)
    return FileMapEntry(
        rel_path=rel_path,
        mtime_ns=stat_info.st_mtime_ns,
        size_bytes=stat_info.st_size,
        fp_header=fp_header,
        symbols=symbols,
    )


def format_map_text(entries: Sequence[FileMapEntry]) -> str:
    """Naformátuje deterministický abecedne zoradený obsah map.txt."""
    lines = ["# Mapa projektu (deterministický výstup, zoradené podľa cesty)"]
    for entry in sorted(entries, key=lambda item: item.rel_path):
        parts = [entry.rel_path]
        if entry.fp_header:
            parts.append(entry.fp_header)
        if entry.symbols:
            parts.append(f"sym: {', '.join(entry.symbols)}")
        lines.append(" | ".join(parts))
    return "\n".join(lines) + "\n"


def scan_project_map(
    root_path: Path,
    ignore_dirs: frozenset[str] | None = None,
    cache: Mapping[str, FileMapEntry] | None = None,
    ignore_patterns: Sequence[str] = (),
) -> Result[ProjectMapSnapshot]:
    """Vykoná inkrementálny sken súborov projektu s cache, .gitignore a ignore_patterns."""
    if not root_path.exists() or not root_path.is_dir():
        return Result.fail(
            error=f"Koreňový priečinok projektu neexistuje: {root_path}",
            error_code="INVALID_PROJECT_ROOT",
        )
    active_ignores = DEFAULT_IGNORE_DIRS if ignore_dirs is None else ignore_dirs
    all_patterns = tuple(dict.fromkeys((*_load_gitignore_patterns(root_path), *ignore_patterns)))
    previous_cache = cache if cache is not None else {}
    entries: list[FileMapEntry] = []
    updated_cache: dict[str, FileMapEntry] = {}
    reused_count = 0
    scanned_count = 0
    for rel_path, full_path in _iter_supported_files(root_path, active_ignores, all_patterns):
        try:
            stat_info = full_path.stat()
        except OSError:
            continue
        cached = previous_cache.get(rel_path)
        if cached and cached.mtime_ns == stat_info.st_mtime_ns and cached.size_bytes == stat_info.st_size:
            entry: FileMapEntry | None = cached
            reused_count += 1
        else:
            entry = _scan_single_file(rel_path, full_path)
            if entry is not None:
                scanned_count += 1
        if entry is None:
            continue
        entries.append(entry)
        updated_cache[rel_path] = entry
    sorted_entries = tuple(sorted(entries, key=lambda item: item.rel_path))
    return Result.ok(
        ProjectMapSnapshot(
            entries=sorted_entries,
            cache=updated_cache,
            map_text=format_map_text(sorted_entries),
            reused_count=reused_count,
            scanned_count=scanned_count,
        )
    )


def list_git_modified_files(
    root_path: Path,
    timeout_sec: float = GIT_STATUS_TIMEOUT_SEC,
) -> Result[tuple[str, ...]]:
    """Bezpečne získa zoznam lokálne upravených alebo nových súborov cez git status."""
    if not root_path.is_dir():
        return Result.fail(f"Koreňový priečinok neexistuje: {root_path}", error_code="INVALID_PROJECT_ROOT")
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        completed = subprocess.run(
            ["git", "status", "--porcelain", "-uall"],
            cwd=root_path,
            capture_output=True,
            text=True,
            encoding=UTF8_ENCODING,
            errors="replace",
            timeout=timeout_sec,
            check=False,
            creationflags=creationflags,
        )
    except subprocess.TimeoutExpired:
        return Result.fail("Príkaz git status vypršal.", error_code="GIT_TIMEOUT")
    except FileNotFoundError:
        return Result.fail("Príkaz git nie je dostupný v PATH.", error_code="GIT_NOT_FOUND")
    except OSError as exc:
        return Result.fail(f"Chyba spustenia git status: {exc}", error_code="GIT_ERROR")
    if completed.returncode != 0:
        detail = completed.stderr.strip() or completed.stdout.strip() or "Repozitár nie je git projekt."
        return Result.fail(detail, error_code="GIT_ERROR")
    found: list[str] = []
    for raw_line in completed.stdout.splitlines():
        if len(raw_line) < 4:
            continue
        raw_path = raw_line[3:].split(" -> ")[-1].strip().strip('"')
        try:
            rel = validate_relative_path(normalize_slashes(raw_path))
        except ValueError:
            continue
        if (root_path / rel).is_file():
            found.append(rel)
    return Result.ok(tuple(sorted(set(found))))


def serialize_cache(cache: Mapping[str, FileMapEntry]) -> dict[str, dict[str, object]]:
    """Serializuje mtime cache do čistého slovníka vhodného na uloženie v repozitári."""
    return {
        rel_path: {
            "rel_path": entry.rel_path,
            "mtime_ns": entry.mtime_ns,
            "size_bytes": entry.size_bytes,
            "fp_header": entry.fp_header,
            "symbols": list(entry.symbols),
        }
        for rel_path, entry in sorted(cache.items())
    }


def deserialize_cache(raw: Mapping[str, object]) -> dict[str, FileMapEntry]:
    """Deserializuje mtime cache zo slovníka uloženého v repozitári."""
    result: dict[str, FileMapEntry] = {}
    for rel_path, payload in raw.items():
        if not isinstance(payload, Mapping):
            continue
        raw_symbols = payload.get("symbols", ())
        symbols = tuple(str(sym) for sym in raw_symbols) if isinstance(raw_symbols, (list, tuple)) else ()
        result[str(rel_path)] = FileMapEntry(
            rel_path=str(payload.get("rel_path", rel_path)),
            mtime_ns=int(payload.get("mtime_ns", 0)),
            size_bytes=int(payload.get("size_bytes", 0)),
            fp_header=str(payload.get("fp_header", "")),
            symbols=symbols,
        )
    return result
