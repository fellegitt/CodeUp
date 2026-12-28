from __future__ import annotations
#FP: [V3|wf:C] | Transakčný manifest, zálohy a kontrola konfliktov pre LoopWorkflow.

from collections.abc import Sequence
from dataclasses import dataclass
import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any, Final

from src.domain.enums import WipTaskStatus
from src.domain.models_patch import ParsedBlockResponse, TestResult
from src.domain.models_wip import NORMAL_PRIORITY, PendingRepair, WipEngineState, WipEngineTask
from src.domain.result import Result
from src.repositories.fs_atomic import atomic_write_bytes, sha256_bytes, validate_safe_path
from src.services.patch_planner import PlannedPatch, decode_utf8_strict

BACKUPS_DIR: Final[str] = ".codeup/backups"
MAX_BACKUP_ITERS: Final[int] = 10
MANIFEST_NAME: Final[str] = "manifest.json"
WIP_BACKUP_NAME: Final[str] = "wip_state.backup.json"
PYTHON_SUFFIXES: Final[tuple[str, ...]] = (".py", ".pyw")
_ENTRY_KEYS: Final[tuple[str, ...]] = (
    "rel_path", "operation", "existed_before", "pre_hash",
    "expected_post_hash", "encoding", "written", "deleted", "post_hash",
)


@dataclass(frozen=True, slots=True)
class StartupTransactionStatus:
    has_issue: bool
    iter_name: str = ""
    status: str = "clean"
    message: str = ""


@dataclass(frozen=True, slots=True)
class LoopResult:
    parsed: ParsedBlockResponse | None
    planned: PlannedPatch | None
    wip_state: WipEngineState
    iter_name: str
    next_round: int
    validation_level: str
    tests_passed: bool
    test_results: tuple[TestResult, ...] = ()
    test_file_warnings: tuple[str, ...] = ()
    repeated_error_detected: bool = False
    repeated_error_hash: str | None = None
    error_output: str = ""
    auto_repair_needed: bool = False
    pending_repair: PendingRepair | None = None
    error_code: str = ""
    cleared_error_hashes: tuple[str, ...] = ()


def validate_safe_rel_path(project_root: Path, rel_path: str) -> Result[Path]:
    res = validate_safe_path(project_root, rel_path)
    return Result.ok(res.unwrap()[1]) if res.is_ok else Result.fail(res.error or "Neplatná cesta", res.error_code or "INVALID_PATH")


def validate_manifest_schema(data: object) -> Result[dict[str, Any]]:
    if not isinstance(data, dict) or data.get("transaction_status") not in ("in_progress", "committed", "rolled_back"):
        return Result.fail("Neplatný manifest alebo transaction_status.", "CORRUPTED_MANIFEST")
    entries = data.get("files")
    if not isinstance(entries, list) or any(not isinstance(it, dict) or not all(k in it for k in _ENTRY_KEYS) for it in entries):
        return Result.fail("Položka súboru v manifeste má poškodenú schému.", "CORRUPTED_MANIFEST")
    return Result.ok(data)


def write_manifest_atomic(manifest_path: Path, payload: dict[str, Any]) -> Result[None]:
    chk = validate_manifest_schema(payload)
    if chk.is_fail:
        return Result.fail(chk.error or "Neplatná schéma manifestu.", "CORRUPTED_MANIFEST")
    raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    res = atomic_write_bytes(manifest_path, raw)
    return Result.ok(None) if res.is_ok else Result.fail(res.error or "Zápis manifestu zlyhal.", "MANIFEST_IO_ERROR")


def read_manifest(manifest_path: Path) -> Result[dict[str, Any]]:
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return Result.fail(f"Poškodený manifest '{manifest_path.name}': {exc}", "CORRUPTED_MANIFEST")
    return validate_manifest_schema(raw)


