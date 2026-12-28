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
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from src.domain.constants import UTF8_ENCODING
from src.domain.models_project import BlacklistConfig
from src.domain.result import Result
from src.utils.path_utils import normalize_slashes, validate_relative_path

_LOG = logging.getLogger(__name__)
GIT_STATUS_TIMEOUT_SEC: Final[float] = 5.0
DEFAULT_IGNORE_DIRS: Final[frozenset[str]] = frozenset({
    ".git", ".venv", "venv", "__pycache__", ".codeup", ".pytest_cache",
    ".ruff_cache", ".mypy_cache", "node_modules", "build", ".gradle", "dist",
})

_FP_PREFIX_RE = re.compile(r"^\s*(?:#|//{1,3}|<!--)\s*FP:\s*(.+?)(?:-->)?\s*$")
_XML_ROOT_RE = re.compile(r"<([A-Za-z_][A-Za-z0-9_.:-]*)")
_XML_ID_RE = re.compile(r'android:id="@\+id/([A-Za-z0-9_]+)"')
_REGEX_SCANNERS: Final[dict[str, tuple[tuple[str, re.Pattern[str]], ...]]] = {
    ".kt": (
        ("class", re.compile(r"\b(?:class|interface|object|enum\s+class)\s+([A-Za-z_][A-Za-z0-9_]*)")),
        ("fun", re.compile(r"\bfun\s+(?:<[^>]+>\s*)?([A-Za-z_][A-Za-z0-9_]*)\s*\(")),
    ),
    ".java": (
        ("class", re.compile(r"\b(?:class|interface|object|enum\s+class)\s+([A-Za-z_][A-Za-z0-9_]*)")),
        ("fun", re.compile(r"^\s*(?:public|private|protected)\s+(?:static\s+)?[\w<>,\s\[\]]+\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(", re.MULTILINE)),
    ),
    ".dart": (
        ("class", re.compile(r"\b(?:class|mixin|enum)\s+([A-Za-z_][A-Za-z0-9_]*)")),
        ("fun", re.compile(r"^(?:Future<[^>]+>|Stream<[^>]+>|void|int|double|String|bool|[A-Z][A-Za-z0-9_<>?]*)\s+([a-z_][A-Za-z0-9_]*)\s*\(", re.MULTILINE)),
    ),
    ".ts": (
        ("type", re.compile(r"\b(?:export\s+)?(?:class|interface|type|enum)\s+([A-Za-z_][A-Za-z0-9_]*)")),
        ("fn", re.compile(r"\b(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(")),
    ),
}
_SUPPORTED_EXTS: Final[frozenset[str]] = frozenset({".py", ".pyw", ".xml", *_REGEX_SCANNERS})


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
    # Podporuje rovnocenne #FP: (Python), //FP: (Dart/Kotlin/Java/TS) a <!-- FP: --> (XML).
    for line in content.splitlines()[:12]:
        match = _FP_PREFIX_RE.match(line)
        if match:
            return match.group(1).strip()
    return ""


def _scan_python(content: str) -> tuple[str, tuple[str, ...]]:
    fp_header = _extract_fp_header(content)
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return fp_header, ()
    symbols = {
        f"class {node.name}" if isinstance(node, ast.ClassDef) else f"def {node.name}"
        for node in tree.body
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
    }
    return fp_header, tuple(sorted(symbols))


def _scan_xml(content: str) -> tuple[str, tuple[str, ...]]:
    symbols = {f"id {m.group(1)}" for m in _XML_ID_RE.finditer(content)}
    root_match = _XML_ROOT_RE.search(content)
    if root_match:
        symbols.add(f"tag {root_match.group(1)}")
    return _extract_fp_header(content), tuple(sorted(symbols))


def _scan_content(ext: str, content: str) -> tuple[str, tuple[str, ...]]:
    if ext in {".py", ".pyw"}:
        return _scan_python(content)
    if ext == ".xml":
        return _scan_xml(content)
    symbols = {f"{prefix} {m.group(1)}" for prefix, rx in _REGEX_SCANNERS[ext] for m in rx.finditer(content)}
    return _extract_fp_header(content), tuple(sorted(symbols))


def _load_gitignore_patterns(root_path: Path) -> tuple[str, ...]:
    gitignore = root_path / ".gitignore"
    if not gitignore.is_file():
        return ()
    try:
        lines = gitignore.read_text(encoding=UTF8_ENCODING, errors="replace").splitlines()
    except OSError:
        return ()
    return tuple(ln.strip() for ln in lines if ln.strip() and not ln.strip().startswith(("#", "!")))


