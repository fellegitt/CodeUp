from __future__ import annotations
#FP: [V3|svc:C] | Atomický in-memory plánovač write, replace a delete s CRLF/LF, BOM, difflib a SHA-256 hashmi.
#FD: id=svc.patch_planner | triggers=plan_patch,plan_patch_bytes | inputs=operations,snapshot,project_root | outputs=Result[PlannedPatch]

import ast
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import difflib
import hashlib
from pathlib import Path
from types import MappingProxyType
from typing import Final

from src.domain.enums import PatchAction
from src.domain.models_patch import PatchOperation
from src.domain.result import Result
from src.utils.path_utils import validate_no_symlinks, validate_patch_relative_path

_UTF8_BOM_STR: Final[str] = "\ufeff"
_UTF8_BOM_BYTES: Final[bytes] = b"\xef\xbb\xbf"
_PYTHON_SUFFIXES: Final[tuple[str, ...]] = (".py", ".pyw")


def decode_utf8_strict(raw_bytes: bytes, rel_path: str = "") -> Result[tuple[str, str]]:
    """Dekóduje bajty výhradne ako UTF-8 alebo UTF-8 BOM bez automatickej konverzie."""
    encoding = "utf-8-bom" if raw_bytes.startswith(_UTF8_BOM_BYTES) else "utf-8"
    try:
        decoded = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        label = f" '{rel_path}'" if rel_path else ""
        return Result.fail(f"Súbor{label} nie je platné UTF-8 kódovanie: {exc}", "INVALID_ENCODING")
    return Result.ok((decoded.removeprefix(_UTF8_BOM_STR) if encoding == "utf-8-bom" else decoded, encoding))


def encode_with_single_bom(text: str, encoding: str) -> bytes:
    """Zakóduje text do bajtov so zachovaním najviac jedného UTF-8 BOM na začiatku."""
    raw = text.removeprefix(_UTF8_BOM_STR).encode("utf-8")
    return _UTF8_BOM_BYTES + raw if encoding == "utf-8-bom" else raw


def _strip_line_ending(line: str) -> str:
    if line.endswith("\r\n"):
        return line[:-2]
    return line[:-1] if line.endswith(("\n", "\r")) else line


def _dominant_newline(text: str) -> str:
    crlf = text.count("\r\n")
    return "\r\n" if crlf > (text.count("\n") - crlf) else "\n"


def _normalize_block_newlines(block: str, target_nl: str) -> str:
    if not block:
        return block
    return "".join(
        (_strip_line_ending(part) + target_nl) if len(_strip_line_ending(part)) < len(part) else _strip_line_ending(part)
        for part in block.splitlines(keepends=True)
    )


def _find_match_indices(lines: list[str], search_lines: list[str], tolerant: bool) -> list[int]:
    if not search_lines or len(search_lines) > len(lines):
        return []
    key = (lambda s: _strip_line_ending(s).rstrip(" \t")) if tolerant else _strip_line_ending
    norm_search = [key(line) for line in search_lines]
    norm_lines = [key(line) for line in lines]
    width = len(norm_search)
    return [idx for idx in range(len(norm_lines) - width + 1) if norm_lines[idx:idx + width] == norm_search]


def _closest_match_diagnostic(rel_path: str, src_lines: list[str], search_lines: list[str]) -> str:
    if not src_lines:
        return f"Search blok sa nenašiel v prázdnom súbore ({rel_path})."
    search_text = "\n".join(_strip_line_ending(line) for line in search_lines)
    width = max(1, min(len(search_lines), len(src_lines)))
    best_ratio, best_idx = -1.0, 0
    for idx in range(len(src_lines) - width + 1):
        cand = "\n".join(_strip_line_ending(line) for line in src_lines[idx:idx + width])
        ratio = difflib.SequenceMatcher(None, search_text, cand).ratio()
        if ratio > best_ratio:
            best_ratio, best_idx = ratio, idx
    snippet = " | ".join(_strip_line_ending(line) for line in src_lines[best_idx:best_idx + min(width, 3)])
    end_ln = best_idx + width
    return (
        f"Search blok sa nenašiel ({rel_path}); najbližšia zhoda: "
        f"riadky {best_idx + 1}-{end_ln} ({best_ratio * 100:.1f}%): {snippet[:160]}"
    )