def detect_test_file_warnings(planned: PlannedPatch) -> tuple[str, ...]:
    warnings: list[str] = []
    for path in (*planned.created_files, *planned.modified_files, *planned.deleted_files):
        norm = path.replace("\\", "/").lower()
        if norm.startswith(("tests/", "test/")):
            action = "zmazaný" if path in planned.deleted_files else "upravený"
            warnings.append(f"UPOZORNENIE: Testovací súbor bol {action}: {path}")
    return tuple(warnings)


def to_engine_tasks(parsed: ParsedBlockResponse, existing_tasks: Sequence[WipEngineTask] = ()) -> tuple[WipEngineTask, ...]:
    existing_by_id = {t.id: t for t in existing_tasks}
    tasks: list[WipEngineTask] = []
    for item in parsed.delta.tasks:
        prev = existing_by_id.get(item.id)
        try:
            status = WipTaskStatus(item.status.strip().lower())
        except ValueError:
            status = prev.status if prev else WipTaskStatus.IN_PROGRESS
        tasks.append(WipEngineTask(
            id=item.id, status=status,
            parent=item.parent if item.parent.strip() else (prev.parent if prev else ""),
            title=item.title if item.title.strip() else (prev.title if prev else ""),
            done_criteria=item.done_criteria if item.done_criteria.strip() else (prev.done_criteria if prev else ""),
            files=item.files if item.files else (prev.files if prev else ()),
            note=item.note if item.note.strip() else (prev.note if prev else ""),
            priority=prev.priority if prev else NORMAL_PRIORITY,
        ))
    return tuple(tasks)


def closes_all_open_tasks(state: WipEngineState, proposed: Sequence[WipEngineTask]) -> bool:
    open_ids = {t.id for t in state.tasks if t.status != WipTaskStatus.DONE}
    return bool(open_ids) and open_ids.issubset({t.id for t in proposed if t.status == WipTaskStatus.DONE})


