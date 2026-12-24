from __future__ import annotations
#FP: [V3|ui:C] | Radič udalostí hlavného okna prepájajúci GUI signály výhradne s workflow vrstvou a BackgroundTaskRunnerom.
#FD: id=ui.main_window.events | triggers=open_project,pack_prompt,apply_from_clipboard,run_tests | inputs=AppContainer,MainWindowSignals | outputs=MainWindowView_updates

import logging
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

from PySide6.QtWidgets import QFileDialog, QMessageBox

from src.bootstrap import AppContainer, build_app_container
from src.domain.enums import WipStatus
from src.domain.models_project import CommandConfig, ContextLimits, ProjectProfile
from src.domain.models_wip import WipTask
from src.domain.result import Result
from src.gui.components.clipboard_io import (
    copy_prompt_files_to_clipboard,
    copy_prompt_text_to_clipboard,
    read_ai_response_from_clipboard,
)
from src.gui.dialogs.overview_dialog import OverviewDialog
from src.gui.dialogs.rules_editor import RulesEditorDialog, RulesEditorResult
from src.gui.main_window.signals import MainWindowSignals
from src.gui.main_window.view import MainWindowView
from src.services.wip_state_engine import WipState as EngineWipState, compute_round_stats
from src.workflows.apply_workflow import ApplyResult
from src.workflows.pack_workflow import PackResult
from src.workflows.project_workflow import MapAndOverviewResult, OpenProjectResult
from src.workflows.verify_workflow import VerifyResult
from src.workflows.wip_workflow import repo_to_engine_state

if TYPE_CHECKING:
    from src.repositories.config_repo import StoredProjectConfig
    from src.repositories.wip_repo import WipState as RepoWipState

_LOG = logging.getLogger(__name__)


def build_fix_prompt_suggestion(failed_tests: tuple[str, ...], error_output: str) -> str:
    """Zostaví kompaktný slovenský prompt na opravu zlyhaných testov."""
    lines = ["Oprav zlyhané lokálne testy a súvisiace WIP úlohy:"]
    if failed_tests:
        lines.append("Zlyhané testy: " + ", ".join(failed_tests[:10]))
    if error_output.strip():
        lines.append("Výpis chyby:\n" + error_output.strip()[:1500])
    return "\n\n".join(lines)


