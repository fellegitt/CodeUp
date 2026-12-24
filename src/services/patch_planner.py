from __future__ import annotations
#FP: [V3|svc:C] | Atomický in-memory plánovač operácií write, replace a delete s normalizáciou CRLF/LF.
#FD: id=svc.patch_planner | triggers=plan_patch | inputs=operations,snapshot | outputs=Result[PlannedPatch]

import ast
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from src.domain.enums import PatchAction
from src.domain.models_patch import PatchOperation
from src.domain.result import Result
from src.utils.path_utils import validate_relative_path
from src.utils.text_utils import normalize_newlines


@dataclass(frozen=True, slots=True)
class PlannedPatch:
    """Nemenný výsledok atomického plánovania zmien nad snímkom súborov."""

    files: Mapping[str, str]
    created_files: tuple[str, ...] = ()
    modified_files: tuple[str, ...] = ()
    deleted_files: tuple[str, ...] = ()


def _normalize_snapshot(snapshot: Mapping[str, str]) -> Result[dict[str, str]]:
    normalized: dict[str, str] = {}
    for raw_path, content in snapshot.items():
        try:
            rel_path = validate_relative_path(raw_path)
        except ValueError as exc:
            return Result.fail(f"Neplatná cesta v snímku '{raw_path}': {exc}", "INVALID_PATH")
        normalized[rel_path] = normalize_newlines(content)
    return Result.ok(normalized)


def _apply_replace(working: dict[str, str], op: PatchOperation, rel_path: str) -> Result[None]:
    if rel_path not in working:
        return Result.fail(f"Súbor pre replace neexistuje: {rel_path}", "FILE_NOT_FOUND")
    search = normalize_newlines(op.search)
    if not search:
        return Result.fail(f"Prázdny search blok pre súbor: {rel_path}", "EMPTY_SEARCH")
    current = working[rel_path]
    count = current.count(search)
    if count == 0:
        return Result.fail(f"Search blok sa nenašiel v súbore: {rel_path}", "SEARCH_NOT_FOUND")
    if count > 1:
        return Result.fail(f"Nejednoznačný search blok (výskyt={count}) v súbore: {rel_path}", "AMBIGUOUS_SEARCH")
    working[rel_path] = current.replace(search, normalize_newlines(op.replace), 1)
    return Result.ok(None)


def _apply_operation(working: dict[str, str], op: PatchOperation) -> Result[None]:
    try:
        rel_path = validate_relative_path(op.rel_path)
    except ValueError as exc:
        return Result.fail(f"Neplatná cesta operácie '{op.rel_path}': {exc}", "INVALID_PATH")
    match op.action:
        case PatchAction.WRITE:
            working[rel_path] = normalize_newlines(op.content)
            return Result.ok(None)
        case PatchAction.REPLACE:
            return _apply_replace(working, op, rel_path)
        case PatchAction.DELETE:
            if rel_path not in working:
                return Result.fail(f"Nemožno zmazať neexistujúci súbor: {rel_path}", "DELETE_MISSING_FILE")
            del working[rel_path]
            return Result.ok(None)
    return Result.fail(f"Nepodporovaná patch akcia: {op.action}", "INVALID_ACTION")


_PYTHON_SUFFIXES: Final[tuple[str, ...]] = (".py", ".pyw")


def _validate_python_syntax(working: Mapping[str, str], changed_paths: Sequence[str]) -> Result[None]:
    for rel_path in changed_paths:
        if not rel_path.lower().endswith(_PYTHON_SUFFIXES):
            continue
        try:
            ast.parse(working[rel_path], filename=rel_path)
        except SyntaxError as exc:
            line = exc.lineno or 0
            msg = exc.msg or "Neplatná syntax Pythonu"
            return Result.fail(
                f"Syntaktická chyba v súbore '{rel_path}' (riadok {line}): {msg}",
                "SYNTAX_ERROR",
            )
    return Result.ok(None)


def plan_patch(
    operations: Sequence[PatchOperation],
    snapshot: Mapping[str, str],
) -> Result[PlannedPatch]:
    """Aplikuje všetky operácie v pamäti; pri jedinom zlyhaní vráti Result.fail bez čiastočného plánu."""
    snap_res = _normalize_snapshot(snapshot)
    if snap_res.is_fail:
        return Result.fail(snap_res.error or "Neplatný snímok.", snap_res.error_code or "INVALID_PATH")
    original = snap_res.unwrap()
    working = dict(original)
    for op in operations:
        step_res = _apply_operation(working, op)
        if step_res.is_fail:
            return Result.fail(step_res.error or "Zlyhanie plánu.", step_res.error_code or "PATCH_ERROR")
    created = tuple(sorted(path for path in working if path not in original))
    deleted = tuple(sorted(path for path in original if path not in working))
    modified = tuple(sorted(path for path in working if path in original and working[path] != original[path]))
    syntax_res = _validate_python_syntax(working, (*created, *modified))
    if syntax_res.is_fail:
        return Result.fail(syntax_res.error or "Syntaktická chyba.", syntax_res.error_code or "SYNTAX_ERROR")
    return Result.ok(
        PlannedPatch(
            files=MappingProxyType(working),
            created_files=created,
            modified_files=modified,
            deleted_files=deleted,
        )
    )
