from __future__ import annotations
#FP: [V3|ui:C] | Radič udalostí hlavného okna prepájajúci GUI signály s workflow vrstvou a BackgroundTaskRunnerom.
#FD: id=ui.main_window.events | triggers=open_project,pack_prompt,apply_from_clipboard,run_tests | inputs=AppContainer,MainWindowSignals | outputs=MainWindowView_updates

import logging
from pathlib import Path
from uuid import uuid4

from PySide6.QtWidgets import QFileDialog, QMessageBox

from src.bootstrap import AppContainer, build_app_container
from src.domain.models_project import CommandConfig, ContextLimits, ProjectProfile
from src.domain.models_wip import WipTask
from src.domain.result import Result
from src.gui.components.clipboard_io import copy_prompt_files_to_clipboard, read_ai_response_from_clipboard
from src.gui.dialogs.overview_dialog import OverviewDialog
from src.gui.dialogs.rules_editor import RulesEditorDialog
from src.gui.main_window.signals import MainWindowSignals
from src.gui.main_window.view import MainWindowView
from src.repositories.wip_repo import WipState as RepoWipState
from src.services.wip_state_engine import WipState as EngineWipState, compute_round_stats
from src.workflows.apply_workflow import ApplyResult
from src.workflows.pack_workflow import PackResult
from src.workflows.project_workflow import MapAndOverviewResult, OpenProjectResult
from src.workflows.verify_workflow import VerifyResult
from src.workflows.wip_workflow import repo_to_engine_state

_LOG = logging.getLogger(__name__)


