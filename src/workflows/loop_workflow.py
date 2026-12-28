from __future__ import annotations
#FP: [V3|wf:C] | 11-krokový transakčný LoopWorkflow so zálohou iter_{N}, AST rollbackom, ROLLBACK_CONFLICT a history.jsonl.
#FD: id=wf.loop | triggers=execute_round,rollback,check_startup_transaction,prepare_next_round | inputs=raw_response | outputs=Result[LoopResult]

import ast
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
import datetime as dt
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import tempfile
import time
from typing import Any, Final
from uuid import uuid4

from src.domain.constants import WIP_MAX_TOKENS
from src.domain.enums import WipTaskStatus
from src.domain.models_patch import ParsedBlockResponse, TestResult
from src.domain.models_wip import (
    HIGH_PRIORITY,
    NORMAL_PRIORITY,
    PendingRepair,
    ReviewIdeaDecision,
    ReviewQuestionAnswer,
    WipEngineState,
    WipEngineTask,
    WipFileNote,
    WipIdea,
    WipQuestion,
)
from src.domain.result import Result
from src.repositories.ai_interaction_repo import (
    AiInteractionPhase,
    AiInteractionRecord,
    AiInteractionStatus,
    AttachedFileMeta,
    utc_now_iso,
)
from src.repositories.error_log_repo import ErrorLogRepository
from src.repositories.history_repo import HistoryRepository
from src.repositories.wip_repo import WipStateRepository
from src.services.block_parser import parse_block_response
from src.services.patch_planner import (
    PlannedPatch,
    decode_utf8_strict,
    encode_with_single_bom,
    plan_patch_bytes,
)
from src.services.repair_planner import plan_pending_repair
from src.services.wip_compiler import compile_wip_txt
from src.services.wip_state_engine import apply_engine_round
from src.services.wip_state_engine import manually_close_awaiting_test as _engine_close_awaiting
from src.workflows.protocols import AiInteractionRepoProtocol, CommandRunnerProtocol

_LOG = logging.getLogger(__name__)
_BACKUPS_DIR: Final[str] = ".codeup/backups"
_MAX_BACKUP_ITERS: Final[int] = 10
_MANIFEST_NAME: Final[str] = "manifest.json"
_WIP_BACKUP_NAME: Final[str] = "wip_state.backup.json"
_PYTHON_SUFFIXES: Final[tuple[str, ...]] = (".py", ".pyw")


@dataclass(frozen=True, slots=True)
class StartupTransactionStatus:
    """Výsledok kontroly neukončených alebo poškodených transakcií pri štarte."""

    has_issue: bool
    iter_name: str = ""
    status: str = "clean"
    message: str = ""


@dataclass(frozen=True, slots=True)
class LoopResult:
    """Výsledok jednej pracovnej transakcie LoopWorkflow."""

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


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
        tmp_path = Path(tmp_name)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _validate_manifest_schema(data: object) -> Result[dict[str, Any]]:
    if not isinstance(data, dict):
        return Result.fail("Manifest musí byť JSON objekt.", "CORRUPTED_MANIFEST")
    status = data.get("transaction_status")
    entries = data.get("files")
    if status not in ("in_progress", "committed", "rolled_back"):
        return Result.fail(f"Neplatný transaction_status v manifeste: {status!r}", "CORRUPTED_MANIFEST")
    if not isinstance(entries, list):
        return Result.fail("Pole 'files' v manifeste musí byť zoznam.", "CORRUPTED_MANIFEST")
    required = ("rel_path", "operation", "existed_before", "pre_hash", "expected_post_hash", "encoding", "written", "deleted", "post_hash")
    for item in entries:
        if not isinstance(item, dict) or not all(k in item for k in required):
            return Result.fail("Položka súboru v manifeste má poškodenú schému.", "CORRUPTED_MANIFEST")
    return Result.ok(data)


def _write_manifest_atomic(manifest_path: Path, payload: dict[str, Any]) -> Result[None]:
    raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    try:
        parsed = json.loads(raw.decode("utf-8"))
        chk = _validate_manifest_schema(parsed)
        if chk.is_fail:
            return Result.fail(chk.error or "Neplatná schéma manifestu.", "CORRUPTED_MANIFEST")
        _atomic_write_bytes(manifest_path, raw)
        return Result.ok(None)
    except (OSError, json.JSONDecodeError) as exc:
        return Result.fail(f"Zápis transakčného manifestu zlyhal: {exc}", "MANIFEST_IO_ERROR")


def _read_manifest(manifest_path: Path) -> Result[dict[str, Any]]:
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return Result.fail(f"Poškodený manifest '{manifest_path.name}': {exc}", "CORRUPTED_MANIFEST")
    return _validate_manifest_schema(raw)


def _detect_test_file_warnings(planned: PlannedPatch) -> tuple[str, ...]:
    warnings: list[str] = []
    for path in (*planned.created_files, *planned.modified_files, *planned.deleted_files):
        norm = path.replace("\\", "/").lower()
        if norm.startswith("tests/") or norm.startswith("test/"):
            action = "zmazaný" if path in planned.deleted_files else "upravený"
            warnings.append(f"UPOZORNENIE: Testovací súbor bol {action}: {path}")
    return tuple(warnings)


def _validate_safe_rel_path(project_root: Path, rel_path: str) -> Result[Path]:
    """Overí, že relatívna cesta nevystupuje mimo projektu a neobsahuje symlinky."""
    norm = rel_path.replace("\\", "/").strip()
    if not norm or "\x00" in norm:
        return Result.fail(f"Neplatná prázdna alebo poškodená cesta: {rel_path!r}", "INVALID_PATH")
    pure = Path(norm)
    if pure.is_absolute() or norm.startswith("/") or (len(norm) >= 2 and norm[1] == ":"):
        return Result.fail(f"Absolútna cesta nie je povolená: {rel_path}", "INVALID_PATH")
    if ".." in norm.split("/"):
        return Result.fail(f"Path traversal ('..') nie je povolený: {rel_path}", "INVALID_PATH")
    try:
        root_resolved = project_root.resolve()
        current = project_root
        for part in pure.parts:
            current = current / part
            if current.is_symlink():
                return Result.fail(f"Symlink nie je povolený v ceste: {rel_path}", "SYMLINK_FORBIDDEN")
        if not current.resolve().is_relative_to(root_resolved):
            return Result.fail(f"Cesta mieri mimo koreňa projektu: {rel_path}", "INVALID_PATH")
    except OSError as exc:
        return Result.fail(f"Chyba validácie cesty {rel_path}: {exc}", "IO_ERROR")
    return Result.ok(current)


