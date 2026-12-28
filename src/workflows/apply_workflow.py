from __future__ import annotations
#FP: [V3|wf:C] | Orchestrátor aplikácie AI odpovede (validácia, undo snapshot, atomický zápis, WIP, TL;DR) a Undo.
#FD: id=wf.apply | triggers=apply_response,undo | inputs=raw_response | outputs=Result[ApplyResult],Result[tuple[str,...]]

import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Protocol


class _CancelTokenProtocol(Protocol):
    @property
    def is_cancelled(self) -> bool: ...

from src.domain.enums import WipStatus
from src.domain.models_wip import PRIORITY_PREFIX, WipState, WipTask, is_high_priority
from src.domain.result import Result
from src.services.patch_planner import PlannedPatch, plan_patch
from src.services.response_parser import ParsedAiResponse, parse_ai_response
from src.services.wip_state_engine import apply_improvement_proposals
from src.workflows.project_workflow import regenerate_map_and_overview
from src.workflows.protocols import ConfigRepoProtocol, MapRepoProtocol, ProjectFsRepoProtocol, WipRepoProtocol

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ApplyResult:
    """Výsledok úspešnej aplikácie AI odpovede do projektu."""

    parsed: ParsedAiResponse
    planned: PlannedPatch
    wip_state: WipState
    test_targets: tuple[str, ...]
    need_files: tuple[str, ...]


def _merge_wip_updates(existing_tasks: tuple[WipTask, ...], updates: Sequence[WipTask]) -> tuple[WipTask, ...]:
    task_map: dict[str, WipTask] = {t.task_id: t for t in existing_tasks}
    order: list[str] = [t.task_id for t in existing_tasks]
    for upd in updates:
        existing = task_map.get(upd.task_id)
        if existing is not None and existing.status == WipStatus.DONE:
            continue
        safe_status = WipStatus.AWAITING_TEST if upd.status == WipStatus.DONE else upd.status
        priority = max(existing.priority, upd.priority) if existing is not None else upd.priority
        title = upd.title
        if existing is not None and is_high_priority(existing) and not title.startswith(PRIORITY_PREFIX):
            title = f"{PRIORITY_PREFIX} {title}"
        safe_task = replace(upd, status=safe_status, priority=priority, title=title)
        if upd.task_id not in task_map:
            order.append(upd.task_id)
        task_map[upd.task_id] = safe_task
    return tuple(task_map[tid] for tid in order)