class MainWindowController:
    """Radič udalostí 3-panelového hlavného okna bez priameho blokovania GUI vlákna."""

    def __init__(
        self,
        container: AppContainer,
        view: MainWindowView,
        signals: MainWindowSignals,
    ) -> None:
        self.container = container
        self.view = view
        self.signals = signals
        self._last_test_targets: tuple[str, ...] = ()
        self._last_overview_md: str = ""
        self._round_number = 0
        self._prev_engine_state: EngineWipState | None = None
        self._wire_signals()

    def _wire_signals(self) -> None:
        self.signals.open_project_requested.connect(self.handle_open_project)
        self.signals.refresh_map_requested.connect(self.handle_refresh_map)
        self.signals.auto_select_wip_requested.connect(self.handle_auto_select_wip)
        self.signals.pack_requested.connect(lambda: self.handle_pack(audit_mode=False))
        self.signals.overview_audit_requested.connect(lambda: self.handle_pack(audit_mode=True))
        self.signals.apply_clipboard_requested.connect(self.handle_apply_from_clipboard)
        self.signals.undo_requested.connect(self.handle_undo)
        self.signals.run_tests_requested.connect(self.handle_run_tests)
        self.signals.open_rules_editor_requested.connect(self.handle_open_rules_editor)
        self.signals.open_overview_dialog_requested.connect(self.handle_open_overview_dialog)
        self.signals.add_wip_task_requested.connect(self.handle_add_wip_task)
        self.signals.toggle_priority_requested.connect(self.handle_toggle_priority)
        self.signals.clear_completed_requested.connect(self.handle_clear_completed)
        self.signals.approve_proposal_requested.connect(self.handle_approve_proposal)
        self.signals.reject_proposal_requested.connect(self.handle_reject_proposal)
        self.signals.save_questionnaire_requested.connect(self.handle_save_questionnaire)
        self.signals.background_result_ready.connect(self._on_background_result)

    def initialize_project(self) -> None:
        """Spustí úvodné načítanie projektu na pozadí."""
        self._submit_bg("open_project", lambda _tok: self.container.project_workflow.open_project(), "Načítavam projekt...")

    def handle_open_project(self, directory: str = "") -> None:
        """Otvorí vybraný priečinok projektu a znova zapojí AppContainer."""
        chosen = directory.strip()
        if not chosen:
            chosen = QFileDialog.getExistingDirectory(self.view, "Vyberte koreňový priečinok projektu")
        if not chosen:
            return
        self.container.task_runner.shutdown(wait=True)
        self.container = build_app_container(Path(chosen))
        self.initialize_project()

    def handle_refresh_map(self) -> None:
        """Spustí inkrementálnu obnovu map.txt a docs/OVERVIEW.md."""
        self._submit_bg("refresh_map", lambda _tok: self.container.project_workflow.refresh_map_and_overview(), "Obnovujem mapu projektu...")

    def handle_auto_select_wip(self) -> None:
        """Zaškrtne v strome súbory priradené aktívnym WIP úlohám."""
        res = self.container.wip_workflow.get_auto_selected_files()
        if res.is_fail:
            self._show_error("Chyba WIP", res.error or "Nepodarilo sa načítať súbory z WIP.")
            return
        self.view.file_tree.set_checked_files(res.unwrap())
        self.view.set_status_text(f"Automaticky vybraných {len(res.unwrap())} súborov z WIP.")

    def handle_pack(self, audit_mode: bool = False) -> None:
        """Zabalí prompt_01..N.txt na pozadí a po dokončení ho vloží do schránky."""
        prompt_text = self.view.prompt_edit.toPlainText()
        selected = self.view.file_tree.checked_files()
        op_name = "audit_pack" if audit_mode else "pack"
        msg = "Pripravujem Overview Audit balenie..." if audit_mode else "Balím prompt do súborov..."
        self._submit_bg(
            op_name,
            lambda _tok: self.container.pack_workflow.pack_prompt(
                user_prompt=prompt_text,
                selected_files=selected,
                audit_mode=audit_mode,
            ),
            msg,
        )

    def handle_apply_from_clipboard(self) -> None:
        """Načíta AI odpoveď zo schránky a aplikuje patch na pozadí."""
        clip_res = read_ai_response_from_clipboard()
        if clip_res.is_fail:
            self._show_error("Schránka", clip_res.error or "Schránka neobsahuje text.")
            return
        raw_response = clip_res.unwrap()
        self._submit_bg("apply", lambda _tok: self.container.apply_workflow.apply_response(raw_response), "Aplikujem AI odpoveď...")

    def handle_undo(self) -> None:
        """Obnoví pôvodné súbory z posledného undo snapshotu."""
        res = self.container.apply_workflow.undo()
        if res.is_fail:
            self._show_error("Undo zlyhalo", res.error or "Nie je dostupný žiadny undo snapshot.")
            return
        restored = res.unwrap()
        self.view.set_status_text(f"Undo obnovilo {len(restored)} súborov.")
        self.handle_refresh_map()

    def handle_run_tests(self) -> None:
        """Spustí lokálne testy a lint na pozadí."""
        targets = self._last_test_targets
        self._submit_bg("verify", lambda _tok: self.container.verify_workflow.verify(targets), "Spúšťam lokálne testy...")

    def handle_open_rules_editor(self) -> None:
        """Otvorí dialóg editácie 16 Coding Rules, limitov a príkazov."""
        cfg_res = self.container.config_repo.load_config()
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
        if dlg.exec() != dlg.DialogCode.Accepted:
            return
        payload = dlg.result_payload()
        if payload is None:
            return
        self.container.project_workflow.update_rules(payload.rules_text)
        updated_profile = ProjectProfile(
            name=stored.profile.name,
            root_path=stored.profile.root_path,
            platform=stored.profile.platform,
            python_version=stored.profile.python_version,
            rules_path=stored.profile.rules_path,
            overview_path=stored.profile.overview_path,
            ignore_patterns=stored.profile.ignore_patterns,
            limits=ContextLimits(
                max_tokens_per_file=payload.max_tokens_per_file,
                max_files=payload.max_files,
                command_timeout_sec=stored.profile.limits.command_timeout_sec,
            ),
            commands=CommandConfig(
                test_command=payload.test_command,
                lint_command=payload.lint_command,
                build_command=stored.profile.commands.build_command,
                timeout_sec=stored.profile.commands.timeout_sec,
            ),
            schema_version=stored.profile.schema_version,
        )
        self.container.project_workflow.update_config(updated_profile, show_tooltips=payload.show_tooltips)
        self.view.set_tooltips_enabled(payload.show_tooltips)
        self.view.set_status_text("Nastavenia projektu a Coding Rules boli uložené.")

    def handle_open_overview_dialog(self) -> None:
        """Otvorí dialóg s docs/OVERVIEW.md a možnosťou spustiť Overview Audit."""
        md = self.container.map_repo.load_overview().unwrap_or(self._last_overview_md)
        stored_res = self.container.config_repo.load_config()
        tooltips = stored_res.unwrap().show_tooltips if stored_res.is_ok else True
        dlg = OverviewDialog(overview_markdown=md, show_tooltips=tooltips, parent=self.view)
        dlg.exec()
        if dlg.audit_requested:
            self.handle_pack(audit_mode=True)

    def handle_add_wip_task(self, title: str) -> None:
        """Pridá novú používateľskú úlohu do WIP fronty."""
        clean_title = title.strip()
        if not clean_title:
            return
        task = WipTask(task_id=f"user-{uuid4().hex[:8]}", title=clean_title)
        self._refresh_wip_from_result(self.container.wip_workflow.add_task(task))

    def handle_toggle_priority(self, task_id: str) -> None:
        if not task_id:
            return
        self._refresh_wip_from_result(self.container.wip_workflow.toggle_priority(task_id))

    def handle_clear_completed(self) -> None:
        self._refresh_wip_from_result(self.container.wip_workflow.clear_completed())

    def handle_approve_proposal(self, proposal_id: str) -> None:
        if not proposal_id:
            return
        self._refresh_wip_from_result(self.container.wip_workflow.approve_proposal(proposal_id))

    def handle_reject_proposal(self, proposal_id: str) -> None:
        if not proposal_id:
            return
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
        self.container.task_runner.submit(
            fn,  # type: ignore[arg-type]
            on_done=lambda res: self.signals.background_result_ready.emit(op_name, res),
        )

    def _on_background_result(self, op_name: str, result: Result[object]) -> None:
        self.view.set_busy(False)
        if result.is_fail:
            self.view.set_status_text(result.error or "Operácia zlyhala.")
            self._show_error("Operácia zlyhala", result.error or "Neznáma chyba.")
            return
        handlers = {
            "open_project": self._apply_open_project_result,
            "refresh_map": self._apply_refresh_result,
            "pack": self._apply_pack_result,
            "audit_pack": self._apply_pack_result,
            "apply": self._apply_patch_result,
            "verify": self._apply_verify_result,
        }
        handler = handlers.get(op_name)
        if handler is not None:
            handler(result.unwrap())

    def _apply_open_project_result(self, data: object) -> None:
        res: OpenProjectResult = data  # type: ignore[assignment]
        self._last_overview_md = res.overview_markdown
        self.view.set_project_header(res.config.profile.name, res.config.profile.platform.value)
        self.view.set_tooltips_enabled(res.config.show_tooltips)
        self.view.file_tree.set_files([e.rel_path for e in res.map_snapshot.entries])
        self._reload_wip_view()
        self.view.set_status_text(f"Projekt {res.config.profile.name} pripravený.")

    def _apply_refresh_result(self, data: object) -> None:
        res: MapAndOverviewResult = data  # type: ignore[assignment]
        self._last_overview_md = res.overview_markdown
        self.view.file_tree.set_files([e.rel_path for e in res.map_snapshot.entries])
        self.view.set_status_text("Mapa projektu a docs/OVERVIEW.md boli aktualizované.")

    def _apply_pack_result(self, data: object) -> None:
        res: PackResult = data  # type: ignore[assignment]
        clip_res = copy_prompt_files_to_clipboard(res.written_paths)
        if clip_res.is_fail:
            self._show_error("Schránka", clip_res.error or "Kopírovanie do schránky zlyhalo.")
            return
        self.view.set_status_text(f"Skopírovaných {clip_res.unwrap()} prompt súborov do schránky.")

    def _apply_patch_result(self, data: object) -> None:
        res: ApplyResult = data  # type: ignore[assignment]
        self._last_test_targets = res.test_targets
        if res.need_files:
            self.view.file_tree.set_checked_files(res.need_files)
        self._update_wip_ui(res.wip_state, increment_round=True)
        self.view.set_status_text("AI odpoveď aplikovaná. Undo snapshot je uložený.")
        self.handle_refresh_map()

    def _apply_verify_result(self, data: object) -> None:
        res: VerifyResult = data  # type: ignore[assignment]
        lines = [f"{'PASS' if tr.passed else 'FAIL'} | {tr.command} (exit={tr.exit_code})" for tr in res.test_results]
        if res.report.error_output:
            lines.append(res.report.error_output)
        self.view.set_test_output("\n".join(lines) or "Žiadne testy neboli nakonfigurované.")
        self._update_wip_ui(res.wip_state, increment_round=False)
        self.view.set_status_text("Testy dokončené." if res.report.passed else "Testy zlyhali.")

    def _reload_wip_view(self) -> None:
        wip_res = self.container.wip_workflow.load_state()
        if wip_res.is_ok:
            self._update_wip_ui(wip_res.unwrap(), increment_round=False)

    def _update_wip_ui(self, state: RepoWipState, increment_round: bool) -> None:
        curr_engine = repo_to_engine_state(state)
        if increment_round:
            self._round_number += 1
        stats = compute_round_stats(self._prev_engine_state, curr_engine, self._round_number)
        self._prev_engine_state = curr_engine
        self.view.render_round_stats(stats)
        self.view.render_wip_tasks(state.tasks)
        self.view.render_proposals(state.improvements)
        self.view.render_questionnaire(state.questionnaire)

    def _refresh_wip_from_result(self, res: Result[object]) -> None:
        if res.is_fail:
            self._show_error("Chyba WIP", res.error or "Aktualizácia WIP zlyhala.")
            return
        self._reload_wip_view()

    def _show_error(self, title: str, message: str) -> None:
        _LOG.warning("%s: %s", title, message)
        QMessageBox.warning(self.view, title, message)