def _apply_replace_preserving_newlines(content: str, search: str, replacement: str, rel_path: str = "") -> Result[str]:
    if not search:
        return Result.fail("Prázdny search blok.", "EMPTY_SEARCH")
    src_lines = content.splitlines(keepends=True)
    search_lines = search.splitlines(keepends=True)
    matches = _find_match_indices(src_lines, search_lines, tolerant=False)
    if not matches:
        matches = _find_match_indices(src_lines, search_lines, tolerant=True)
    if not matches:
        return Result.fail(_closest_match_diagnostic(rel_path, src_lines, search_lines), "SEARCH_NOT_FOUND")
    if len(matches) > 1:
        return Result.fail(f"Nejednoznačný search blok (výskyt={len(matches)}).", "AMBIGUOUS_SEARCH")
    start, end = matches[0], matches[0] + len(search_lines)
    dominant_nl = _dominant_newline(content)
    norm_repl = _normalize_block_newlines(replacement, dominant_nl)
    if src_lines[end - 1].endswith(("\r\n", "\n", "\r")) and norm_repl and not norm_repl.endswith(("\r\n", "\n", "\r")):
        norm_repl += dominant_nl
    return Result.ok("".join([*src_lines[:start], norm_repl, *src_lines[end:]]))


@dataclass(frozen=True, slots=True)
class PlannedPatch:
    """Nemenný výsledok atomického plánovania zmien nad snímkom súborov."""

    files: Mapping[str, str]
    created_files: tuple[str, ...] = ()
    modified_files: tuple[str, ...] = ()
    deleted_files: tuple[str, ...] = ()
    expected_post_hashes: Mapping[str, str | None] = MappingProxyType({})


def _normalize_snapshot(snapshot: Mapping[str, str]) -> Result[tuple[dict[str, str], dict[str, str]]]:
    normalized: dict[str, str] = {}
    encodings: dict[str, str] = {}
    for raw_path, content in snapshot.items():
        try:
            rel_path = validate_patch_relative_path(raw_path)
        except ValueError as exc:
            return Result.fail(f"Neplatná cesta v snímku '{raw_path}': {exc}", "INVALID_PATH")
        has_bom = content.startswith(_UTF8_BOM_STR)
        encodings[rel_path] = "utf-8-bom" if has_bom else "utf-8"
        normalized[rel_path] = content.removeprefix(_UTF8_BOM_STR)
    return Result.ok((normalized, encodings))


def _check_operation_conflicts(operations: Sequence[PatchOperation]) -> Result[None]:
    seen_actions: dict[str, list[PatchAction]] = {}
    for op in operations:
        try:
            rel_path = validate_patch_relative_path(op.rel_path)
        except ValueError as exc:
            return Result.fail(f"Neplatná cesta operácie '{op.rel_path}': {exc}", "INVALID_PATH")
        seen_actions.setdefault(rel_path, []).append(op.action)
    for rel_path, actions in seen_actions.items():
        if len(actions) > 1 and any(action in (PatchAction.WRITE, PatchAction.DELETE) for action in actions):
            return Result.fail(
                f"Nemožno kombinovať WRITE alebo DELETE s inou operáciou na rovnaký súbor: {rel_path}",
                "CONFLICTING_OPERATIONS",
            )
    return Result.ok(None)


def _apply_operation(
    working: dict[str, str],
    encodings: dict[str, str],
    op: PatchOperation,
    project_root: Path | None,
) -> Result[None]:
    try:
        rel_path = validate_patch_relative_path(op.rel_path)
        if project_root is not None:
            validate_no_symlinks(project_root, rel_path)
    except ValueError as exc:
        return Result.fail(f"Neplatná cesta operácie '{op.rel_path}': {exc}", "INVALID_PATH")
    match op.action:
        case PatchAction.WRITE:
            has_bom = op.content.startswith(_UTF8_BOM_STR) or encodings.get(rel_path) == "utf-8-bom"
            target_nl = _dominant_newline(working[rel_path]) if rel_path in working else "\n"
            working[rel_path] = _normalize_block_newlines(op.content.removeprefix(_UTF8_BOM_STR), target_nl)
            encodings[rel_path] = "utf-8-bom" if has_bom else "utf-8"
            return Result.ok(None)
        case PatchAction.REPLACE:
            if rel_path not in working:
                return Result.fail(f"Súbor pre replace neexistuje: {rel_path}", "FILE_NOT_FOUND")
            res = _apply_replace_preserving_newlines(working[rel_path], op.search, op.replace, rel_path)
            if res.is_fail:
                return Result.fail(res.error or "Chyba replace.", res.error_code or "SEARCH_ERROR")
            working[rel_path] = res.unwrap()
            return Result.ok(None)
        case PatchAction.DELETE:
            if rel_path not in working:
                return Result.fail(f"Nemožno zmazať neexistujúci súbor: {rel_path}", "DELETE_MISSING_FILE")
            del working[rel_path]
            return Result.ok(None)
    return Result.fail(f"Nepodporovaná patch akcia: {op.action}", "INVALID_ACTION")