def write_pre_compact_backup(
    backups_dir: Path, state_path: Path, session: str, round_number: int,
    tokens_before: int, tokens_after: int, archived_task_ids: Sequence[str],
) -> Path:
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    backup_path = backups_dir / f"wip_pre_compact_r{round_number}_{stamp}.json"
    prev_state: object = None
    if state_path.is_file():
        try:
            prev_state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            prev_state = None
    payload = {
        "event_type": "wip_pre_compact", "timestamp": stamp, "session": session, "round": round_number,
        "tokens_before": tokens_before, "tokens_after": tokens_after,
        "archived_task_ids": list(archived_task_ids), "previous_wip_state": prev_state,
    }
    atomic_write_bytes(backup_path, json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"))
    return backup_path


def check_entry_conflict(project_root: Path, entry: dict[str, Any]) -> tuple[str | None, bool]:
    rel = str(entry["rel_path"])
    path_res = validate_safe_rel_path(project_root, rel)
    if path_res.is_fail:
        return f"{rel}: {path_res.error}", False
    target = path_res.unwrap()
    op, written, deleted = str(entry["operation"]), bool(entry["written"]), bool(entry["deleted"])
    pre_h, post_h, exp_h = entry["pre_hash"], entry["post_hash"], entry["expected_post_hash"]
    try:
        exists = target.exists()
        actual = sha256_bytes(target.read_bytes()) if exists and target.is_file() else None
    except OSError as exc:
        return f"{rel}: chyba čítania súboru: {exc}", False
    if written and not deleted:
        return (None, True) if (exists and actual == post_h) else (f"{rel}: očakávaný post_hash={post_h}, aktuálny={actual}", False)
    if written and deleted:
        return (None, True) if not exists else (f"{rel}: súbor bol zmazaný, ale znova vznikol", False)
    if op == "delete":
        if exists and actual == pre_h:
            return None, False
        return (None, True) if not exists else (f"{rel}: konflikt pri delete (pre={pre_h}, aktuálny={actual})", False)
    if (not exists and pre_h is None) or (exists and actual == pre_h):
        return None, False
    return (None, True) if (exists and actual == exp_h) else (f"{rel}: konflikt pri obnove (pre={pre_h}, exp={exp_h}, cur={actual})", False)


def build_manifest_entry(rel: str, files_dir: Path, raw_snapshot: Any, planned: PlannedPatch) -> dict[str, Any]:
    existed = rel in raw_snapshot
    op = "create" if rel in planned.created_files else ("delete" if rel in planned.deleted_files else "replace")
    pre_hash, encoding, backup_file = None, "utf-8", ""
    if existed:
        raw_bytes = raw_snapshot[rel]
        pre_hash = sha256_bytes(raw_bytes)
        dec = decode_utf8_strict(raw_bytes, rel)
        encoding = dec.unwrap()[1] if dec.is_ok else "utf-8"
        backup_file = hashlib.sha256(rel.encode()).hexdigest() + ".bak"
        atomic_write_bytes(files_dir / backup_file, raw_bytes)
    return {
        "rel_path": rel, "backup_file": backup_file, "operation": op, "existed_before": existed,
        "pre_hash": pre_hash, "expected_post_hash": planned.expected_post_hashes.get(rel),
        "encoding": encoding, "written": False, "deleted": False, "post_hash": None,
    }


def _restore_single_entry(project_root: Path, files_dir: Path, entry: dict[str, Any]) -> Result[str]:
    rel = str(entry["rel_path"])
    path_res = validate_safe_rel_path(project_root, rel)
    if path_res.is_fail:
        return Result.fail(path_res.error or f"Neplatná cesta: {rel}", path_res.error_code or "INVALID_PATH")
    target = path_res.unwrap()
    try:
        if not bool(entry["existed_before"]):
            target.unlink(missing_ok=True)
            return Result.ok(rel)
        res = atomic_write_bytes(target, (files_dir / str(entry["backup_file"])).read_bytes())
        return Result.ok(rel) if res.is_ok else Result.fail(res.error or f"Rollback {rel} zlyhal.", "IO_ERROR")
    except OSError as exc:
        return Result.fail(f"Rollback súboru {rel} zlyhal: {exc}", "IO_ERROR")


def restore_manifest_entries(project_root: Path, target_dir: Path, to_restore: Sequence[dict[str, Any]]) -> Result[list[str]]:
    restored, files_dir = [], target_dir / "files"
    for entry in to_restore:
        res = _restore_single_entry(project_root, files_dir, entry)
        if res.is_fail:
            return Result.fail(res.error or "Rollback zlyhal.", res.error_code or "IO_ERROR")
        restored.append(res.unwrap())
    return Result.ok(restored)


def _apply_single_entry(project_root: Path, entry: dict[str, Any], planned: PlannedPatch, encode_fn: Any) -> Result[None]:
    rel, target = str(entry["rel_path"]), project_root / str(entry["rel_path"])
    try:
        if entry["operation"] == "delete":
            target.unlink(missing_ok=True)
            entry["written"], entry["deleted"], entry["post_hash"] = True, True, None
            return Result.ok(None)
        raw = encode_fn(planned.files[rel], str(entry["encoding"]))
        res = atomic_write_bytes(target, raw)
        if res.is_fail:
            return Result.fail(res.error or f"Zápis {rel} zlyhal.", "IO_ERROR")
        entry["written"], entry["deleted"], entry["post_hash"] = True, False, sha256_bytes(raw)
        return Result.ok(None)
    except OSError as exc:
        return Result.fail(f"Chyba zápisu súboru {rel}: {exc}", "IO_ERROR")


def apply_files_with_manifest(
    project_root: Path, iter_dir: Path, manifest: dict[str, Any], planned: PlannedPatch, encode_fn: Any
) -> Result[None]:
    manifest_path = iter_dir / MANIFEST_NAME
    for entry in manifest["files"]:
        step = _apply_single_entry(project_root, entry, planned, encode_fn)
        if step.is_fail:
            return step
        man_res = write_manifest_atomic(manifest_path, manifest)
        if man_res.is_fail:
            return Result.fail(man_res.error or "Aktualizácia manifestu zlyhala.", "MANIFEST_IO_ERROR")
    return Result.ok(None)