def _to_engine_tasks(
    parsed: ParsedBlockResponse,
    existing_tasks: Sequence[WipEngineTask] = (),
) -> tuple[WipEngineTask, ...]:
    existing_by_id = {t.id: t for t in existing_tasks}
    tasks: list[WipEngineTask] = []
    for item in parsed.delta.tasks:
        prev = existing_by_id.get(item.id)
        try:
            status = WipTaskStatus(item.status.strip().lower())
        except ValueError:
            status = prev.status if prev is not None else WipTaskStatus.IN_PROGRESS
        parent = item.parent if item.parent.strip() else (prev.parent if prev is not None else "")
        title = item.title if item.title.strip() else (prev.title if prev is not None else "")
        done_criteria = item.done_criteria if item.done_criteria.strip() else (prev.done_criteria if prev is not None else "")
        files = item.files if item.files else (prev.files if prev is not None else ())
        note = item.note if item.note.strip() else (prev.note if prev is not None else "")
        priority = prev.priority if prev is not None else NORMAL_PRIORITY
        tasks.append(WipEngineTask(
            id=item.id,
            parent=parent,
            title=title,
            status=status,
            done_criteria=done_criteria,
            files=files,
            note=note,
            priority=priority,
        ))
    return tuple(tasks)


def _closes_all_open_tasks(state: WipEngineState, proposed: Sequence[WipEngineTask]) -> bool:
    open_ids = {t.id for t in state.tasks if t.status != WipTaskStatus.DONE}
    if not open_ids:
        return False
    closing_ids = {t.id for t in proposed if t.status == WipTaskStatus.DONE}
    return open_ids.issubset(closing_ids)


def _backup_key(rel_path: str) -> str:
    return hashlib.sha256(rel_path.encode("utf-8")).hexdigest() + ".bak"