def _matches_ignore(rel_path: str, name: str, patterns: tuple[str, ...]) -> bool:
    for raw in patterns:
        pat = normalize_slashes(raw).lstrip("/")
        if not pat:
            continue
        if pat.endswith("/"):
            dp = pat.rstrip("/")
            if name == dp or rel_path == dp or rel_path.startswith(f"{dp}/"):
                return True
        elif ("/" in pat and fnmatch.fnmatch(rel_path, pat)) or (
            "/" not in pat and (fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(rel_path, pat))
        ):
            return True
    return False


def _is_dir_blocked(rel_dir_path: str, name: str, bl: BlacklistConfig | None) -> bool:
    return bl is not None and (name in bl.dirs or rel_dir_path in bl.dirs)


def _is_file_blocked(rel_path: str, name: str, suffix: str, bl: BlacklistConfig | None) -> bool:
    if bl is None:
        return False
    return suffix.lower() in bl.normalized_extensions() or name in bl.files or rel_path in bl.files


def _iter_project_files(
    root_path: Path,
    ignore_dirs: frozenset[str],
    ignore_patterns: tuple[str, ...] = (),
    blacklist: BlacklistConfig | None = None,
    supported_only: bool = True,
) -> list[tuple[str, Path]]:
    collected: list[tuple[str, Path]] = []
    for current_root, dir_names, file_names in os.walk(root_path, onerror=lambda _err: None):
        base = Path(current_root)
        rel_dir = normalize_slashes(str(base.relative_to(root_path))) if base != root_path else ""
        dir_names[:] = [
            n for n in sorted(dir_names)
            if n not in ignore_dirs
            and not _is_dir_blocked(f"{rel_dir}/{n}" if rel_dir else n, n, blacklist)
            and not _matches_ignore(f"{rel_dir}/{n}" if rel_dir else n, n, ignore_patterns)
        ]
        for fname in sorted(file_names):
            full = base / fname
            if supported_only and full.suffix.lower() not in _SUPPORTED_EXTS:
                continue
            try:
                rel = validate_relative_path(normalize_slashes(str(full.relative_to(root_path))))
            except ValueError:
                continue
            if not _is_file_blocked(rel, fname, full.suffix, blacklist) and not _matches_ignore(rel, fname, ignore_patterns):
                collected.append((rel, full))
    return sorted(collected, key=lambda item: item[0])


def list_all_project_files(
    root_path: Path,
    blacklist: BlacklistConfig | None = None,
    ignore_patterns: Sequence[str] = (),
    ignore_dirs: frozenset[str] | None = None,
) -> tuple[str, ...]:
    """Vráti všetky súbory v koreni projektu okrem blacklistovaných priečinkov, súborov a prípon."""
    if not root_path.is_dir():
        return ()
    ignores = DEFAULT_IGNORE_DIRS if ignore_dirs is None else ignore_dirs
    patterns = tuple(dict.fromkeys((*_load_gitignore_patterns(root_path), *ignore_patterns)))
    return tuple(rel for rel, _full in _iter_project_files(root_path, ignores, patterns, blacklist, supported_only=False))


def _scan_single_file(rel_path: str, file_path: Path) -> FileMapEntry | None:
    try:
        stat_info = file_path.stat()
        content = file_path.read_text(encoding=UTF8_ENCODING, errors="replace")
    except OSError as exc:
        _LOG.warning("Preskakujem nedostupný súbor %s: %s", rel_path, exc)
        return None
    fp_header, symbols = _scan_content(file_path.suffix.lower(), content)
    return FileMapEntry(rel_path, stat_info.st_mtime_ns, stat_info.st_size, fp_header, symbols)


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


def _resolve_entry(rel_path: str, full_path: Path, prev_cache: Mapping[str, FileMapEntry]) -> tuple[FileMapEntry | None, bool]:
    try:
        st = full_path.stat()
    except OSError:
        return None, False
    cached = prev_cache.get(rel_path)
    if cached and cached.mtime_ns == st.st_mtime_ns and cached.size_bytes == st.st_size:
        return cached, True
    return _scan_single_file(rel_path, full_path), False