@dataclass(frozen=True, slots=True)
class ApplyWorkflow:
    """Workflow pre bezpečnú aplikáciu AI patchu, WIP aktualizácií a akciu Undo."""

    project_root: Path
    config_repo: ConfigRepoProtocol
    map_repo: MapRepoProtocol
    wip_repo: WipRepoProtocol
    fs_repo: ProjectFsRepoProtocol

    def _prepare_patch(self, raw_response: str) -> Result[tuple[ParsedAiResponse, PlannedPatch, tuple[str, ...]]]:
        parsed_res = parse_ai_response(raw_response)
        if parsed_res.is_fail:
            return Result.fail(parsed_res.error or "Neplatná AI odpoveď.", parsed_res.error_code or "PARSE_ERROR")
        parsed = parsed_res.unwrap()
        affected = tuple(dict.fromkeys(op.rel_path for op in parsed.edits))
        snap_res = self._read_snapshot(affected)
        if snap_res.is_fail:
            return Result.fail(snap_res.error or "Chyba čítania súborov.", snap_res.error_code or "IO_ERROR")
        plan_res = plan_patch(parsed.edits, snap_res.unwrap(), project_root=self.project_root)
        if plan_res.is_fail:
            return Result.fail(plan_res.error or "Validácia patchu zlyhala.", plan_res.error_code or "PATCH_ERROR")
        return Result.ok((parsed, plan_res.unwrap(), affected))

    def apply_response(self, raw_response: str, cancel_token: _CancelTokenProtocol | None = None) -> Result[ApplyResult]:
        """Sparsuje AI odpoveď, zvaliduje patch v pamäti, uloží undo a zapíše zmeny."""
        prep_res = self._prepare_patch(raw_response)
        if prep_res.is_fail:
            return Result.fail(prep_res.error or "Príprava patchu zlyhala.", prep_res.error_code or "PATCH_ERROR")
        parsed, planned, affected = prep_res.unwrap()
        if cancel_token is not None and cancel_token.is_cancelled:
            return Result.fail("Aplikácia patchu bola zrušená pred zápisom na disk.", error_code="CANCELLED")
        undo_res = self.fs_repo.create_undo_snapshot(affected)
        if undo_res.is_fail:
            return Result.fail(undo_res.error or "Záloha undo zlyhala.", undo_res.error_code or "UNDO_ERROR")
        if cancel_token is not None and cancel_token.is_cancelled:
            return Result.fail("Aplikácia patchu bola zrušená pred zápisom na disk.", error_code="CANCELLED")
        write_res = self._write_planned_changes(planned)
        if write_res.is_fail:
            rb = self.fs_repo.restore_undo_snapshot(undo_res.unwrap())
            if rb.is_fail:
                _LOG.error("Automatický rollback po zlyhaní zápisu zlyhal: %s", rb.error)
            return Result.fail(f"{write_res.error or 'Zápis zmien zlyhal.'} (vykonaný automatický rollback)", write_res.error_code or "IO_ERROR")
        wip_res = self._apply_wip_and_metadata(parsed)
        if wip_res.is_fail:
            return Result.fail(wip_res.error or "Aktualizácia WIP zlyhala.", wip_res.error_code or "WIP_ERROR")
        if parsed.overview_tldr:
            self._update_overview_tldr(parsed.overview_tldr)
        return Result.ok(ApplyResult(parsed, planned, wip_res.unwrap(), parsed.test_targets, parsed.need_files))

    def process_clipboard_payload(self, clipboard_text: str) -> Result[ApplyResult]:
        """Automaticky spracuje prijatý JSON/kód zo schránky podľa kontraktu a uloží zmeny do WIP."""
        if not isinstance(clipboard_text, str) or not clipboard_text.strip():
            return Result.fail("Obsah schránky je prázdny.", error_code="EMPTY_CLIPBOARD")
        return self.apply_response(clipboard_text)

    def undo(self) -> Result[tuple[str, ...]]:
        """Obnoví pôvodný stav súborov z posledného undo snapshotu."""
        return self.fs_repo.restore_undo_snapshot()

    def undo_count(self) -> int:
        """Vráti aktuálny počet dostupných Undo snapshotov projektu."""
        return self.fs_repo.count_undo_snapshots()

    def _read_snapshot(self, rel_paths: tuple[str, ...]) -> Result[dict[str, str]]:
        snapshot: dict[str, str] = {}
        for rel_path in rel_paths:
            res = self.fs_repo.read_file(rel_path)
            if res.is_ok:
                snapshot[rel_path] = res.unwrap()
            elif res.error_code not in ("NOT_FOUND", "FILE_NOT_FOUND"):
                return Result.fail(res.error or f"Chyba čítania {rel_path}.", res.error_code or "IO_ERROR")
        return Result.ok(snapshot)

    def _write_planned_changes(self, planned: PlannedPatch) -> Result[None]:
        for rel_path in (*planned.created_files, *planned.modified_files):
            res = self.fs_repo.write_file(rel_path, planned.files[rel_path])
            if res.is_fail:
                return Result.fail(res.error or f"Chyba zápisu {rel_path}.", res.error_code or "IO_ERROR")
        for rel_path in planned.deleted_files:
            res = self.fs_repo.delete_file(rel_path)
            if res.is_fail:
                return Result.fail(res.error or f"Chyba mazania {rel_path}.", res.error_code or "IO_ERROR")
        return Result.ok(None)

    def _apply_wip_and_metadata(self, parsed: ParsedAiResponse) -> Result[WipState]:
        loaded = self.wip_repo.load()
        if loaded.is_fail and loaded.error_code not in ("NOT_FOUND", "FILE_NOT_FOUND"):
            return Result.fail(loaded.error or "Chyba čítania WIP.", loaded.error_code or "WIP_ERROR")
        base_state = loaded.unwrap() if loaded.is_ok else WipState()
        merged_tasks = _merge_wip_updates(base_state.tasks, parsed.wip_updates)
        updated_state = replace(base_state, tasks=merged_tasks)
        updated_state = apply_improvement_proposals(updated_state, parsed.improvements)
        if parsed.questionnaire is not None:
            same_q = (
                base_state.questionnaire is not None
                and base_state.questionnaire.questionnaire_id == parsed.questionnaire.questionnaire_id
            )
            updated_state = replace(
                updated_state,
                questionnaire=parsed.questionnaire,
                answers=base_state.answers if same_q else (),
            )
        save_res = self.wip_repo.save(updated_state)
        if save_res.is_fail:
            return Result.fail(save_res.error or "Uloženie WIP zlyhalo.", save_res.error_code or "IO_ERROR")
        return Result.ok(updated_state)

    def _update_overview_tldr(self, tldr: str) -> None:
        res = regenerate_map_and_overview(
            project_root=self.project_root,
            config_repo=self.config_repo,
            map_repo=self.map_repo,
            overview_tldr=tldr,
        )
        if res.is_fail:
            _LOG.warning("Aktualizácia OVERVIEW TL;DR zlyhala: %s", res.error)
