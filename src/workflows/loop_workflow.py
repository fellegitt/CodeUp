from __future__ import annotations
#FP: [V3|wf:C] | 11-krokový transakčný LoopWorkflow so zálohou iter_{N}, AST rollbackom, ROLLBACK_CONFLICT a history.jsonl.
# SLOC-EXCEPTION: loop_orchestrator
#FD: id=wf.loop | triggers=execute_round,rollback,check_startup_transaction,prepare_next_round | inputs=raw_response | outputs=Result[LoopResult]

import ast
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
import logging
from pathlib import Path
import shutil
import time
from typing import Any
from uuid import uuid4

from src.domain.constants import WIP_MAX_TOKENS
from src.domain.enums import AiInteractionPhase, AiInteractionStatus, WipTaskStatus
from src.domain.models_patch import AttachedFileMeta, ParsedBlockResponse, TestResult
from src.domain.models_wip import (
    ReviewIdeaDecision,
    ReviewQuestionAnswer,
    WipEngineState,
)
from src.domain.result import Result
from src.repositories.ai_interaction_repo import log_ai_interaction
from src.repositories.error_log_repo import ErrorLogRepository
from src.repositories.fs_atomic import atomic_write_bytes, sha256_bytes
from src.repositories.history_repo import HistoryRepository
from src.repositories.wip_repo import WipStateRepository
from src.services.block_parser import parse_block_response
from src.services.patch_planner import PlannedPatch, encode_with_single_bom, plan_patch_bytes
from src.services.repair_planner import plan_pending_repair
from src.services.wip_compiler import compile_wip_txt
from src.services.wip_state_engine import apply_engine_round
from src.workflows.loop_manifest import (
    BACKUPS_DIR,
    MANIFEST_NAME,
    MAX_BACKUP_ITERS,
    PYTHON_SUFFIXES,
    WIP_BACKUP_NAME,
    LoopResult,
    StartupTransactionStatus,
    apply_files_with_manifest,
    build_manifest_entry,
    check_entry_conflict,
    closes_all_open_tasks,
    detect_test_file_warnings,
    read_manifest,
    restore_manifest_entries,
    to_engine_tasks,
    validate_safe_rel_path,
    write_manifest_atomic,
    write_pre_compact_backup,
)
from src.workflows.loop_wip_ops import (
    add_task_to_state,
    apply_turn_review_to_state,
    clear_done_tasks_from_state,
    close_awaiting_task_in_state,
    delete_task_from_state,
    extract_delta_wip_items,
    toggle_task_priority_in_state,
    update_task_in_state,
)
from src.workflows.protocols import AiInteractionRepoProtocol, CommandRunnerProtocol