class MainWindowController:
    """Radič udalostí 3-panelového hlavného okna bez priameho I/O a bez blokovania GUI."""

    def __init__(self, container: AppContainer, view: MainWindowView, signals: MainWindowSignals) -> None:
        self.container = container
        self.view = view
        self.signals = signals
        self._last_test_targets: tuple[str, ...] = ()
        self._last_overview_md: str = ""
        self._last_verify_result: VerifyResult | None = None
        self._round_number = 1
        self._prev_engine_state = EngineWipState()
        self._wire_signals()

    def _wire_signals(self) -> None:
        s = self.signals
        s.open_project_requested.connect(self.handle_open_project)
        s.refresh_map_requested.connect(self.handle_refresh_map)
        s.auto_select_wip_requested.connect(self.handle_auto_select_wip)
        s.git_select_requested.connect(self.handle_select_git_changed)
        s.pack_requested.connect(lambda: self.handle_pack(audit_mode=False))
        s.overview_audit_requested.connect(lambda: self.handle_pack(audit_mode=True))
        s.apply_clipboard_requested.connect(self.handle_apply_from_clipboard)
        s.undo_requested.connect(self.handle_undo)
        s.run_tests_requested.connect(self.handle_run_tests)
        s.prepare_fix_prompt_requested.connect(self.handle_prepare_fix_prompt)
        s.cancel_background_requested.connect(self.handle_cancel_background)
        s.open_rules_editor_requested.connect(self.handle_open_rules_editor)
        s.open_overview_dialog_requested.connect(self.handle_open_overview_dialog)
        s.add_wip_task_requested.connect(self.handle_add_wip_task)
        s.toggle_priority_requested.connect(self.handle_toggle_priority)
        s.delete_wip_task_requested.connect(self.handle_delete_wip_task)
        s.clear_completed_requested.connect(self.handle_clear_completed)
        s.approve_proposal_requested.connect(self.handle_approve_proposal)
        s.reject_proposal_requested.connect(self.handle_reject_proposal)
        s.save_questionnaire_requested.connect(self.handle_save_questionnaire)
        s.background_result_ready.connect(self._on_background_result)
        self.view.file_tree.selection_changed.connect(lambda _f: self._update_budget_meter())
        self.view.prompt_edit.textChanged.connect(self._update_budget_meter)

    def initialize_project(self) -> None:
        """Spustí úvodné načítanie projektu na pozadí."""
        self._submit_bg("open_project", lambda _t: self.container.project_workflow.open_project(), "Načítavam projekt...")

    def handle_open_project(self, directory: str = "") -> None:
        """Otvorí vybraný priečinok projektu a znova zapojí AppContainer."""
        chosen = directory.strip() or QFileDialog.getExistingDirectory(self.view, "Vyberte koreňový priečinok projektu")
        if not chosen:
            return
        self.container.task_runner.shutdown(wait=True)
        self._last_test_targets = ()
        self._last_overview_md = ""
        self._last_verify_result = None
        self._round_number = 1
        self._prev_engine_state = EngineWipState()
        self.view.set_undo_count(0)
        self.view.set_test_output("", failed=False)
        state_path = self.container.app_state_repo.state_path if self.container.app_state_repo is not None else None
        self.container = build_app_container(Path(chosen), app_state_path=state_path)
        self.initialize_project()

    def handle_refresh_map(self) -> None:
        """Spustí inkrementálnu obnovu map.txt a docs/OVERVIEW.md."""
        self._submit_bg("refresh_map", lambda _t: self.container.project_workflow.refresh_map_and_overview(), "Obnovujem mapu projektu...")

    def handle_auto_select_wip(self) -> None:
        """Zaškrtne v strome súbory priradené aktívnym WIP úlohám."""
        res = self.container.wip_workflow.get_auto_selected_files()
        if res.is_fail:
            self._show_error("Chyba WIP", res.error or "Nepodarilo sa načítať súbory z WIP.")
            return
        files = res.unwrap()
        self.view.file_tree.set_checked_files(files)
        self.view.set_status_text(f"Automaticky vybraných {len(files)} súborov z WIP.")

    def handle_select_git_changed(self) -> None:
        """Načíta zmenené súbory projektu cez Git na pozadí a zaškrtne ich."""
        self._submit_bg("git_select", lambda _t: self.container.project_workflow.get_git_modified_files(), "Načítavam zmeny z Gitu...")

    def handle_pack(self, audit_mode: bool = False) -> None:
        """Zabalí prompt_01..N.txt na pozadí a vloží ho do schránky."""
        prompt_text = self.view.prompt_edit.toPlainText()
        selected = self.view.file_tree.checked_files()
        include_ov = self.view.include_overview_check.isChecked()
        op_name = "audit_pack" if audit_mode else "pack"
        msg = "Pripravujem Overview Audit balenie..." if audit_mode else "Balím prompt do súborov..."
        self._submit_bg(op_name, lambda _t: self.container.pack_workflow.pack_prompt(prompt_text, selected, audit_mode, include_ov), msg)

    def handle_apply_from_clipboard(self) -> None:
        """Načíta AI odpoveď zo schránky a aplikuje patch na pozadí."""
        clip_res = read_ai_response_from_clipboard()
        if clip_res.is_fail:
            self._show_error("Schránka", clip_res.error or "Schránka neobsahuje text.")
            return
        raw_response = clip_res.unwrap()
        self._submit_bg("apply", lambda _t: self.container.apply_workflow.apply_response(raw_response), "Aplikujem AI odpoveď...")

    def handle_undo(self) -> None:
        """Obnoví pôvodné súbory z posledného undo snapshotu."""
        res = self.container.apply_workflow.undo()
        if res.is_fail:
            self._show_error("Undo zlyhalo", res.error or "Nie je dostupný žiadny undo snapshot.")
            return
        self._sync_undo_count()
        self.view.set_status_text(f"Undo obnovilo {len(res.unwrap())} súborov.")
        self.handle_refresh_map()

    def handle_run_tests(self) -> None:
        """Spustí lokálne testy a lint na pozadí."""
        targets = self._last_test_targets
        self._submit_bg("verify", lambda _t: self.container.verify_workflow.verify(targets), "Spúšťam lokálne testy...")

    def handle_prepare_fix_prompt(self) -> None:
        """Zaškrtne zlyhané testy a test_failed WIP súbory a predvyplní opravný prompt."""
        files: list[str] = list(self._last_test_targets)
        wip_res = self.container.wip_workflow.load_state()
        if wip_res.is_ok:
            for task in wip_res.unwrap().tasks:
                if task.status == WipStatus.TEST_FAILED:
                    files.extend(task.files)
        report = self._last_verify_result.report if self._last_verify_result is not None else None
        failed_tests = report.failed_tests if report is not None else ()
        for item in failed_tests:
            candidate = item.split("::", 1)[0].strip().replace("\\", "/")
            if candidate:
                files.append(candidate)
        self.view.file_tree.set_checked_files(tuple(dict.fromkeys(files)))
        err_out = report.error_output if report is not None else self.view.test_output_edit.toPlainText()
        self.view.prompt_edit.setPlainText(build_fix_prompt_suggestion(failed_tests, err_out))
        self.view.set_status_text("Opravný prompt a zlyhané súbory boli pripravené.")

    def handle_cancel_background(self) -> None:
        """Zruší aktívnu background úlohu."""
        self.container.task_runner.cancel_all()
        self.view.set_busy(False, "Úloha na pozadí bola zrušená.")

    def handle_open_rules_editor(self) -> None:
        """Otvorí dialóg editácie 16 Coding Rules, limitov a príkazov."""
        cfg_res = self.container.project_workflow.load_config()
        if cfg_res.is_fail:
            self._show_error("Konfigurácia", cfg_res.error or "Najprv otvorte projekt.")
            return
        stored = cfg_res.unwrap()
        rules_text = self.container.project_workflow.load_rules().unwrap_or("")
        dlg = RulesEditorDialog(
            profile=stored.profile,
            rules_text=rules_text,
            show_tooltips=stored.show_tooltips,
            on_reset_rules=self.container.project_workflow.reset_rules,
            parent=self.view,
        )
        if dlg.exec() == dlg.DialogCode.Accepted and dlg.result_payload() is not None:
            self._save_rules_editor_payload(stored, dlg.result_payload())

    def _save_rules_editor_payload(self, stored: StoredProjectConfig, payload: RulesEditorResult | None) -> None:
        if payload is None:
            return
        rules_res = self.container.project_workflow.update_rules(payload.rules_text)
        if rules_res.is_fail:
            self._show_error("Coding Rules", rules_res.error or "Uloženie pravidiel zlyhalo.")
            return
        p = stored.profile
        updated = ProjectProfile(
            name=p.name, root_path=p.root_path, platform=p.platform, python_version=p.python_version,
            rules_path=p.rules_path, overview_path=p.overview_path, ignore_patterns=p.ignore_patterns,
            limits=ContextLimits(payload.max_tokens_per_file, payload.max_files, p.limits.command_timeout_sec),
            commands=CommandConfig(payload.test_command, payload.lint_command, p.commands.build_command, p.commands.timeout_sec),
            schema_version=p.schema_version,
        )
        save_cfg = self.container.project_workflow.update_config(updated, show_tooltips=payload.show_tooltips)
        if save_cfg.is_fail:
            self._show_error("Konfigurácia", save_cfg.error or "Uloženie konfigurácie zlyhalo.")
            return
        self.view.set_tooltips_enabled(payload.show_tooltips)
        self._update_budget_meter()
        self.view.set_status_text("Nastavenia projektu a Coding Rules boli uložené.")

    def handle_open_overview_dialog(self) -> None:
        """Otvorí dialóg s docs/OVERVIEW.md a možnosťou spustiť Overview Audit."""
        md = self.container.project_workflow.load_overview().unwrap_or(self._last_overview_md)
        stored_res = self.container.project_workflow.load_config()
        tooltips = stored_res.unwrap().show_tooltips if stored_res.is_ok else True
        dlg = OverviewDialog(overview_markdown=md, show_tooltips=tooltips, parent=self.view)
        dlg.exec()
        if dlg.audit_requested:
            self.handle_pack(audit_mode=True)

    def handle_add_wip_task(self, title: str) -> None:
        clean_title = title.strip()
        if clean_title:
            self._refresh_wip_from_result(self.container.wip_workflow.add_task(WipTask(task_id=f"user-{uuid4().hex[:8]}", title=clean_title)))

    def handle_toggle_priority(self, task_id: str) -> None:
        if task_id:
            self._refresh_wip_from_result(self.container.wip_workflow.toggle_priority(task_id))

    def handle_delete_wip_task(self, task_id: str) -> None:
        if task_id:
            self._refresh_wip_from_result(self.container.wip_workflow.delete_task(task_id))

    def handle_clear_completed(self) -> None:
        self._refresh_wip_from_result(self.container.wip_workflow.clear_completed())

    def handle_approve_proposal(self, proposal_id: str) -> None:
        if proposal_id:
            self._refresh_wip_from_result(self.container.wip_workflow.approve_proposal(proposal_id))

    def handle_reject_proposal(self, proposal_id: str) -> None:
        if proposal_id:
            self._refresh_wip_from_result(self.container.wip_workflow.reject_proposal(proposal_id))

    def handle_save_questionnaire(self) -> None:
        answers, global_comment = self.view.collect_questionnaire_answers()
        res = self.container.wip_workflow.save_questionnaire_answers(answers, global_comment=global_comment)
        if res.is_fail:
            self._show_error("Dotazník", res.error or "Uloženie odpovedí zlyhalo.")
            return
        self.view.set_status_text("Odpovede dotazníka boli uložené.")

    def shutdown(self) -> None:
        """Čisto ukončí pracovné vlákno runnera."""
        self.container.task_runner.shutdown(wait=True)

    def _submit_bg(self, op_name: str, fn: object, busy_text: str) -> None:
        self.view.set_busy(True, busy_text)
        self.container.task_runner.submit(fn, on_done=lambda res: self.signals.background_result_ready.emit(op_name, res))  # type: ignore[arg-type]

    def _on_background_result(self, op_name: str, result: Result[object]) -> None:
        self.view.set_busy(False)
        if result.is_fail:
            self.view.set_status_text(result.error or "Operácia zlyhala.")
            self._show_error("Operácia zlyhala", result.error or "Neznáma chyba.")
            return
        handlers = {
            "open_project": self._apply_open_project_result,
            "refresh_map": self._apply_refresh_result,
            "git_select": self._apply_git_select_result,
            "pack": self._apply_pack_result,
            "audit_pack": self._apply_pack_result,
            "apply": self._apply_patch_result,
            "verify": self._apply_verify_result,
        }
        handler = handlers.get(op_name)
        if handler is not None:
            handler(result.unwrap())

    def _update_budget_meter(self) -> None:
        selected = self.view.file_tree.checked_files()
        budget = self.container.pack_workflow.estimate_budget(self.view.prompt_edit.toPlainText(), selected)
        near_limit = budget.estimated_parts >= max(1, budget.max_files - 1) and budget.estimated_parts > 1
        level = "danger" if budget.exceeds_limits else ("warning" if near_limit else "normal")
        self.view.file_tree.set_budget_status(
            f"Vybrané: {len(selected)} súborov | ~{budget.total_tokens} tokenov | {budget.estimated_parts} častí",
            level=level,
        )

    def _sync_undo_count(self) -> None:
        self.view.set_undo_count(self.container.apply_workflow.undo_count())

    def _record_recent_project(self) -> None:
        repo = self.container.app_state_repo
        if repo is None:
            return
        res = repo.record_project(self.container.project_root)
        if res.is_ok:
            state = res.unwrap()
            self.view.set_recent_projects(state.recent_projects, current_path=state.last_project_path)

    def _apply_open_project_result(self, data: object) -> None:
        res: OpenProjectResult = data  # type: ignore[assignment]
        self._last_overview_md = res.overview_markdown
        self.view.set_project_header(res.config.profile.name, res.config.profile.platform.value)
        self.view.set_tooltips_enabled(res.config.show_tooltips)
        paths = [e.rel_path for e in res.map_snapshot.entries]
        tokens = self.container.pack_workflow.estimate_file_tokens(paths)
        self.view.file_tree.set_files(paths, preserve_checked=False, file_tokens=tokens)
        self._sync_undo_count()
        self._record_recent_project()
        self._reload_wip_view()
        self._update_budget_meter()
        self.view.set_status_text(f"Projekt {res.config.profile.name} pripravený.")

    def _apply_refresh_result(self, data: object) -> None:
        res: MapAndOverviewResult = data  # type: ignore[assignment]
        self._last_overview_md = res.overview_markdown
        paths = [e.rel_path for e in res.map_snapshot.entries]
        tokens = self.container.pack_workflow.estimate_file_tokens(paths)
        self.view.file_tree.set_files(paths, preserve_checked=True, file_tokens=tokens)
        self._update_budget_meter()
        self.view.set_status_text("Mapa projektu a docs/OVERVIEW.md boli aktualizované.")

    def _apply_git_select_result(self, data: object) -> None:
        changed: tuple[str, ...] = data  # type: ignore[assignment]
        self.view.file_tree.set_checked_files(changed)
        self.view.set_status_text(f"Git výber: {len(self.view.file_tree.checked_files())} zmenených súborov.")

    def _apply_pack_result(self, data: object) -> None:
        res: PackResult = data  # type: ignore[assignment]
        if self.view.copy_as_text_check.isChecked():
            clip_res = copy_prompt_text_to_clipboard("\n\n".join(part.content for part in res.bundle.parts))
            msg = f"Skopírovaný text promptu ({clip_res.unwrap()} znakov) do schránky." if clip_res.is_ok else ""
        else:
            clip_res = copy_prompt_files_to_clipboard(res.written_paths)
            msg = f"Skopírovaných {clip_res.unwrap()} prompt súborov do schránky." if clip_res.is_ok else ""
        if clip_res.is_fail:
            self._show_error("Schránka", clip_res.error or "Kopírovanie do schránky zlyhalo.")
            return
        self.view.set_status_text(msg)

    def _apply_patch_result(self, data: object) -> None:
        res: ApplyResult = data  # type: ignore[assignment]
        self._last_test_targets = res.test_targets
        self._sync_undo_count()
        if res.need_files:
            self.view.file_tree.set_checked_files(res.need_files)
        self._update_wip_ui(res.wip_state, increment_round=True)
        p = res.planned
        summary = f"Patch aplikovaný (+{len(p.created_files)} / ~{len(p.modified_files)} / -{len(p.deleted_files)} súborov)."
        self.view.set_status_text(summary)
        self.handle_refresh_map()

    def _apply_verify_result(self, data: object) -> None:
        res: VerifyResult = data  # type: ignore[assignment]
        self._last_verify_result = res
        lines = [f"{'PASS' if tr.passed else 'FAIL'} | {tr.command} (exit={tr.exit_code})" for tr in res.test_results]
        if res.report.error_output:
            lines.append(res.report.error_output)
        self.view.set_test_output("\n".join(lines) or "Žiadne testy neboli nakonfigurované.", failed=not res.report.passed)
        self._update_wip_ui(res.wip_state, increment_round=False)
        self.view.set_status_text("Testy dokončené." if res.report.passed else "Testy zlyhali.")

    def _reload_wip_view(self) -> None:
        wip_res = self.container.wip_workflow.load_state()
        if wip_res.is_ok:
            self._update_wip_ui(wip_res.unwrap(), increment_round=False)

    def _update_wip_ui(self, state: RepoWipState, increment_round: bool) -> None:
        curr_engine = repo_to_engine_state(state)
        self._round_number = max(self._round_number + 1, curr_engine.round_number) if increment_round else max(1, self._round_number, curr_engine.round_number)
        stats = compute_round_stats(self._prev_engine_state, curr_engine, self._round_number)
        self._prev_engine_state = curr_engine
        self.view.render_round_stats(stats)
        self.view.render_wip_tasks(state.tasks)
        self.view.render_proposals(state.improvements)
        self.view.render_questionnaire(state.questionnaire, saved_answers=state.answers)

    def _refresh_wip_from_result(self, res: Result[object]) -> None:
        if res.is_fail:
            self._show_error("Chyba WIP", res.error or "Aktualizácia WIP zlyhala.")
            return
        self._reload_wip_view()

    def _show_error(self, title: str, message: str) -> None:
        _LOG.warning("%s: %s", title, message)
        QMessageBox.warning(self.view, title, message)