def _validate_python_syntax(working: Mapping[str, str], changed_paths: Sequence[str]) -> Result[None]:
    for rel_path in changed_paths:
        if not rel_path.lower().endswith(_PYTHON_SUFFIXES):
            continue
        try:
            ast.parse(working[rel_path].removeprefix(_UTF8_BOM_STR), filename=rel_path)
        except SyntaxError as exc:
            return Result.fail(
                f"Syntaktická chyba v súbore '{rel_path}' (riadok {exc.lineno or 0}): {exc.msg}",
                "SYNTAX_ERROR",
            )
    return Result.ok(None)


def _compute_post_hashes(
    working: Mapping[str, str],
    encodings: Mapping[str, str],
    created: tuple[str, ...],
    modified: tuple[str, ...],
    deleted: tuple[str, ...],
) -> dict[str, str | None]:
    hashes: dict[str, str | None] = {}
    for path in (*created, *modified):
        raw = encode_with_single_bom(working[path], encodings.get(path, "utf-8"))
        hashes[path] = hashlib.sha256(raw).hexdigest()
    for path in deleted:
        hashes[path] = None
    return hashes


def plan_patch(
    operations: Sequence[PatchOperation],
    snapshot: Mapping[str, str],
    project_root: Path | None = None,
) -> Result[PlannedPatch]:
    """Aplikuje všetky operácie v pamäti so zachovaním CRLF/LF, jediného BOM a SHA-256 hashov."""
    conflict_res = _check_operation_conflicts(operations)
    if conflict_res.is_fail:
        return Result.fail(conflict_res.error or "Konflikt operácií.", conflict_res.error_code or "PATCH_ERROR")
    snap_res = _normalize_snapshot(snapshot)
    if snap_res.is_fail:
        return Result.fail(snap_res.error or "Neplatný snímok.", snap_res.error_code or "INVALID_PATH")
    original, encodings = snap_res.unwrap()
    working = dict(original)
    for op in operations:
        step_res = _apply_operation(working, encodings, op, project_root)
        if step_res.is_fail:
            return Result.fail(step_res.error or "Zlyhanie plánu.", step_res.error_code or "PATCH_ERROR")
    created = tuple(sorted(path for path in working if path not in original))
    deleted = tuple(sorted(path for path in original if path not in working))
    modified = tuple(sorted(path for path in working if path in original and working[path] != original[path]))
    syntax_res = _validate_python_syntax(working, (*created, *modified))
    if syntax_res.is_fail:
        return Result.fail(syntax_res.error or "Syntaktická chyba.", syntax_res.error_code or "SYNTAX_ERROR")
    final_files = {
        path: (_UTF8_BOM_STR + text if encodings.get(path) == "utf-8-bom" else text)
        for path, text in working.items()
    }
    post_hashes = _compute_post_hashes(working, encodings, created, modified, deleted)
    return Result.ok(PlannedPatch(
        files=MappingProxyType(final_files),
        created_files=created,
        modified_files=modified,
        deleted_files=deleted,
        expected_post_hashes=MappingProxyType(post_hashes),
    ))


def plan_patch_bytes(
    operations: Sequence[PatchOperation],
    raw_snapshot: Mapping[str, bytes],
    project_root: Path | None = None,
) -> Result[PlannedPatch]:
    """Overí striktné UTF-8 kódovanie bajtového snímku a vytvorí atomický plán patchu."""
    text_snapshot: dict[str, str] = {}
    for raw_path, raw_bytes in raw_snapshot.items():
        dec_res = decode_utf8_strict(raw_bytes, raw_path)
        if dec_res.is_fail:
            return Result.fail(dec_res.error or "Neplatné kódovanie.", "INVALID_ENCODING")
        decoded, encoding = dec_res.unwrap()
        text_snapshot[raw_path] = (_UTF8_BOM_STR + decoded) if encoding == "utf-8-bom" else decoded
    return plan_patch(operations, text_snapshot, project_root=project_root)