_LOG = logging.getLogger(__name__)
__all__ = ["LoopResult", "LoopWorkflow", "StartupTransactionStatus"]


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

    def _log(
        self, phase: AiInteractionPhase, *, run_id: str, round_no: int, status: AiInteractionStatus,
        started: float, attached: tuple[AttachedFileMeta, ...] = (), resp: str = "",
        summary: str = "", err_code: str = "", err_msg: str = "",
    ) -> None:
        log_ai_interaction(
            self.interaction_repo, phase=phase, run_id=run_id, round_number=round_no, status=status,
            duration_ms=(time.perf_counter() - started) * 1000.0, attached_files=attached,
            response_text=resp, result_summary=summary, error_code=err_code, error_message=err_msg, logger=_LOG,
        )

    @property
    def backups_dir(self) -> Path:
        return self.project_root / BACKUPS_DIR

    def _load_engine_state(self) -> Result[WipEngineState]:
        loaded = self.wip_state_repo.load_state()
        if loaded.is_ok:
            return loaded
        if loaded.error_code in ("NOT_FOUND", "FILE_NOT_FOUND"):
            return Result.ok(WipEngineState(active_session=uuid4().hex[:8], current_round=1))
        return loaded

    def prepare_next_round(self, is_repair: bool = False) -> Result[tuple[str, int]]:
        state_res = self._load_engine_state()
        if state_res.is_fail:
            return Result.fail(state_res.error or "Chyba čítania wip_state.json.", state_res.error_code or "WIP_ERROR")
        st = state_res.unwrap()
        session, base_r = st.active_session or uuid4().hex[:8], max(1, st.current_round)
        next_r = base_r + 1 if (f"{session}:{base_r}" in st.applied_rounds or is_repair) else base_r
        save_res = self.wip_state_repo.save_state(replace(st, active_session=session, current_round=next_r))
        return Result.ok((session, next_r)) if save_res.is_ok else Result.fail(save_res.error or "Chyba uloženia.", "IO_ERROR")

    def _list_iter_dirs(self) -> list[Path]:
        if not self.backups_dir.is_dir():
            return []
        return sorted(
            (p for p in self.backups_dir.iterdir() if p.is_dir() and p.name.startswith("iter_")),
            key=lambda p: int(p.name.split("_", 1)[1]) if p.name.split("_", 1)[1].isdigit() else -1,
        )

    def _next_iter_dir(self) -> Path:
        dirs = self._list_iter_dirs()
        last = int(dirs[-1].name.split("_", 1)[1]) if dirs and dirs[-1].name.split("_", 1)[1].isdigit() else 0
        return self.backups_dir / f"iter_{last + 1}"

    def backup_count(self) -> int:
        return sum(
            1 for d in self._list_iter_dirs()
            if (mr := read_manifest(d / MANIFEST_NAME)).is_ok and mr.unwrap()["transaction_status"] in ("committed", "in_progress")
        )

    def check_startup_transaction(self) -> Result[StartupTransactionStatus]:
        for d in reversed(self._list_iter_dirs()):
            man_path = d / MANIFEST_NAME
            if not man_path.is_file():
                return Result.ok(StartupTransactionStatus(True, d.name, "corrupted", f"Poškodená záloha {d.name}: chýba manifest.json."))
            mr = read_manifest(man_path)
            if mr.is_fail:
                return Result.ok(StartupTransactionStatus(True, d.name, "corrupted", f"Poškodený manifest v {d.name}: {mr.error}."))
            if mr.unwrap()["transaction_status"] == "in_progress":
                return Result.ok(StartupTransactionStatus(True, d.name, "in_progress", f"Detekovaná neukončená transakcia {d.name} (in_progress)."))
        return Result.ok(StartupTransactionStatus(False))

    def _read_raw_snapshot(self, rel_paths: Sequence[str]) -> Result[dict[str, bytes]]:
        snap: dict[str, bytes] = {}
        for rel in rel_paths:
            pr = validate_safe_rel_path(self.project_root, rel)
            if pr.is_fail:
                return Result.fail(pr.error or f"Neplatná cesta: {rel}", pr.error_code or "INVALID_PATH")
            try:
                if pr.unwrap().is_file():
                    snap[rel] = pr.unwrap().read_bytes()
            except OSError as exc:
                return Result.fail(f"Chyba čítania {rel}: {exc}", "IO_ERROR")
        return Result.ok(snap)

    def _create_backup_manifest(
        self, iter_dir: Path, session: str, round_no: int, raw_snap: Mapping[str, bytes], planned: PlannedPatch
    ) -> Result[dict[str, Any]]:
        files_dir = iter_dir / "files"
        files_dir.mkdir(parents=True, exist_ok=True)
        changed = (*planned.created_files, *planned.modified_files, *planned.deleted_files)
        entries = [build_manifest_entry(rel, files_dir, raw_snap, planned) for rel in changed]
        wip_existed = self.wip_state_repo.state_path.is_file()
        wip_pre = None
        if wip_existed:
            wb = self.wip_state_repo.state_path.read_bytes()
            wip_pre = sha256_bytes(wb)
            atomic_write_bytes(iter_dir / WIP_BACKUP_NAME, wb)
        manifest = {
            "transaction_status": "in_progress", "session": session, "round": round_no,
            "wip_state_existed": wip_existed, "wip_state_pre_hash": wip_pre, "files": entries,
        }
        wr = write_manifest_atomic(iter_dir / MANIFEST_NAME, manifest)
        return Result.ok(manifest) if wr.is_ok else Result.fail(wr.error or "Chyba zápisu manifestu.", "MANIFEST_IO_ERROR")

    def _post_write_ast_check(self, planned: PlannedPatch) -> Result[None]:
        for rel in (*planned.created_files, *planned.modified_files):
            if not rel.lower().endswith(PYTHON_SUFFIXES):
                continue
            try:
                ast.parse((self.project_root / rel).read_text(encoding="utf-8-sig"), filename=rel)
            except (OSError, SyntaxError, UnicodeDecodeError) as exc:
                return Result.fail(f"Po-zápisová AST kontrola zlyhala v {rel}: {exc}", "POST_WRITE_AST_ERROR")
        return Result.ok(None)

    def _run_validation_tests(
        self, test_targets: Sequence[str], validation_level: str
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
            return True, False, failing[0].exit_code, results, cmd_str, "\n".join(r.stderr or r.stdout for r in failing if r.stderr or r.stdout)
        return True, True, 0, results, cmd_str, ""

    def _record_patch_failure(
        self, base: WipEngineState, err_code: str, err_msg: str, affected: Sequence[str] = (), *,
        session: str = "", round_no: int | None = None, iter_name: str = "", parsed: ParsedBlockResponse | None = None,
    ) -> Result[LoopResult]:
        repair = plan_pending_repair(err_code, err_msg, affected_files=affected, previous_repair=base.pending_repair)
        eff_sess = session or base.active_session or uuid4().hex[:8]
        eff_r = round_no if round_no is not None else max(1, base.current_round)
        next_r = max(base.current_round, eff_r) + 1
        note = f"Kolo {eff_r}: {repair.error_code} — {repair.error_message[:100]}"
        updated_tasks = tuple(
            replace(t, note=note) if t.status == WipTaskStatus.IN_PROGRESS else t
            for t in base.tasks
        )
        upd = replace(base, active_session=eff_sess, current_round=next_r, tasks=updated_tasks, pending_repair=repair)
        if (sr := self.wip_state_repo.save_state(upd)).is_fail:
            return Result.fail(sr.error or "Uloženie wip_state.json zlyhalo.", "IO_ERROR")
        self.wip_state_repo.save_wip_txt(compile_wip_txt(upd))
        self.history_repo.append_round_audit(
            session=eff_sess, round_number=eff_r, status="patch_failed",
            summary=f"Chyba patchu ({repair.error_code}): {repair.error_message[:120]}",
            files_changed=repair.affected_files, test_exit_code=1,
            error_text=f"{repair.error_code}: {repair.error_message}", validation_level="A", stagnation_rounds=upd.stagnation_rounds,
        )
        rep = self.history_repo.detect_repeated_error()
        repeated, rep_hash = (rep.unwrap()[0], rep.unwrap()[1]) if rep.is_ok else (False, None)
        return Result.ok(LoopResult(
            parsed, None, upd, iter_name, next_r, "A", False, repeated_error_detected=repeated,
            repeated_error_hash=rep_hash, error_output=repair.error_message,
            auto_repair_needed=not repeated, pending_repair=repair, error_code=repair.error_code,
        ))

    def _parse_plan_apply(
        self, base: WipEngineState, raw_response: str
    ) -> Result[tuple[ParsedBlockResponse, PlannedPatch, Path, dict[str, Any]] | LoopResult]:
        # FUNCTION-EXCEPTION: parse_plan_apply_pipeline
        t0 = time.perf_counter()
        pr = parse_block_response(raw_response, expected_session=base.active_session or None, applied_rounds=())
        if pr.is_fail:
            self._log(AiInteractionPhase.BLOCK_PARSE, run_id=base.active_session, round_no=max(0, base.current_round), status=AiInteractionStatus.FAILED, started=t0, err_code=pr.error_code or "INVALID_BLOCK", err_msg=pr.error or "Neplatná bloková odpoveď.")
            fr = self._record_patch_failure(base, pr.error_code or "INVALID_BLOCK", pr.error or "Neplatná bloková odpoveď.")
            return Result.ok(fr.unwrap()) if fr.is_ok else Result.fail(fr.error or "Chyba.", fr.error_code or "IO_ERROR")
        parsed = pr.unwrap()
        rk = f"{parsed.delta.session}:{parsed.delta.round}"
        if rk in base.applied_rounds:
            self._log(AiInteractionPhase.BLOCK_PARSE, run_id=parsed.delta.session, round_no=parsed.delta.round, status=AiInteractionStatus.FAILED, started=t0, err_code="DUPLICATE_ROUND", err_msg=f"Duplicitné kolo {rk}.")
            return Result.fail(f"Odpoveď pre {rk} už bola aplikovaná (ochrana proti duplicite).", error_code="DUPLICATE_ROUND")
        self._log(AiInteractionPhase.BLOCK_PARSE, run_id=parsed.delta.session, round_no=parsed.delta.round, status=AiInteractionStatus.OK, started=t0, summary=f"Parsovaných {len(parsed.operations)} operácií.")

        t1, affected = time.perf_counter(), tuple(dict.fromkeys(op.rel_path for op in parsed.operations))
        snap_res = self._read_raw_snapshot(affected)
        plan_res = plan_patch_bytes(parsed.operations, snap_res.unwrap(), project_root=self.project_root) if snap_res.is_ok else snap_res
        if plan_res.is_fail:
            ec, em = plan_res.error_code or "PATCH_ERROR", plan_res.error or "Validácia patchu zlyhala."
            self._log(AiInteractionPhase.PATCH_PLAN, run_id=parsed.delta.session, round_no=parsed.delta.round, status=AiInteractionStatus.FAILED, started=t1, err_code=ec, err_msg=em)
            fr = self._record_patch_failure(base, ec, em, affected, session=parsed.delta.session, round_no=parsed.delta.round, parsed=parsed)
            return Result.ok(fr.unwrap()) if fr.is_ok else Result.fail(fr.error or "Chyba.", fr.error_code or "IO_ERROR")
        raw_snap, planned = snap_res.unwrap(), plan_res.unwrap()
        meta = tuple(AttachedFileMeta(rel_path=r, size_bytes=len(raw_snap.get(r, b""))) for r in affected)
        self._log(AiInteractionPhase.PATCH_PLAN, run_id=parsed.delta.session, round_no=parsed.delta.round, status=AiInteractionStatus.OK, started=t1, attached=meta, summary=f"Naplánované zmeny pre {len(affected)} súborov.")

        t2, iter_dir = time.perf_counter(), self._next_iter_dir()
        mr = self._create_backup_manifest(iter_dir, parsed.delta.session, parsed.delta.round, raw_snap, planned)
        if mr.is_fail:
            self._log(AiInteractionPhase.PATCH_APPLY, run_id=parsed.delta.session, round_no=parsed.delta.round, status=AiInteractionStatus.FAILED, started=t2, attached=meta, err_code="BACKUP_ERROR", err_msg=mr.error or "Záloha zlyhala.")
            return Result.fail(mr.error or "Vytvorenie zálohy zlyhalo.", "BACKUP_ERROR")
        manifest = mr.unwrap()
        dirs = self._list_iter_dirs()
        while len(dirs) > MAX_BACKUP_ITERS:
            shutil.rmtree(dirs.pop(0), ignore_errors=True)
        wr = apply_files_with_manifest(self.project_root, iter_dir, manifest, planned, encode_with_single_bom)
        ar = self._post_write_ast_check(planned) if wr.is_ok else wr
        if ar.is_fail:
            rb = self.rollback(iter_dir.name, reason="auto_rollback_ast_or_write")
            msg = f"{ar.error}{'' if rb.is_ok else f' (rollback konflikt: {rb.error})'}"
            self._log(AiInteractionPhase.PATCH_APPLY, run_id=parsed.delta.session, round_no=parsed.delta.round, status=AiInteractionStatus.FAILED, started=t2, attached=meta, err_code=ar.error_code or "POST_WRITE_AST_ERROR", err_msg=msg)
            fr = self._record_patch_failure(base, ar.error_code or "POST_WRITE_AST_ERROR", msg, affected, session=parsed.delta.session, round_no=parsed.delta.round, iter_name=iter_dir.name, parsed=parsed)
            return Result.ok(fr.unwrap()) if fr.is_ok else Result.fail(fr.error or "Chyba.", fr.error_code or "IO_ERROR")
        self._log(AiInteractionPhase.PATCH_APPLY, run_id=parsed.delta.session, round_no=parsed.delta.round, status=AiInteractionStatus.OK, started=t2, attached=meta, summary=f"Patch aplikovaný ({iter_dir.name}).")
        return Result.ok((parsed, planned, iter_dir, manifest))

    def _finalize_commit_side_effects(
        self,
        parsed: ParsedBlockResponse,
        iter_dir: Path,
        manifest: dict[str, Any],
        final_st: WipEngineState,
        outcome: Any,
        changed: tuple[str, ...],
        tests_cfg: bool,
        tests_ok: bool,
        exit_code: int,
        err_out: str,
        val_lvl: str,
        next_r: int,
    ) -> tuple[bool, str | None]:
        manifest["transaction_status"] = "committed"
        write_manifest_atomic(iter_dir / MANIFEST_NAME, manifest)
        self.history_repo.append_round_audit(
            session=parsed.delta.session, round_number=parsed.delta.round,
            status="passed" if tests_ok else ("test_failed" if tests_cfg else "awaiting_test"),
            summary=parsed.delta.summary, files_changed=changed, test_exit_code=exit_code,
            error_text=err_out if (tests_cfg and not tests_ok) else "",
            validation_level=val_lvl, stagnation_rounds=final_st.stagnation_rounds,
        )
        if outcome.compaction_record is not None:
            c = outcome.compaction_record
            self.history_repo.append_wip_compaction(
                session=c.session, round_number=c.round_number, tokens_before=c.tokens_before,
                tokens_after=c.tokens_after, archived_done_tasks=c.archived_done_tasks, archived_task_ids=c.archived_task_ids,
            )
        rep = self.history_repo.detect_repeated_error()
        repeated, rep_hash = (rep.unwrap()[0], rep.unwrap()[1]) if rep.is_ok else (False, None)
        if self.refresh_map_callback is not None and (mr := self.refresh_map_callback()).is_fail:
            _LOG.warning("Obnova map.txt zlyhala: %s", mr.error)
        self.wip_state_repo.save_wip_txt(compile_wip_txt(final_st))
        if self.pack_next_callback is not None and not repeated and (pr := self.pack_next_callback(parsed.delta.session, next_r)).is_fail:
            _LOG.warning("Generovanie ďalšieho balíka zlyhalo: %s", pr.error)
        return repeated, rep_hash

    def _verify_and_commit(
        self, base: WipEngineState, parsed: ParsedBlockResponse, planned: PlannedPatch,
        iter_dir: Path, manifest: dict[str, Any], pending_err_hashes: tuple[str, ...],
    ) -> Result[LoopResult]:
        # FUNCTION-EXCEPTION: verify_and_commit_tx
        proposed = to_engine_tasks(parsed, base.tasks)
        changed = (*planned.created_files, *planned.modified_files, *planned.deleted_files)
        if not proposed and changed:
            proposed = tuple(
                replace(t, status=WipTaskStatus.DONE, files=tuple(dict.fromkeys((*t.files, *changed))), note=parsed.delta.summary[:140])
                for t in base.tasks
                if t.status == WipTaskStatus.IN_PROGRESS
            )
        val_lvl, t_v = ("C" if closes_all_open_tasks(base, proposed) else "A"), time.perf_counter()
        if not changed and parsed.delta.need_files:
            tests_cfg, tests_ok, exit_code, test_res, cmd_str, err_out = False, True, 0, (), "", ""
            v_status, v_summary = AiInteractionStatus.SKIPPED, f"Požiadavka na súbory (need_files={len(parsed.delta.need_files)}) bez úprav kódu — testy preskočené."
        else:
            tests_cfg, tests_ok, exit_code, test_res, cmd_str, err_out = self._run_validation_tests(parsed.delta.tests, val_lvl)
            v_status = AiInteractionStatus.SKIPPED if not tests_cfg else (AiInteractionStatus.OK if tests_ok else AiInteractionStatus.FAILED)
            v_summary = f"Príkaz: {cmd_str} (exit={exit_code})" if tests_cfg else "Testy nie sú nakonfigurované."
        self._log(
            AiInteractionPhase.VERIFICATION, run_id=parsed.delta.session, round_no=parsed.delta.round, status=v_status,
            started=t_v, summary=v_summary,
            err_code="TEST_FAILED" if (tests_cfg and not tests_ok) else "", err_msg=err_out if (tests_cfg and not tests_ok) else "",
        )
        cleared = self.error_log_repo.clear_resolved_hashes(pending_err_hashes) if (tests_cfg and tests_ok and self.error_log_repo and pending_err_hashes) else ()
        notes, qs, ideas = extract_delta_wip_items(parsed.delta)
        out_res = apply_engine_round(base, parsed.delta.session, parsed.delta.round, proposed, notes, parsed.delta.lessons, qs, ideas, parsed.delta.need_files, bool(changed), tests_cfg, len(test_res), exit_code, cmd_str, err_out, parsed.delta.summary, self.wip_max_tokens)
        if out_res.is_fail:
            rb = self.rollback(iter_dir.name, reason="auto_rollback_wip_error")
            return Result.fail(f"{out_res.error or 'WIP chyba.'}{'' if rb.is_ok else f' ({rb.error})'}", out_res.error_code or "WIP_ERROR")
        outcome = out_res.unwrap()
        if (c := outcome.compaction_record) is not None:
            write_pre_compact_backup(self.backups_dir, self.wip_state_repo.state_path, c.session, c.round_number, c.tokens_before, c.tokens_after, c.archived_task_ids)
        next_r = max(outcome.state.current_round, parsed.delta.round) + 1
        extra_files = outcome.state.pending_repair.affected_files if outcome.state.pending_repair else ()
        repair = plan_pending_repair("TEST_FAILED", err_out or "Overovacie testy zlyhali.", affected_files=tuple(dict.fromkeys((*changed, *extra_files))), previous_repair=base.pending_repair) if (tests_cfg and not tests_ok) else None
        open_tasks = tuple(t for t in outcome.state.tasks if t.status != WipTaskStatus.DONE)
        final_st = replace(outcome.state, current_round=next_r, tasks=open_tasks, pending_repair=repair)
        if (sr := self.wip_state_repo.save_state(final_st)).is_fail:
            rb = self.rollback(iter_dir.name, reason="auto_rollback_wip_save_error")
            return Result.fail(f"{sr.error or 'Uloženie WIP zlyhalo.'}{'' if rb.is_ok else f' ({rb.error})'}", "IO_ERROR")
        repeated, rep_hash = self._finalize_commit_side_effects(parsed, iter_dir, manifest, final_st, outcome, changed, tests_cfg, tests_ok, exit_code, err_out, val_lvl, next_r)
        return Result.ok(LoopResult(parsed, planned, final_st, iter_dir.name, next_r, val_lvl, tests_ok, test_res, detect_test_file_warnings(planned), repeated, rep_hash, err_out, (repair is not None) and (not repeated), repair, "TEST_FAILED" if (tests_cfg and not tests_ok) else "", cleared))

    def execute_round(self, raw_response: str) -> Result[LoopResult]:
        """Vykoná kompletnú 11-krokovú pracovnú transakciu."""
        pending_hashes = self.error_log_repo.snapshot_hashes() if self.error_log_repo is not None else ()
        t0 = time.perf_counter()
        st_res = self._load_engine_state()
        if st_res.is_fail:
            self._log(AiInteractionPhase.ERROR, run_id="", round_no=0, status=AiInteractionStatus.FAILED, started=t0, err_code=st_res.error_code or "WIP_ERROR", err_msg=st_res.error or "Chyba čítania wip_state.json.")
            return Result.fail(st_res.error or "Chyba čítania wip_state.json.", st_res.error_code or "WIP_ERROR")
        base = st_res.unwrap()
        self._log(AiInteractionPhase.RESPONSE_RECEIVE, run_id=base.active_session, round_no=max(0, base.current_round), status=AiInteractionStatus.OK, started=t0, resp=raw_response, summary=f"Prijatá odpoveď ({len(raw_response)} znakov).")
        step = self._parse_plan_apply(base, raw_response)
        if step.is_fail:
            return Result.fail(step.error or "Spracovanie odpovede zlyhalo.", step.error_code or "PATCH_ERROR")
        val = step.unwrap()
        if isinstance(val, LoopResult):
            return Result.ok(val)
        return self._verify_and_commit(base, *val, pending_hashes)

    def _restore_wip_backup(self, manifest: dict[str, Any], target_dir: Path, restored: list[str]) -> Result[None]:
        wip_bak = target_dir / WIP_BACKUP_NAME
        try:
            if bool(manifest.get("wip_state_existed")) and wip_bak.is_file():
                atomic_write_bytes(self.wip_state_repo.state_path, wip_bak.read_bytes())
                restored.append(".codeup/wip_state.json")
            elif "wip_state_existed" in manifest and not bool(manifest.get("wip_state_existed")):
                self.wip_state_repo.state_path.unlink(missing_ok=True)
        except OSError as exc:
            return Result.fail(f"Rollback wip_state.json zlyhal: {exc}", "IO_ERROR")
        if (ws := self.load_wip_engine_state()).is_ok:
            self.wip_state_repo.save_wip_txt(compile_wip_txt(ws.unwrap()))
        return Result.ok(None)

    def rollback(self, iter_name: str | None = None, reason: str = "manual_rollback") -> Result[tuple[str, ...]]:
        """Obnoví zdrojové súbory aj wip_state.json s kontrolou ROLLBACK_CONFLICT; history.jsonl zachová."""
        target_dir = (self.backups_dir / iter_name if (self.backups_dir / iter_name).is_dir() else None) if iter_name else next(
            (c for c in reversed(self._list_iter_dirs()) if (r := read_manifest(c / MANIFEST_NAME)).is_ok and r.unwrap()["transaction_status"] in ("committed", "in_progress")), None
        )
        if target_dir is None:
            return Result.fail("Nie je dostupná žiadna záloha pre rollback.", "NO_BACKUP")
        man_path = target_dir / MANIFEST_NAME
        man_res = read_manifest(man_path)
        if man_res.is_fail:
            return Result.fail(man_res.error or "Poškodený manifest.", "CORRUPTED_MANIFEST")
        manifest = man_res.unwrap()
        conflicts, to_restore = [], []
        for entry in manifest["files"]:
            c, need = check_entry_conflict(self.project_root, entry)
            if c is not None:
                conflicts.append(c)
            elif need:
                to_restore.append(entry)
        if conflicts:
            return Result.fail("ROLLBACK_CONFLICT: zistené súbežné zmeny:\n" + "\n".join(conflicts), error_code="ROLLBACK_CONFLICT")
        rr = restore_manifest_entries(self.project_root, target_dir, to_restore)
        if rr.is_fail:
            return Result.fail(rr.error or "Rollback súborov zlyhal.", rr.error_code or "IO_ERROR")
        restored = rr.unwrap()
        if (wr := self._restore_wip_backup(manifest, target_dir, restored)).is_fail:
            return Result.fail(wr.error or "Rollback wip_state.json zlyhal.", "IO_ERROR")
        manifest["transaction_status"] = "rolled_back"
        write_manifest_atomic(man_path, manifest)
        self.history_repo.append_rollback(
            session=str(manifest.get("session", "")), round_number=int(manifest.get("round", 0)),
            iter_name=target_dir.name, restored_files=restored, reason=reason,
        )
        return Result.ok(tuple(restored))

    def load_wip_engine_state(self) -> Result[WipEngineState]:
        return self.wip_state_repo.load_state() if self.wip_state_repo.state_path.is_file() else Result.ok(WipEngineState())

    def _persist_engine_state(self, state: WipEngineState) -> Result[WipEngineState]:
        # Dokončené úlohy (done) sa z WIP odstraňujú automaticky
        pruned = replace(state, tasks=tuple(t for t in state.tasks if t.status != WipTaskStatus.DONE))
        if (sr := self.wip_state_repo.save_state(pruned)).is_fail:
            return Result.fail(sr.error or "Chyba uloženia wip_state.json", sr.error_code or "IO_ERROR")
        if (tr := self.wip_state_repo.save_wip_txt(compile_wip_txt(pruned))).is_fail:
            return Result.fail(tr.error or "Chyba zápisu wip.txt", tr.error_code or "IO_ERROR")
        return Result.ok(pruned)

    def _mutate_wip(self, fn: Callable[[WipEngineState], Result[WipEngineState]]) -> Result[WipEngineState]:
        sr = self.load_wip_engine_state()
        if sr.is_fail:
            return sr
        nr = fn(sr.unwrap())
        return self._persist_engine_state(nr.unwrap()) if nr.is_ok else nr

    def add_engine_task(self, title: str, done_criteria: str = "", note: str = "", priority: bool = False) -> Result[WipEngineState]:
        return self._mutate_wip(lambda s: add_task_to_state(s, title, done_criteria, note, priority))

    def update_engine_task(self, task_id: str, title: str, done_criteria: str = "", note: str = "", priority: bool = False) -> Result[WipEngineState]:
        return self._mutate_wip(lambda s: update_task_in_state(s, task_id, title, done_criteria, note, priority))

    def toggle_engine_task_priority(self, task_id: str) -> Result[WipEngineState]:
        return self._mutate_wip(lambda s: toggle_task_priority_in_state(s, task_id))

    def delete_engine_task(self, task_id: str) -> Result[WipEngineState]:
        return self._mutate_wip(lambda s: delete_task_from_state(s, task_id))

    def clear_done_engine_tasks(self) -> Result[WipEngineState]:
        return self._mutate_wip(clear_done_tasks_from_state)

    def manually_close_awaiting_test(self, task_id: str) -> Result[WipEngineState]:
        return self._mutate_wip(lambda s: close_awaiting_task_in_state(s, task_id))

    def apply_turn_review_decisions(
        self, answers: Sequence[ReviewQuestionAnswer], idea_decisions: Sequence[ReviewIdeaDecision]
    ) -> Result[WipEngineState]:
        return self._mutate_wip(lambda s: Result.ok(apply_turn_review_to_state(s, answers, idea_decisions)))