def _write_pre_compact_backup(
    backups_dir: Path,
    state_path: Path,
    session: str,
    round_number: int,
    tokens_before: int,
    tokens_after: int,
    archived_task_ids: Sequence[str],
) -> Path:
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_path = backups_dir / f"wip_pre_compact_r{round_number}_{stamp}.json"
    prev_state: object = None
    if state_path.is_file():
        try:
            prev_state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            prev_state = None
    payload: dict[str, Any] = {
        "event_type": "wip_pre_compact",
        "timestamp": stamp,
        "session": session,
        "round": round_number,
        "tokens_before": tokens_before,
        "tokens_after": tokens_after,
        "archived_task_ids": list(archived_task_ids),
        "previous_wip_state": prev_state,
    }
    _atomic_write_bytes(backup_path, json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"))
    return backup_path


def _check_entry_conflict(project_root: Path, entry: dict[str, Any]) -> tuple[str | None, bool]:
    rel_path = str(entry["rel_path"])
    path_res = _validate_safe_rel_path(project_root, rel_path)
    if path_res.is_fail:
        return f"{rel_path}: {path_res.error}", False
    target = path_res.unwrap()
    op = str(entry["operation"])
    written = bool(entry["written"])
    deleted = bool(entry["deleted"])
    pre_hash = entry["pre_hash"]
    post_hash = entry["post_hash"]
    expected_post = entry["expected_post_hash"]

    try:
        exists = target.exists()
        actual_hash = _sha256_bytes(target.read_bytes()) if exists and target.is_file() else None
    except OSError as exc:
        return f"{rel_path}: chyba čítania súboru pri kontrole konfliktu: {exc}", False

    if written and not deleted:
        if not exists or actual_hash != post_hash:
            return f"{rel_path}: očakávaný post_hash={post_hash}, aktuálny={actual_hash}", False
        return None, True
    if written and deleted:
        if exists:
            return f"{rel_path}: súbor bol zmazaný transakciou, ale medzitým znova vznikol", False
        return None, True
    if op == "delete":
        if exists and actual_hash == pre_hash:
            return None, False
        if not exists:
            return None, True
        return f"{rel_path}: konflikt pri delete (pre_hash={pre_hash}, aktuálny={actual_hash})", False
    if (not exists and pre_hash is None) or (exists and actual_hash == pre_hash):
        return None, False
    if exists and actual_hash == expected_post:
        return None, True
    return f"{rel_path}: konflikt pri obnove (pre={pre_hash}, exp={expected_post}, aktuálny={actual_hash})", False


@dataclass(frozen=True, slots=True)
class LoopWorkflow:
    """Orchestrátor 11-krokového pracovného cyklu s transakčnými zálohami a history.jsonl."""

    project_root: Path
    wip_state_repo: WipStateRepository
    history_repo: HistoryRepository
    run_commands: CommandRunnerProtocol
    test_command_builder: Callable[[Sequence[str], str], tuple[tuple[str, ...], ...]] | None = None
    refresh_map_callback: Callable[[], Result[object]] | None = None
    pack_next_callback: Callable[[str, int], Result[object]] | None = None
    timeout_sec: int = 120
    wip_max_tokens: int = WIP_MAX_TOKENS
    error_log_repo: ErrorLogRepository | None = None
    interaction_repo: AiInteractionRepoProtocol | None = None

    def _log_interaction(
        self,
        phase: AiInteractionPhase,
        *,
        run_id: str,
        round_number: int,
        status: AiInteractionStatus,
        started_at: float,
        attached_files: tuple[AttachedFileMeta, ...] = (),
        response_text: str = "",
        result_summary: str = "",
        error_code: str = "",
        error_message: str = "",
    ) -> None:
        if self.interaction_repo is None:
            return
        self.interaction_repo.append_record(AiInteractionRecord(
            phase=phase,
            timestamp=utc_now_iso(),
            run_id=run_id,
            round_number=round_number,
            status=status,
            duration_ms=(time.perf_counter() - started_at) * 1000.0,
            attached_files=attached_files,
            response_text=response_text,
            result_summary=result_summary,
            error_code=error_code,
            error_message=error_message,
        ))

    @property
    def backups_dir(self) -> Path:
        return self.project_root / _BACKUPS_DIR

    def _load_engine_state(self) -> Result[WipEngineState]:
        loaded = self.wip_state_repo.load_state()
        if loaded.is_ok:
            return loaded
        if loaded.error_code in ("NOT_FOUND", "FILE_NOT_FOUND"):
            return Result.ok(WipEngineState(active_session=uuid4().hex[:8], current_round=1))
        return loaded

    def prepare_next_round(self, is_repair: bool = False) -> Result[tuple[str, int]]:
        """Priebežne inkrementuje round + 1 pre každý nový aj opravný balík a uloží ho."""
        state_res = self._load_engine_state()
        if state_res.is_fail:
            return Result.fail(state_res.error or "Chyba čítania wip_state.json.", state_res.error_code or "WIP_ERROR")
        state = state_res.unwrap()
        session = state.active_session or uuid4().hex[:8]
        base_round = max(1, state.current_round)
        round_key = f"{session}:{base_round}"
        next_round = base_round + 1 if (round_key in state.applied_rounds or is_repair) else base_round
        updated = replace(state, active_session=session, current_round=next_round)
        save_res = self.wip_state_repo.save_state(updated)
        if save_res.is_fail:
            return Result.fail(save_res.error or "Uloženie current_round zlyhalo.", save_res.error_code or "IO_ERROR")
        return Result.ok((session, next_round))

    def _list_iter_dirs(self) -> list[Path]:
        if not self.backups_dir.is_dir():
            return []
        return sorted(
            (p for p in self.backups_dir.iterdir() if p.is_dir() and p.name.startswith("iter_")),
            key=lambda p: int(p.name.split("_", 1)[1]) if p.name.split("_", 1)[1].isdigit() else -1,
        )

    def _next_iter_dir(self) -> Path:
        dirs = self._list_iter_dirs()
        last_num = 0
        if dirs:
            suffix = dirs[-1].name.split("_", 1)[1]
            last_num = int(suffix) if suffix.isdigit() else 0
        return self.backups_dir / f"iter_{last_num + 1}"

    def _rotate_backups(self) -> None:
        dirs = self._list_iter_dirs()
        while len(dirs) > _MAX_BACKUP_ITERS:
            oldest = dirs.pop(0)
            shutil.rmtree(oldest, ignore_errors=True)

    def backup_count(self) -> int:
        """Počet dostupných záloh pre manuálny Rollback (committed alebo in_progress)."""
        count = 0
        for iter_dir in self._list_iter_dirs():
            man_res = _read_manifest(iter_dir / _MANIFEST_NAME)
            if man_res.is_ok and man_res.unwrap()["transaction_status"] in ("committed", "in_progress"):
                count += 1
        return count

    def check_startup_transaction(self) -> Result[StartupTransactionStatus]:
        """Pri štarte overí existenciu neukončenej (in_progress) alebo poškodenej transakcie."""
        for iter_dir in reversed(self._list_iter_dirs()):
            man_path = iter_dir / _MANIFEST_NAME
            if not man_path.is_file():
                return Result.ok(StartupTransactionStatus(
                    has_issue=True,
                    iter_name=iter_dir.name,
                    status="corrupted",
                    message=f"Poškodená záloha {iter_dir.name}: chýba manifest.json. Automatické operácie sú zastavené.",
                ))
            man_res = _read_manifest(man_path)
            if man_res.is_fail:
                return Result.ok(StartupTransactionStatus(
                    has_issue=True,
                    iter_name=iter_dir.name,
                    status="corrupted",
                    message=f"Poškodený manifest v {iter_dir.name}: {man_res.error}. Automatické operácie sú zastavené.",
                ))
            tx_status = man_res.unwrap()["transaction_status"]
            if tx_status == "in_progress":
                return Result.ok(StartupTransactionStatus(
                    has_issue=True,
                    iter_name=iter_dir.name,
                    status="in_progress",
                    message=f"Detekovaná neukončená transakcia {iter_dir.name} (in_progress). Automatické operácie sú zastavené.",
                ))
        return Result.ok(StartupTransactionStatus(has_issue=False))

    def _read_raw_snapshot(self, rel_paths: Sequence[str]) -> Result[dict[str, bytes]]:
        snapshot: dict[str, bytes] = {}
        for rel in rel_paths:
            path_res = _validate_safe_rel_path(self.project_root, rel)
            if path_res.is_fail:
                return Result.fail(path_res.error or f"Neplatná cesta: {rel}", path_res.error_code or "INVALID_PATH")
            full = path_res.unwrap()
            try:
                if full.is_file():
                    snapshot[rel] = full.read_bytes()
            except OSError as exc:
                return Result.fail(f"Chyba čítania {rel}: {exc}", "IO_ERROR")
        return Result.ok(snapshot)

    def _create_backup_manifest(
        self,
        iter_dir: Path,
        session: str,
        round_number: int,
        raw_snapshot: Mapping[str, bytes],
        planned: PlannedPatch,
    ) -> Result[dict[str, Any]]:
        files_dir = iter_dir / "files"
        files_dir.mkdir(parents=True, exist_ok=True)
        entries: list[dict[str, Any]] = []
        changed = (*planned.created_files, *planned.modified_files, *planned.deleted_files)
        for rel in changed:
            existed = rel in raw_snapshot
            if rel in planned.created_files:
                op = "create"
            elif rel in planned.deleted_files:
                op = "delete"
            else:
                op = "replace"
            pre_hash: str | None = None
            encoding = "utf-8"
            backup_file = ""
            if existed:
                raw_bytes = raw_snapshot[rel]
                pre_hash = _sha256_bytes(raw_bytes)
                dec = decode_utf8_strict(raw_bytes, rel)
                encoding = dec.unwrap()[1] if dec.is_ok else "utf-8"
                backup_file = _backup_key(rel)
                _atomic_write_bytes(files_dir / backup_file, raw_bytes)
            entries.append({
                "rel_path": rel,
                "backup_file": backup_file,
                "operation": op,
                "existed_before": existed,
                "pre_hash": pre_hash,
                "expected_post_hash": planned.expected_post_hashes.get(rel),
                "encoding": encoding,
                "written": False,
                "deleted": False,
                "post_hash": None,
            })
        wip_existed = self.wip_state_repo.state_path.is_file()
        wip_pre_hash: str | None = None
        if wip_existed:
            wip_bytes = self.wip_state_repo.state_path.read_bytes()
            wip_pre_hash = _sha256_bytes(wip_bytes)
            _atomic_write_bytes(iter_dir / _WIP_BACKUP_NAME, wip_bytes)
        manifest: dict[str, Any] = {
            "transaction_status": "in_progress",
            "session": session,
            "round": round_number,
            "wip_state_existed": wip_existed,
            "wip_state_pre_hash": wip_pre_hash,
            "files": entries,
        }
        write_res = _write_manifest_atomic(iter_dir / _MANIFEST_NAME, manifest)
        if write_res.is_fail:
            return Result.fail(write_res.error or "Chyba zápisu manifestu.", "MANIFEST_IO_ERROR")
        return Result.ok(manifest)

    def _apply_files_with_manifest(
        self,
        iter_dir: Path,
        manifest: dict[str, Any],
        planned: PlannedPatch,
    ) -> Result[None]:
        manifest_path = iter_dir / _MANIFEST_NAME
        for entry in manifest["files"]:
            rel = str(entry["rel_path"])
            target = self.project_root / rel
            try:
                if entry["operation"] == "delete":
                    target.unlink(missing_ok=True)
                    entry["written"] = True
                    entry["deleted"] = True
                    entry["post_hash"] = None
                else:
                    raw = encode_with_single_bom(planned.files[rel], str(entry["encoding"]))
                    _atomic_write_bytes(target, raw)
                    entry["written"] = True
                    entry["deleted"] = False
                    entry["post_hash"] = _sha256_bytes(raw)
            except OSError as exc:
                return Result.fail(f"Chyba zápisu súboru {rel}: {exc}", "IO_ERROR")
            man_res = _write_manifest_atomic(manifest_path, manifest)
            if man_res.is_fail:
                return Result.fail(man_res.error or "Aktualizácia manifestu zlyhala.", "MANIFEST_IO_ERROR")
        return Result.ok(None)

    def _post_write_ast_check(self, planned: PlannedPatch) -> Result[None]:
        for rel in (*planned.created_files, *planned.modified_files):
            if not rel.lower().endswith(_PYTHON_SUFFIXES):
                continue
            target = self.project_root / rel
            try:
                text = target.read_text(encoding="utf-8-sig")
                ast.parse(text, filename=rel)
            except (OSError, SyntaxError, UnicodeDecodeError) as exc:
                return Result.fail(f"Po-zápisová AST kontrola zlyhala v {rel}: {exc}", "POST_WRITE_AST_ERROR")
        return Result.ok(None)

    def _run_validation_tests(
        self,
        test_targets: Sequence[str],
        validation_level: str,
    ) -> tuple[bool, bool, int, tuple[TestResult, ...], str, str]:
        commands = self.test_command_builder(test_targets, validation_level) if self.test_command_builder else ()
        if not commands:
            return False, False, 0, (), "", "Nie sú nakonfigurované žiadne testy."
        cmd_res = self.run_commands(commands, cwd=self.project_root, timeout_sec=self.timeout_sec)
        cmd_str = " && ".join(" ".join(c) for c in commands)
        if cmd_res.is_fail:
            err = cmd_res.error or "Spustenie testov zlyhalo."
            return True, False, 1, (TestResult(command=cmd_str, passed=False, exit_code=1, stderr=err),), cmd_str, err
        results = cmd_res.unwrap()
        if not results:
            return True, False, 1, (), cmd_str, "Zoznam spustených testov je prázdny."
        failing = [r for r in results if not r.passed]
        if failing:
            err_txt = "\n".join(r.stderr or r.stdout for r in failing if r.stderr or r.stdout)
            return True, False, failing[0].exit_code, results, cmd_str, err_txt
        return True, True, 0, results, cmd_str, ""

    def _record_patch_failure(
        self,
        base_state: WipEngineState,
        error_code: str,
        error_message: str,
        affected_files: Sequence[str] = (),
        *,
        session: str = "",
        round_number: int | None = None,
        iter_name: str = "",
        parsed: ParsedBlockResponse | None = None,
    ) -> Result[LoopResult]:
        repair = plan_pending_repair(
            error_code=error_code,
            error_message=error_message,
            affected_files=affected_files,
            previous_repair=base_state.pending_repair,
        )
        eff_session = session or base_state.active_session or uuid4().hex[:8]
        eff_round = round_number if round_number is not None else max(1, base_state.current_round)
        next_round = max(base_state.current_round, eff_round) + 1
        updated_state = replace(
            base_state,
            active_session=eff_session,
            current_round=next_round,
            pending_repair=repair,
        )
        save_res = self.wip_state_repo.save_state(updated_state)
        if save_res.is_fail:
            return Result.fail(save_res.error or "Uloženie wip_state.json zlyhalo.", "IO_ERROR")
        self.wip_state_repo.save_wip_txt(compile_wip_txt(updated_state))
        self.history_repo.append_round_audit(
            session=eff_session,
            round_number=eff_round,
            status="patch_failed",
            summary=f"Chyba patchu ({repair.error_code}): {repair.error_message[:120]}",
            files_changed=repair.affected_files,
            test_exit_code=1,
            error_text=f"{repair.error_code}: {repair.error_message}",
            validation_level="A",
            stagnation_rounds=updated_state.stagnation_rounds,
        )
        rep_res = self.history_repo.detect_repeated_error()
        repeated, rep_hash = (rep_res.unwrap()[0], rep_res.unwrap()[1]) if rep_res.is_ok else (False, None)
        return Result.ok(LoopResult(
            parsed=parsed,
            planned=None,
            wip_state=updated_state,
            iter_name=iter_name,
            next_round=next_round,
            validation_level="A",
            tests_passed=False,
            repeated_error_detected=repeated,
            repeated_error_hash=rep_hash,
            error_output=repair.error_message,
            auto_repair_needed=not repeated,
            pending_repair=repair,
            error_code=repair.error_code,
        ))

    def execute_round(self, raw_response: str) -> Result[LoopResult]:
        """Vykoná kompletnú 11-krokovú pracovnú transakciu podľa kap. 5.4."""
        # Krok 1: načítanie stavu, parsovanie block_parser, kontrola session/round a validácia v pamäti
        pending_error_hashes = (
            self.error_log_repo.snapshot_hashes() if self.error_log_repo is not None else ()
        )
        t_recv = time.perf_counter()
        state_res = self._load_engine_state()
        if state_res.is_fail:
            self._log_interaction(
                AiInteractionPhase.ERROR, run_id="", round_number=0, status=AiInteractionStatus.FAILED,
                started_at=t_recv, error_code=state_res.error_code or "WIP_ERROR",
                error_message=state_res.error or "Chyba čítania wip_state.json.",
            )
            return Result.fail(state_res.error or "Chyba čítania wip_state.json.", state_res.error_code or "WIP_ERROR")
        base_state = state_res.unwrap()
        self._log_interaction(
            AiInteractionPhase.RESPONSE_RECEIVE, run_id=base_state.active_session,
            round_number=max(0, base_state.current_round), status=AiInteractionStatus.OK,
            started_at=t_recv, response_text=raw_response,
            result_summary=f"Prijatá odpoveď ({len(raw_response)} znakov).",
        )
        t_parse = time.perf_counter()
        parsed_res = parse_block_response(
            raw_response,
            expected_session=base_state.active_session or None,
            applied_rounds=(),
        )
        if parsed_res.is_fail:
            self._log_interaction(
                AiInteractionPhase.BLOCK_PARSE, run_id=base_state.active_session,
                round_number=max(0, base_state.current_round), status=AiInteractionStatus.FAILED,
                started_at=t_parse, error_code=parsed_res.error_code or "INVALID_BLOCK",
                error_message=parsed_res.error or "Neplatná bloková odpoveď.",
            )
            return self._record_patch_failure(
                base_state,
                parsed_res.error_code or "INVALID_BLOCK",
                parsed_res.error or "Neplatná bloková odpoveď.",
            )
        parsed = parsed_res.unwrap()
        round_key = f"{parsed.delta.session}:{parsed.delta.round}"
        if round_key in base_state.applied_rounds:
            self._log_interaction(
                AiInteractionPhase.BLOCK_PARSE, run_id=parsed.delta.session,
                round_number=parsed.delta.round, status=AiInteractionStatus.FAILED,
                started_at=t_parse, error_code="DUPLICATE_ROUND",
                error_message=f"Duplicitné kolo {round_key}.",
            )
            return Result.fail(
                f"Odpoveď pre {round_key} už bola aplikovaná (ochrana proti duplicite).",
                error_code="DUPLICATE_ROUND",
            )
        self._log_interaction(
            AiInteractionPhase.BLOCK_PARSE, run_id=parsed.delta.session,
            round_number=parsed.delta.round, status=AiInteractionStatus.OK,
            started_at=t_parse, result_summary=f"Parsovaných {len(parsed.operations)} operácií.",
        )
        t_plan = time.perf_counter()
        affected = tuple(dict.fromkeys(op.rel_path for op in parsed.operations))
        snap_res = self._read_raw_snapshot(affected)
        if snap_res.is_fail:
            self._log_interaction(
                AiInteractionPhase.PATCH_PLAN, run_id=parsed.delta.session,
                round_number=parsed.delta.round, status=AiInteractionStatus.FAILED,
                started_at=t_plan, error_code=snap_res.error_code or "FILE_NOT_FOUND",
                error_message=snap_res.error or "Chyba čítania súborov.",
            )
            return self._record_patch_failure(
                base_state,
                snap_res.error_code or "FILE_NOT_FOUND",
                snap_res.error or "Chyba čítania súborov.",
                affected_files=affected,
                session=parsed.delta.session,
                round_number=parsed.delta.round,
                parsed=parsed,
            )
        raw_snapshot = snap_res.unwrap()
        plan_res = plan_patch_bytes(parsed.operations, raw_snapshot, project_root=self.project_root)
        if plan_res.is_fail:
            self._log_interaction(
                AiInteractionPhase.PATCH_PLAN, run_id=parsed.delta.session,
                round_number=parsed.delta.round, status=AiInteractionStatus.FAILED,
                started_at=t_plan, error_code=plan_res.error_code or "PATCH_ERROR",
                error_message=plan_res.error or "Validácia patchu zlyhala.",
            )
            return self._record_patch_failure(
                base_state,
                plan_res.error_code or "PATCH_ERROR",
                plan_res.error or "Validácia patchu zlyhala.",
                affected_files=affected,
                session=parsed.delta.session,
                round_number=parsed.delta.round,
                parsed=parsed,
            )
        planned = plan_res.unwrap()
        planned_meta = tuple(
            AttachedFileMeta(rel_path=rel, size_bytes=len(raw_snapshot.get(rel, b"")))
            for rel in affected
        )
        self._log_interaction(
            AiInteractionPhase.PATCH_PLAN, run_id=parsed.delta.session,
            round_number=parsed.delta.round, status=AiInteractionStatus.OK,
            started_at=t_plan, attached_files=planned_meta,
            result_summary=f"Naplánované zmeny pre {len(affected)} súborov.",
        )
        test_warnings = _detect_test_file_warnings(planned)

        # Krok 2: záloha súborov a wip_state.json + inicializácia manifestu (in_progress)
        t_apply = time.perf_counter()
        iter_dir = self._next_iter_dir()
        man_res = self._create_backup_manifest(iter_dir, parsed.delta.session, parsed.delta.round, raw_snapshot, planned)
        if man_res.is_fail:
            self._log_interaction(
                AiInteractionPhase.PATCH_APPLY, run_id=parsed.delta.session,
                round_number=parsed.delta.round, status=AiInteractionStatus.FAILED,
                started_at=t_apply, attached_files=planned_meta,
                error_code="BACKUP_ERROR", error_message=man_res.error or "Vytvorenie zálohy zlyhalo.",
            )
            return Result.fail(man_res.error or "Vytvorenie zálohy zlyhalo.", "BACKUP_ERROR")
        manifest = man_res.unwrap()
        self._rotate_backups()

        # Krok 3 a 4: postupný atomický zápis + po-zápisová AST kontrola -> inak okamžitý rollback bez testov
        write_res = self._apply_files_with_manifest(iter_dir, manifest, planned)
        ast_res = self._post_write_ast_check(planned) if write_res.is_ok else write_res
        if ast_res.is_fail:
            rb = self.rollback(iter_dir.name, reason="auto_rollback_ast_or_write")
            rb_note = "" if rb.is_ok else f" (rollback konflikt: {rb.error})"
            self._log_interaction(
                AiInteractionPhase.PATCH_APPLY, run_id=parsed.delta.session,
                round_number=parsed.delta.round, status=AiInteractionStatus.FAILED,
                started_at=t_apply, attached_files=planned_meta,
                error_code=ast_res.error_code or "POST_WRITE_AST_ERROR",
                error_message=f"{ast_res.error}{rb_note}",
            )
            return self._record_patch_failure(
                base_state,
                ast_res.error_code or "POST_WRITE_AST_ERROR",
                f"{ast_res.error}{rb_note}",
                affected_files=affected,
                session=parsed.delta.session,
                round_number=parsed.delta.round,
                iter_name=iter_dir.name,
                parsed=parsed,
            )
        self._log_interaction(
            AiInteractionPhase.PATCH_APPLY, run_id=parsed.delta.session,
            round_number=parsed.delta.round, status=AiInteractionStatus.OK,
            started_at=t_apply, attached_files=planned_meta,
            result_summary=f"Patch aplikovaný ({iter_dir.name}).",
        )

        # Krok 5: vyhodnotenie návrhov na uzatvorenie (všetky otvorené -> Úroveň C)
        proposed_tasks = _to_engine_tasks(parsed, base_state.tasks)
        validation_level = "C" if _closes_all_open_tasks(base_state, proposed_tasks) else "A"

        # Krok 6: spustenie testov/lintu (pri zlyhaní sa NEROLLBACKUJE)
        t_verify = time.perf_counter()
        tests_configured, tests_passed, exit_code, test_results, cmd_str, err_output = self._run_validation_tests(
            parsed.delta.tests, validation_level
        )
        verify_status = (
            AiInteractionStatus.SKIPPED
            if not tests_configured
            else (AiInteractionStatus.OK if tests_passed else AiInteractionStatus.FAILED)
        )
        self._log_interaction(
            AiInteractionPhase.VERIFICATION, run_id=parsed.delta.session,
            round_number=parsed.delta.round, status=verify_status,
            started_at=t_verify,
            result_summary=f"Príkaz: {cmd_str} (exit={exit_code})" if tests_configured else "Testy nie sú nakonfigurované.",
            error_code="TEST_FAILED" if (tests_configured and not tests_passed) else "",
            error_message=err_output if (tests_configured and not tests_passed) else "",
        )
        cleared_hashes = (
            self.error_log_repo.clear_resolved_hashes(pending_error_hashes)
            if tests_configured and tests_passed and self.error_log_repo is not None and pending_error_hashes
            else ()
        )

        # Krok 7: aktualizácia wip_state.json a uzavretie manifestu (committed)
        file_notes = tuple(WipFileNote(path=n.path, note=n.note) for n in parsed.delta.file_notes)
        questions = tuple(
            WipQuestion(question_id=q.id, prompt=q.question, question_type=q.question_type, options=q.options)
            for q in parsed.delta.questions
        )
        ideas = tuple(
            WipIdea(idea_id=f"idea-{parsed.delta.round}-{i}", title=it.title, description=it.description, category=it.category)
            for i, it in enumerate(parsed.delta.ideas, start=1)
        )
        outcome_res = apply_engine_round(
            base_state,
            session=parsed.delta.session,
            round_number=parsed.delta.round,
            task_updates=proposed_tasks,
            file_notes=file_notes,
            lessons=parsed.delta.lessons,
            questions=questions,
            ideas=ideas,
            need_files=parsed.delta.need_files,
            has_code_changes=bool(planned.created_files or planned.modified_files or planned.deleted_files),
            tests_configured=tests_configured,
            tests_run_count=len(test_results),
            test_exit_code=exit_code,
            verify_command=cmd_str,
            verify_error=err_output,
            summary=parsed.delta.summary,
            max_tokens=self.wip_max_tokens,
        )
        if outcome_res.is_fail:
            rb = self.rollback(iter_dir.name, reason="auto_rollback_wip_error")
            rb_note = "" if rb.is_ok else f" (rollback konflikt: {rb.error})"
            return Result.fail(
                f"{outcome_res.error or 'Aktualizácia WIP zlyhala.'}{rb_note}",
                outcome_res.error_code or "WIP_ERROR",
            )
        outcome = outcome_res.unwrap()
        if outcome.compaction_record is not None:
            comp = outcome.compaction_record
            _write_pre_compact_backup(
                self.backups_dir,
                self.wip_state_repo.state_path,
                comp.session,
                comp.round_number,
                comp.tokens_before,
                comp.tokens_after,
                comp.archived_task_ids,
            )
        next_round = max(outcome.state.current_round, parsed.delta.round) + 1
        changed_files = (*planned.created_files, *planned.modified_files, *planned.deleted_files)
        pending_repair: PendingRepair | None = None
        if tests_configured and not tests_passed:
            pending_repair = plan_pending_repair(
                error_code="TEST_FAILED",
                error_message=err_output or "Overovacie testy zlyhali.",
                affected_files=changed_files,
                previous_repair=base_state.pending_repair,
            )
        final_state = replace(outcome.state, current_round=next_round, pending_repair=pending_repair)
        save_res = self.wip_state_repo.save_state(final_state)
        if save_res.is_fail:
            rb = self.rollback(iter_dir.name, reason="auto_rollback_wip_save_error")
            rb_note = "" if rb.is_ok else f" (rollback konflikt: {rb.error})"
            return Result.fail(f"{save_res.error or 'Uloženie wip_state.json zlyhalo.'}{rb_note}", "IO_ERROR")
        manifest["transaction_status"] = "committed"
        _write_manifest_atomic(iter_dir / _MANIFEST_NAME, manifest)

        # Krok 8: zápis round_audit (a prípadne wip_compaction) do append-only history.jsonl
        audit_status = "passed" if tests_passed else ("test_failed" if tests_configured else "awaiting_test")
        self.history_repo.append_round_audit(
            session=parsed.delta.session,
            round_number=parsed.delta.round,
            status=audit_status,
            summary=parsed.delta.summary,
            files_changed=changed_files,
            test_exit_code=exit_code,
            error_text=err_output if (tests_configured and not tests_passed) else "",
            validation_level=validation_level,
            stagnation_rounds=final_state.stagnation_rounds,
        )
        if outcome.compaction_record is not None:
            comp = outcome.compaction_record
            self.history_repo.append_wip_compaction(
                session=comp.session,
                round_number=comp.round_number,
                tokens_before=comp.tokens_before,
                tokens_after=comp.tokens_after,
                archived_done_tasks=comp.archived_done_tasks,
                archived_task_ids=comp.archived_task_ids,
            )
        rep_res = self.history_repo.detect_repeated_error()
        repeated, rep_hash = (rep_res.unwrap()[0], rep_res.unwrap()[1]) if rep_res.is_ok else (False, None)
        auto_repair_needed = (pending_repair is not None) and (not repeated)

        # Krok 9: inkrementálna obnova map.txt
        if self.refresh_map_callback is not None:
            map_res = self.refresh_map_callback()
            if map_res.is_fail:
                _LOG.warning("Obnova map.txt zlyhala: %s", map_res.error)

        # Krok 10: kompilácia wip.txt
        self.wip_state_repo.save_wip_txt(compile_wip_txt(final_state))

        # Krok 11: voliteľné vygenerovanie čerstvého balíka s round + 1
        if self.pack_next_callback is not None and not repeated:
            pack_res = self.pack_next_callback(parsed.delta.session, next_round)
            if pack_res.is_fail:
                _LOG.warning("Generovanie ďalšieho balíka zlyhalo: %s", pack_res.error)

        return Result.ok(LoopResult(
            parsed=parsed,
            planned=planned,
            wip_state=final_state,
            iter_name=iter_dir.name,
            next_round=next_round,
            validation_level=validation_level,
            tests_passed=tests_passed,
            test_results=test_results,
            test_file_warnings=test_warnings,
            repeated_error_detected=repeated,
            repeated_error_hash=rep_hash,
            error_output=err_output,
            auto_repair_needed=auto_repair_needed,
            pending_repair=pending_repair,
            error_code="TEST_FAILED" if (tests_configured and not tests_passed) else "",
            cleared_error_hashes=cleared_hashes,
        ))

    def rollback(self, iter_name: str | None = None, reason: str = "manual_rollback") -> Result[tuple[str, ...]]:
        """Obnoví zdrojové súbory aj wip_state.json s kontrolou ROLLBACK_CONFLICT; history.jsonl zachová."""
        dirs = self._list_iter_dirs()
        target_dir: Path | None = None
        if iter_name is not None:
            cand = self.backups_dir / iter_name
            target_dir = cand if cand.is_dir() else None
        else:
            for cand in reversed(dirs):
                man_res = _read_manifest(cand / _MANIFEST_NAME)
                if man_res.is_ok and man_res.unwrap()["transaction_status"] in ("committed", "in_progress"):
                    target_dir = cand
                    break
        if target_dir is None:
            return Result.fail("Nie je dostupná žiadna záloha pre rollback.", "NO_BACKUP")
        man_path = target_dir / _MANIFEST_NAME
        man_res = _read_manifest(man_path)
        if man_res.is_fail:
            return Result.fail(man_res.error or "Poškodený manifest.", "CORRUPTED_MANIFEST")
        manifest = man_res.unwrap()

        conflicts: list[str] = []
        to_restore: list[dict[str, Any]] = []
        for entry in manifest["files"]:
            conflict, needs_restore = _check_entry_conflict(self.project_root, entry)
            if conflict is not None:
                conflicts.append(conflict)
            elif needs_restore:
                to_restore.append(entry)
        if conflicts:
            return Result.fail(
                "ROLLBACK_CONFLICT: zistené súbežné zmeny:\n" + "\n".join(conflicts),
                error_code="ROLLBACK_CONFLICT",
            )

        restored: list[str] = []
        files_dir = target_dir / "files"
        for entry in to_restore:
            rel = str(entry["rel_path"])
            path_res = _validate_safe_rel_path(self.project_root, rel)
            if path_res.is_fail:
                return Result.fail(path_res.error or f"Neplatná cesta v manifeste: {rel}", path_res.error_code or "INVALID_PATH")
            target = path_res.unwrap()
            try:
                if not bool(entry["existed_before"]):
                    target.unlink(missing_ok=True)
                else:
                    backup_bytes = (files_dir / str(entry["backup_file"])).read_bytes()
                    _atomic_write_bytes(target, backup_bytes)
            except OSError as exc:
                return Result.fail(f"Rollback súboru {rel} zlyhal: {exc}", "IO_ERROR")
            restored.append(rel)

        wip_backup = target_dir / _WIP_BACKUP_NAME
        try:
            if bool(manifest.get("wip_state_existed")) and wip_backup.is_file():
                _atomic_write_bytes(self.wip_state_repo.state_path, wip_backup.read_bytes())
                restored.append(".codeup/wip_state.json")
            elif "wip_state_existed" in manifest and not bool(manifest.get("wip_state_existed")):
                self.wip_state_repo.state_path.unlink(missing_ok=True)
        except OSError as exc:
            return Result.fail(f"Rollback wip_state.json zlyhal: {exc}", "IO_ERROR")
        wip_state_res = self.load_wip_engine_state()
        if wip_state_res.is_ok:
            self.wip_state_repo.save_wip_txt(compile_wip_txt(wip_state_res.unwrap()))

        manifest["transaction_status"] = "rolled_back"
        _write_manifest_atomic(man_path, manifest)
        self.history_repo.append_rollback(
            session=str(manifest.get("session", "")),
            round_number=int(manifest.get("round", 0)),
            iter_name=target_dir.name,
            restored_files=restored,
            reason=reason,
        )
        return Result.ok(tuple(restored))

    def load_wip_engine_state(self) -> Result[WipEngineState]:
        """Načíta aktuálny WipEngineState z .codeup/wip_state.json alebo vráti prázdny stav."""
        if not self.wip_state_repo.state_path.is_file():
            return Result.ok(WipEngineState())
        return self.wip_state_repo.load_state()

    def _persist_engine_state(self, state: WipEngineState) -> Result[WipEngineState]:
        save_res = self.wip_state_repo.save_state(state)
        if save_res.is_fail:
            return Result.fail(save_res.error or "Chyba uloženia wip_state.json", save_res.error_code or "IO_ERROR")
        txt_res = self.wip_state_repo.save_wip_txt(compile_wip_txt(state))
        if txt_res.is_fail:
            return Result.fail(txt_res.error or "Chyba zápisu wip.txt", txt_res.error_code or "IO_ERROR")
        return Result.ok(state)

    def add_engine_task(self, title: str, done_criteria: str = "") -> Result[WipEngineState]:
        """Pridá novú WIP úlohu do wip_state.json a prekompiluje wip.txt."""
        clean_title = title.strip()
        if not clean_title:
            return Result.fail("Názov WIP úlohy nesmie byť prázdny.", error_code="INVALID_TITLE")
        state_res = self.load_wip_engine_state()
        if state_res.is_fail:
            return state_res
        state = state_res.unwrap()
        existing_ids = {task.id for task in state.tasks}
        idx = len(state.tasks) + 1
        while f"T{idx}" in existing_ids:
            idx += 1
        new_task = WipEngineTask(
            id=f"T{idx}",
            title=clean_title,
            status=WipTaskStatus.PENDING,
            done_criteria=done_criteria.strip(),
        )
        return self._persist_engine_state(replace(state, tasks=(*state.tasks, new_task)))

    def toggle_engine_task_priority(self, task_id: str) -> Result[WipEngineState]:
        """Prepne prioritu úlohy v wip_state.json a prekompiluje wip.txt."""
        state_res = self.load_wip_engine_state()
        if state_res.is_fail:
            return state_res
        state = state_res.unwrap()
        if not any(task.id == task_id for task in state.tasks):
            return Result.fail(f"Úloha '{task_id}' nebola nájdená.", error_code="TASK_NOT_FOUND")
        updated = tuple(
            replace(
                task,
                priority=NORMAL_PRIORITY if task.priority > NORMAL_PRIORITY else HIGH_PRIORITY,
            )
            if task.id == task_id
            else task
            for task in state.tasks
        )
        return self._persist_engine_state(replace(state, tasks=updated))

    def delete_engine_task(self, task_id: str) -> Result[WipEngineState]:
        """Odstráni úlohu z wip_state.json a prekompiluje wip.txt."""
        state_res = self.load_wip_engine_state()
        if state_res.is_fail:
            return state_res
        state = state_res.unwrap()
        remaining = tuple(task for task in state.tasks if task.id != task_id)
        if len(remaining) == len(state.tasks):
            return Result.fail(f"Úloha '{task_id}' nebola nájdená.", error_code="TASK_NOT_FOUND")
        return self._persist_engine_state(replace(state, tasks=remaining))

    def manually_close_awaiting_test(self, task_id: str) -> Result[WipEngineState]:
        """Ručne uzavrie úlohu v stave awaiting_test, uloží wip_state.json a prekompiluje wip.txt."""
        state_res = self.load_wip_engine_state()
        if state_res.is_fail:
            return state_res
        closed_res = _engine_close_awaiting(state_res.unwrap(), task_id)
        if closed_res.is_fail:
            return closed_res
        return self._persist_engine_state(closed_res.unwrap())

    def apply_turn_review_decisions(
        self,
        answers: Sequence[ReviewQuestionAnswer],
        idea_decisions: Sequence[ReviewIdeaDecision],
    ) -> Result[WipEngineState]:
        """Uloží odpovede na otázky a rozhodnutia k nápadom z TurnReviewDialog do wip_state.json."""
        state_res = self.load_wip_engine_state()
        if state_res.is_fail:
            return state_res
        state = state_res.unwrap()
        ans_map = {ans.question_id: (ans.values, ans.comment.strip()) for ans in answers}
        updated_questions = []
        for q in state.questions:
            if q.question_id not in ans_map:
                updated_questions.append(q)
                continue
            vals, cmt = ans_map[q.question_id]
            parts = [", ".join(vals)] if vals else []
            if cmt:
                parts.append(cmt)
            text_ans = " | ".join(parts)
            updated_questions.append(
                replace(q, answer=text_ans, resolved=True) if text_ans else q
            )
        dec_map = {dec.idea_id: (dec.action, dec.reason.strip()) for dec in idea_decisions}
        updated_ideas = []
        extra_tasks = list(state.tasks)
        existing_ids = {t.id for t in extra_tasks}
        for idea in state.ideas:
            if idea.idea_id not in dec_map:
                updated_ideas.append(idea)
                continue
            act, reason = dec_map[idea.idea_id]
            if act == "reject":
                desc = f"{idea.description} (Zamietnuté: {reason})" if reason else idea.description
                updated_ideas.append(replace(idea, status="rejected", description=desc))
            elif act in ("approve", "priority"):
                updated_ideas.append(replace(idea, status="approved"))
                tid = f"idea-{idea.idea_id}"
                suffix = 2
                while tid in existing_ids:
                    tid = f"idea-{idea.idea_id}-{suffix}"
                    suffix += 1
                existing_ids.add(tid)
                prio = HIGH_PRIORITY if act == "priority" else NORMAL_PRIORITY
                extra_tasks.append(
                    WipEngineTask(
                        id=tid,
                        title=idea.title,
                        status=WipTaskStatus.PENDING,
                        done_criteria=reason or idea.description,
                        priority=prio,
                    )
                )
            else:
                updated_ideas.append(idea)
        next_state = replace(
            state,
            tasks=tuple(extra_tasks),
            questions=tuple(updated_questions),
            ideas=tuple(updated_ideas),
        )
        return self._persist_engine_state(next_state)