def scan_project_map(
    root_path: Path,
    ignore_dirs: frozenset[str] | None = None,
    cache: Mapping[str, FileMapEntry] | None = None,
    ignore_patterns: Sequence[str] = (),
    blacklist: BlacklistConfig | None = None,
) -> Result[ProjectMapSnapshot]:
    """Vykoná inkrementálny sken súborov projektu s cache, .gitignore, ignore_patterns a blacklistom."""
    if not root_path.exists() or not root_path.is_dir():
        return Result.fail(f"Koreňový priečinok projektu neexistuje: {root_path}", "INVALID_PROJECT_ROOT")
    ignores = DEFAULT_IGNORE_DIRS if ignore_dirs is None else ignore_dirs
    patterns = tuple(dict.fromkeys((*_load_gitignore_patterns(root_path), *ignore_patterns)))
    prev_cache = cache or {}
    entries, updated_cache, reused, scanned = [], {}, 0, 0
    for rel_path, full_path in _iter_project_files(root_path, ignores, patterns, blacklist, supported_only=True):
        entry, is_reused = _resolve_entry(rel_path, full_path, prev_cache)
        if entry is None:
            continue
        reused += int(is_reused)
        scanned += int(not is_reused)
        entries.append(entry)
        updated_cache[rel_path] = entry
    sorted_entries = tuple(sorted(entries, key=lambda item: item.rel_path))
    return Result.ok(ProjectMapSnapshot(sorted_entries, updated_cache, format_map_text(sorted_entries), reused, scanned))


def _run_git_status(root_path: Path, timeout_sec: float) -> Result[str]:
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        done = subprocess.run(
            ["git", "status", "--porcelain", "-uall"], cwd=root_path, capture_output=True,
            text=True, encoding=UTF8_ENCODING, errors="replace", timeout=timeout_sec, check=False, creationflags=flags,
        )
    except subprocess.TimeoutExpired:
        return Result.fail("Príkaz git status vypršal.", "GIT_TIMEOUT")
    except FileNotFoundError:
        return Result.fail("Príkaz git nie je dostupný v PATH.", "GIT_NOT_FOUND")
    except OSError as exc:
        return Result.fail(f"Chyba spustenia git status: {exc}", "GIT_ERROR")
    if done.returncode != 0:
        return Result.fail(done.stderr.strip() or done.stdout.strip() or "Repozitár nie je git projekt.", "GIT_ERROR")
    return Result.ok(done.stdout)


def list_git_modified_files(root_path: Path, timeout_sec: float = GIT_STATUS_TIMEOUT_SEC) -> Result[tuple[str, ...]]:
    """Bezpečne získa zoznam lokálne upravených alebo nových súborov cez git status."""
    if not root_path.is_dir():
        return Result.fail(f"Koreňový priečinok neexistuje: {root_path}", "INVALID_PROJECT_ROOT")
    git_res = _run_git_status(root_path, timeout_sec)
    if git_res.is_fail:
        return Result.fail(git_res.error or "Chyba git status.", git_res.error_code or "GIT_ERROR")
    found: list[str] = []
    for raw_line in git_res.unwrap().splitlines():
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


def serialize_cache(cache: Mapping[str, FileMapEntry]) -> dict[str, dict[str, Any]]:
    """Serializuje mtime cache do čistého slovníka vhodného na uloženie v repozitári."""
    return {
        rel_path: {
            "rel_path": e.rel_path, "mtime_ns": e.mtime_ns, "size_bytes": e.size_bytes,
            "fp_header": e.fp_header, "symbols": list(e.symbols),
        }
        for rel_path, e in sorted(cache.items())
    }


def deserialize_cache(raw: Mapping[str, Any]) -> dict[str, FileMapEntry]:
    """Deserializuje mtime cache zo slovníka uloženého v repozitári."""
    result: dict[str, FileMapEntry] = {}
    for rel_path, payload in raw.items():
        if not isinstance(payload, Mapping):
            continue
        raw_sym = payload.get("symbols", ())
        symbols = tuple(str(sym) for sym in raw_sym) if isinstance(raw_sym, (list, tuple)) else ()
        result[str(rel_path)] = FileMapEntry(
            rel_path=str(payload.get("rel_path", rel_path)), mtime_ns=int(payload.get("mtime_ns", 0)),
            size_bytes=int(payload.get("size_bytes", 0)), fp_header=str(payload.get("fp_header", "")), symbols=symbols,
        )
    return result
