from __future__ import annotations
#FP: [V3|ui:C] | Radič udalostí hlavného okna prepájajúci GUI signály výhradne s workflow vrstvou a BackgroundTaskRunnerom.
#FD: id=ui.main_window.events | triggers=open_project,pack_prompt,apply_from_clipboard,run_tests | inputs=AppContainer,MainWindowSignals | outputs=MainWindowView_updates

import logging
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog, QMessageBox

from src.bootstrap import AppContainer, build_app_container
from src.domain.models_project import AiTargetProfile, build_ai_target_profile
from src.domain.models_wip import WipTask
from src.domain.result import Result
from src.gui.components.browser_paster import BrowserPaster
from src.gui.components.clipboard_io import (
    extract_contract_summary,
    is_contract_payload,
    read_ai_response_from_clipboard,
)
from src.gui.dialogs.instructions_dialog import InstructionsDialog
from src.gui.dialogs.overview_dialog import OverviewDialog
from src.gui.dialogs.rules_editor import RulesEditorDialog
from src.gui.dialogs.settings_dialog import SettingsDialog
from src.gui.main_window.signals import BackgroundTaskResult, MainWindowSignals
from src.gui.main_window.view import MainWindowView
from src.workflows.loop_workflow import LoopResult
from src.workflows.pack_workflow import PackResult
from src.workflows.project_workflow import MapAndOverviewResult, OpenProjectResult
from src.workflows.verify_workflow import VerifyResult

if TYPE_CHECKING:
    from src.background.task_runner import CancelToken
    from src.domain.models_project import BlacklistConfig
    from src.workflows.wip_workflow import RepoWipState

_LOG = logging.getLogger(__name__)
type _BgPayload = OpenProjectResult | MapAndOverviewResult | tuple[str, ...] | PackResult | LoopResult | VerifyResult


class MainWindowController:
    """Radič udalostí 3-panelového hlavného okna bez priameho I/O a bez blokovania GUI."""

    def __init__(
        self,
        container: AppContainer,
        view: MainWindowView,
        signals: MainWindowSignals,
        browser_paster: BrowserPaster | None = None,
    ) -> None:
        self.container = container
        self.view = view
        self.signals = signals
        self._browser_paster = browser_paster if browser_paster is not None else BrowserPaster(
            ignored_hwnd_provider=lambda: int(self.view.winId()),
            parent=self.view,
        )
        self._browser_paster.status_changed.connect(self.view.set_status_text)
        self._browser_paster.manual_paste_required.connect(self._on_manual_paste_required)
        self._browser_paster.paste_completed.connect(self._on_paste_completed)
        self._reset_session_state()
        self._wire_signals()
        self._wire_wip_signals()

    def _reset_session_state(self) -> None:
        self._last_test_targets: tuple[str, ...] = ()
        self._last_overview_md: str = ""
        self._last_verify_result: VerifyResult | None = None
        self._round_number = 1
        self._prev_wip_state: RepoWipState | None = None
        self._last_scanned_clipboard: str = ""
        self._budget_generation = 0
        self._budget_debounce_timer = QTimer(self.view)
        self._budget_debounce_timer.setSingleShot(True)
        self._budget_debounce_timer.setInterval(300)
        self._budget_debounce_timer.timeout.connect(self._update_budget_meter)
        self._clipboard_timer = QTimer(self.view)
        self._clipboard_timer.setInterval(1000)
        self._clipboard_timer.timeout.connect(self._on_clipboard_timer_tick)

    def _wire_signals(self) -> None:
        s = self.signals
        s.create_project_requested.connect(self.handle_create_project)
        s.open_project_requested.connect(self.handle_open_project)
        s.clipboard_scan_toggled.connect(self.handle_clipboard_scan_toggled)
        s.refresh_map_requested.connect(self.handle_refresh_map)
        s.auto_select_wip_requested.connect(self.handle_auto_select_wip)
        s.git_select_requested.connect(
            lambda: self._submit_bg("git_select", lambda _t: self.container.project_workflow.get_git_modified_files(), "Načítavam zmeny z Gitu...")
        )
        s.pack_requested.connect(lambda: self.handle_pack(audit_mode=False))
        s.retry_paste_requested.connect(self.handle_retry_paste)
        s.overview_audit_requested.connect(lambda: self.handle_pack(audit_mode=True))
        s.apply_clipboard_requested.connect(self.handle_apply_from_clipboard)
        s.undo_requested.connect(self.handle_undo)
        s.run_tests_requested.connect(
            lambda: self._submit_bg("verify", lambda _t: self.container.verify_workflow.verify(self._last_test_targets), "Spúšťam lokálne testy...")
        )
        s.prepare_fix_prompt_requested.connect(self.handle_prepare_fix_prompt)
        s.cancel_background_requested.connect(self.handle_cancel_background)
        s.open_rules_editor_requested.connect(self.handle_open_rules_editor)
        s.open_overview_dialog_requested.connect(self.handle_open_overview_dialog)
        s.open_settings_dialog_requested.connect(self.handle_open_settings_dialog)
        s.open_instructions_dialog_requested.connect(self.handle_open_instructions_dialog)

    def _wire_wip_signals(self) -> None:
        s = self.signals
        s.add_wip_task_requested.connect(
            lambda t: self._refresh_wip_from_result(self.container.wip_workflow.add_task(WipTask(f"user-{uuid4().hex[:8]}", t.strip()))) if t.strip() else None
        )
        s.toggle_priority_requested.connect(lambda tid: self._refresh_wip_from_result(self.container.wip_workflow.toggle_priority(tid)) if tid else None)
        s.delete_wip_task_requested.connect(lambda tid: self._refresh_wip_from_result(self.container.wip_workflow.delete_task(tid)) if tid else None)
        s.clear_completed_requested.connect(lambda: self._refresh_wip_from_result(self.container.wip_workflow.clear_completed()))
        s.approve_proposal_requested.connect(lambda pid: self._refresh_wip_from_result(self.container.wip_workflow.approve_proposal(pid)) if pid else None)
        s.reject_proposal_requested.connect(lambda pid: self._refresh_wip_from_result(self.container.wip_workflow.reject_proposal(pid)) if pid else None)
        s.save_questionnaire_requested.connect(self.handle_save_questionnaire)
        s.screenshot_pasted.connect(self.handle_screenshot_pasted)
        s.screenshot_removed.connect(self.handle_screenshot_removed)
        s.background_result_ready.connect(self._on_background_result)
        self.view.file_tree.selection_changed.connect(lambda _f: self._schedule_budget_update())
        self.view.prompt_edit.textChanged.connect(self._schedule_budget_update)

    def initialize_project(self) -> None:
        """Spustí úvodné načítanie projektu na pozadí."""
        self._submit_bg("open_project", lambda _t: self.container.project_workflow.open_project(), "Načítavam projekt...")

    def handle_create_project(self) -> None:
        """Vytvorí nový projekt vo vybranom priečinku a otvorí ho."""
        chosen = QFileDialog.getExistingDirectory(self.view, "Vyberte priečinok pre nový projekt")
        if chosen:
            self.handle_open_project(chosen)

    def handle_open_project(self, directory: str = "") -> None:
        """Otvorí vybraný priečinok projektu a znova zapojí AppContainer."""
        chosen = directory.strip() or QFileDialog.getExistingDirectory(self.view, "Vyberte koreňový priečinok projektu")
        if not chosen:
            return
        self._clipboard_timer.stop()
        self.view.file_tree.stop_watching()
        self.container.task_runner.shutdown(wait=True)
        self._reset_session_state()
        self.view.set_undo_count(0)
        self.view.set_test_output("", failed=False)
        state_path = self.container.project_workflow.app_state_path()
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

    def handle_screenshot_pasted(self, data: bytes, filename: str) -> None:
        """Uloží vložený screenshot cez PackWorkflow a zobrazí jeho miniatúru."""
        res = self.container.pack_workflow.save_screenshot(filename, data)
        if res.is_fail:
            self._show_error("Screenshot", res.error or "Uloženie screenshotu zlyhalo.")
            return
        self.view.prompt_edit.add_screenshot_preview(res.unwrap())
        self.view.set_status_text(f"Priložený screenshot {res.unwrap().name}.")

    def handle_screenshot_removed(self, filename: str) -> None:
        """Odstráni dočasný screenshot cez PackWorkflow a aktualizuje lištu náhľadov."""
        res = self.container.pack_workflow.delete_screenshot(filename)
        if res.is_fail:
            self._show_error("Screenshot", res.error or "Odstránenie screenshotu zlyhalo.")
            return
        shots = self.container.pack_workflow.list_screenshots().unwrap_or(())
        self.view.prompt_edit.set_screenshots(shots)
        self.view.set_status_text(f"Odstránený screenshot {filename}.")

    def handle_pack(self, audit_mode: bool = False) -> None:
        """Zabalí prompt_01..N.txt na pozadí a vloží ho do schránky."""
        prompt_text = self.view.prompt_edit.toPlainText()
        selected = self.view.file_tree.checked_files()
        include_ov = self.view.include_overview_check.isChecked()
        shots = self.view.prompt_edit.screenshots()
        msg = "Pripravujem Overview Audit balenie..." if audit_mode else "Balím prompt do súborov..."
        self._submit_bg(
            "audit_pack" if audit_mode else "pack",
            lambda _t: self.container.pack_workflow.pack_prompt(
                prompt_text, selected, audit_mode, include_ov, screenshot_paths=shots
            ),
            msg,
        )

    def handle_apply_from_clipboard(self) -> None:
        """Načíta AI odpoveď zo schránky a spustí transakciu LoopWorkflow na pozadí."""
        clip_res = read_ai_response_from_clipboard()
        if clip_res.is_fail:
            self._show_error("Schránka", clip_res.error or "Schránka neobsahuje text.")
            return
        raw = clip_res.unwrap()
        self._submit_bg("apply", lambda _t: self.container.loop_workflow.execute_round(raw), "Aplikujem pracovnú transakciu...")

    def handle_undo(self) -> None:
        """Obnoví zdrojové súbory aj wip_state.json cez manuálny Rollback s kontrolou ROLLBACK_CONFLICT."""
        res = self.container.loop_workflow.rollback()
        if res.is_fail:
            self._show_error("Rollback zlyhal", res.error or "Nie je dostupná žiadna záloha.")
            return
        self.view.set_undo_count(self.container.loop_workflow.backup_count())
        self.view.set_status_text(f"Rollback obnovil {len(res.unwrap())} súborov (history.jsonl zachované).")
        self.handle_refresh_map()

    def handle_prepare_fix_prompt(self) -> None:
        """Zaškrtne zlyhané testy a test_failed WIP súbory a predvyplní opravný prompt."""
        wip_res = self.container.wip_workflow.load_state()
        tasks = wip_res.unwrap().tasks if wip_res.is_ok else ()
        failed_tests = self._last_verify_result.report.failed_tests if self._last_verify_result is not None else ()
        files = self.container.verify_workflow.collect_failed_files(self._last_test_targets, tasks, failed_tests)
        self.view.file_tree.set_checked_files(files)
        prompt = self.container.verify_workflow.build_fix_prompt(tasks, self._last_verify_result, self.view.test_output_edit.toPlainText())
        self.view.prompt_edit.setPlainText(prompt)
        self.view.set_status_text("Opravný prompt a zlyhané súbory boli pripravené.")

    def handle_retry_paste(self) -> None:
        """Vždy zostaví čerstvý balík a znova spustí otvorenie prehliadača s Ctrl+V."""
        self.view.set_retry_paste_enabled(False)
        self.handle_pack(audit_mode=False)

    def handle_cancel_background(self) -> None:
        """Zruší aktívnu background úlohu aj prebiehajúci automat vkladania."""
        self._browser_paster.cancel()
        self.container.task_runner.cancel_all()
        self.view.set_busy(False, "Úloha na pozadí bola zrušená.")

    def handle_open_rules_editor(self) -> None:
        """Otvorí dialóg editácie Coding Rules, limitov a príkazov."""
        cfg_res = self.container.project_workflow.load_config()
        if cfg_res.is_fail:
            self._show_error("Konfigurácia", cfg_res.error or "Najprv otvorte projekt.")
            return
        stored = cfg_res.unwrap()
        dlg = RulesEditorDialog(
            profile=stored.profile,
            rules_text=self.container.project_workflow.load_rules().unwrap_or(""),
            show_tooltips=stored.show_tooltips,
            on_reset_rules=self.container.project_workflow.reset_rules,
            parent=self.view,
        )
        if dlg.exec() != dlg.DialogCode.Accepted or dlg.result_payload() is None:
            return
        p = dlg.result_payload()
        assert p is not None
        save_res = self.container.project_workflow.save_rules_and_settings(
            stored.profile, p.rules_text, p.max_tokens_per_file, p.max_files, p.test_command, p.lint_command, p.show_tooltips
        )
        if save_res.is_fail:
            self._show_error("Nastavenia", save_res.error or "Uloženie nastavení zlyhalo.")
            return
        self.view.set_tooltips_enabled(p.show_tooltips)
        self._update_budget_meter()
        self.view.set_status_text("Nastavenia projektu a Coding Rules boli uložené.")

    def handle_open_overview_dialog(self) -> None:
        """Otvorí dialóg s docs/OVERVIEW.md a možnosťou spustiť Overview Audit."""
        md = self.container.project_workflow.load_overview().unwrap_or(self._last_overview_md)
        stored_res = self.container.project_workflow.load_config()
        dlg = OverviewDialog(md, show_tooltips=stored_res.unwrap().show_tooltips if stored_res.is_ok else True, parent=self.view)
        dlg.exec()
        if dlg.audit_requested:
            self.handle_pack(audit_mode=True)

    def handle_open_settings_dialog(self) -> None:
        """Otvorí dialóg Nastavenia s kategóriami, URL odkazmi a editorom blacklistu."""
        cfg_res = self.container.project_workflow.load_config()
        if cfg_res.is_fail:
            self._show_error("Nastavenia", cfg_res.error or "Najprv otvorte projekt.")
            return
        stored = cfg_res.unwrap()
        dlg = SettingsDialog(stored, parent=self.view)
        if dlg.exec() != dlg.DialogCode.Accepted or dlg.result_payload() is None:
            return
        payload = dlg.result_payload()
        assert payload is not None
        save_res = self.container.project_workflow.save_settings(
            stored.profile,
            payload.max_tokens_per_file,
            payload.max_files,
            payload.test_command,
            payload.lint_command,
            payload.show_tooltips,
            payload.blacklist,
            payload.gemini_url,
            payload.ai_studio_url,
        )
        if save_res.is_fail:
            self._show_error("Nastavenia", save_res.error or "Uloženie nastavení zlyhalo.")
            return
        self._apply_blacklist_to_tree(save_res.unwrap().profile.blacklist)
        self.view.set_tooltips_enabled(payload.show_tooltips)
        self._update_budget_meter()
        self.view.set_status_text("Nastavenia projektu a blacklist boli uložené.")
        self.handle_refresh_map()

    def handle_open_instructions_dialog(self) -> None:
        """Otvorí dialóg Inštrukcie s kategóriami a uzamknutými systémovými inštrukciami."""
        cfg_res = self.container.project_workflow.load_config()
        if cfg_res.is_fail:
            self._show_error("Inštrukcie", cfg_res.error or "Najprv otvorte projekt.")
            return
        stored = cfg_res.unwrap()
        rules_repo = self.container.project_workflow.rules_repo
        bundle = rules_repo.load_instructions_bundle().unwrap_or(None)
        rules_text = self.container.project_workflow.load_rules().unwrap_or("")
        instr_text = self.container.project_workflow.load_overview().unwrap_or("")
        dlg = InstructionsDialog(
            rules_text=rules_text,
            instructions_text=instr_text,
            show_tooltips=stored.show_tooltips,
            on_reset_rules=self.container.project_workflow.reset_rules,
            bundle=bundle,
            parent=self.view,
        )
        if dlg.exec() != dlg.DialogCode.Accepted or dlg.result_payload() is None:
            return
        payload = dlg.result_payload()
        assert payload is not None
        rules_repo.save_global_coding_rules(payload.global_coding_rules or payload.rules_text)
        rules_repo.save_global_design_rules(payload.global_design_rules)
        rules_repo.save_project_rules(payload.project_rules)
        rules_repo.save_project_design_rules(payload.project_design_rules)
        save_res = self.container.project_workflow.save_rules_and_settings(
            stored.profile,
            payload.rules_text,
            stored.profile.limits.max_tokens_per_file,
            stored.profile.limits.max_files,
            stored.profile.commands.test_command,
            stored.profile.commands.lint_command,
            stored.show_tooltips,
        )
        if save_res.is_fail:
            self._show_error("Inštrukcie", save_res.error or "Uloženie inštrukcií zlyhalo.")
            return
        self.view.set_status_text("Inštrukcie boli uložené.")

    def handle_save_questionnaire(self) -> None:
        """Uloží odpovede dotazníka cez WipWorkflow."""
        answers, global_comment = self.view.collect_questionnaire_answers()
        res = self.container.wip_workflow.save_questionnaire_answers(answers, global_comment=global_comment)
        if res.is_fail:
            self._show_error("Dotazník", res.error or "Uloženie odpovedí zlyhalo.")
            return
        self.view.set_status_text("Odpovede dotazníka boli uložené.")

    def handle_clipboard_scan_toggled(self, enabled: bool) -> None:
        """Zapne alebo vypne 1-sekundové skenovanie schránky podľa kontraktu."""
        if enabled:
            self._clipboard_timer.start()
            self.view.set_status_text("Automatické skenovanie schránky (1s) je zapnuté.")
        else:
            self._clipboard_timer.stop()
            self.view.set_status_text("Automatické skenovanie schránky je vypnuté.")

    def _on_clipboard_timer_tick(self) -> None:
        clip_res = read_ai_response_from_clipboard()
        if clip_res.is_fail:
            return
        raw = clip_res.unwrap()
        if raw == self._last_scanned_clipboard or not is_contract_payload(raw):
            return
        self._last_scanned_clipboard = raw
        summary = extract_contract_summary(raw)
        reply = QMessageBox.question(
            self.view,
            "Zachytená AI odpoveď v schránke",
            f"V schránke bola rozpoznaná odpoveď podľa kontraktu:\n\n{summary}\n\nChcete ju teraz aplikovať?",
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._submit_bg(
            "clipboard_apply",
            lambda _t: self.container.loop_workflow.execute_round(raw),
            "Spracúvam pracovnú transakciu zo schránky...",
        )

    def _apply_blacklist_to_tree(self, blacklist: BlacklistConfig) -> None:
        self.view.file_tree.set_blacklist_patterns(
            (*blacklist.files, *blacklist.dirs, *blacklist.normalized_extensions())
        )

    def resolve_target_profile(self) -> AiTargetProfile:
        """Vráti profil vybraného cieľa AI (Gemini alebo AI Studio)."""
        target = self.view.selected_prompt_target()
        cfg_res = self.container.project_workflow.load_config()
        if cfg_res.is_ok:
            stored = cfg_res.unwrap()
            return build_ai_target_profile(
                target,
                gemini_url=stored.gemini_url,
                ai_studio_url=stored.ai_studio_url,
            )
        return build_ai_target_profile(target)

    def confirm_and_open_next_prompt(self, raw_payload: str) -> None:
        """Po potvrdení vždy zostaví čerstvý balík a otvorí vybraný cieľ AI."""
        summary = extract_contract_summary(raw_payload)
        reply = QMessageBox.question(
            self.view,
            "Pokračovať v úlohe?",
            f"Odpoveď bola spracovaná a uložená do WIP.\n\n{summary}\n\nZostaviť čerstvý balík a otvoriť AI v prehliadači?",
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.handle_pack(audit_mode=False)

    def _confirm_and_open_next_prompt(self, raw_payload: str) -> None:
        self.confirm_and_open_next_prompt(raw_payload)

    def _on_manual_paste_required(self, message: str) -> None:
        self.view.set_status_text(message)
        self.view.set_retry_paste_enabled(True)

    def _on_paste_completed(self, message: str) -> None:
        self.view.set_status_text(message)
        self.view.set_retry_paste_enabled(False)

    def shutdown(self) -> None:
        """Čisto ukončí automat vkladania, časovač, watcher a pracovné vlákno runnera."""
        self._browser_paster.cancel()
        self._clipboard_timer.stop()
        self.view.file_tree.stop_watching()
        self.container.task_runner.shutdown(wait=True)

    def _submit_bg[T](self, op_name: str, fn: Callable[[CancelToken], Result[T]], busy_text: str) -> None:
        self.view.set_busy(True, busy_text)
        self.container.task_runner.submit(
            fn,
            on_done=lambda res: self.signals.background_result_ready.emit(
                BackgroundTaskResult(op_name=op_name, result=res)
            ),
        )

    def _on_background_result(self, bg_result: BackgroundTaskResult) -> None:
        self.view.set_busy(False)
        op_name = bg_result.op_name
        result: Result[_BgPayload] = bg_result.result
        if result.is_fail:
            self.view.set_status_text(result.error or "Operácia zlyhala.")
            self._show_error("Operácia zlyhala", result.error or "Neznáma chyba.")
            return
        match payload := result.unwrap():
            case OpenProjectResult():
                self._apply_open_project_result(payload)
            case MapAndOverviewResult():
                self._apply_refresh_result(payload)
            case tuple():
                self.view.file_tree.set_checked_files(payload)
                self.view.set_status_text(f"Git výber: {len(self.view.file_tree.checked_files())} zmenených súborov.")
            case PackResult():
                self._apply_pack_result(payload)
            case LoopResult():
                self._apply_loop_result(payload)
                if op_name == "clipboard_apply" and payload.tests_passed and not payload.repeated_error_detected:
                    self._confirm_and_open_next_prompt(self._last_scanned_clipboard)
            case VerifyResult():
                self._apply_verify_result(payload)

    def _schedule_budget_update(self) -> None:
        self._budget_debounce_timer.start()

    def _update_budget_meter(self) -> None:
        self._budget_generation += 1
        gen = self._budget_generation
        prompt_text = self.view.prompt_edit.toPlainText()
        selected = tuple(self.view.file_tree.checked_files())
        def _calc(token: CancelToken) -> Result[tuple[int, int, str, str]]:
            if token.is_cancelled:
                return Result.fail("Výpočet tokenov zrušený.", "CANCELLED")
            budget = self.container.pack_workflow.estimate_budget(prompt_text, selected)
            near_limit = budget.estimated_parts >= max(1, budget.max_files - 1) and budget.estimated_parts > 1
            level = "danger" if budget.exceeds_limits else ("warning" if near_limit else "normal")
            summary = f"Vybrané: {len(selected)} súborov | ~{budget.total_tokens} tokenov | {budget.estimated_parts} častí"
            return Result.ok((gen, budget.total_tokens, summary, level))
        self.container.task_runner.submit(_calc, on_done=self._on_budget_result)

    def _on_budget_result(self, res: Result[tuple[int, int, str, str]]) -> None:
        if res.is_fail:
            return
        gen, total_tokens, summary, level = res.unwrap()
        if gen != self._budget_generation:
            return
        self.view.file_tree.set_budget_status(summary, level=level)
        self.view.set_token_badge(total_tokens, summary)

    def _apply_map_snapshot(self, rel_paths: list[str], overview_md: str, preserve_checked: bool) -> None:
        self._last_overview_md = overview_md
        tokens = self.container.pack_workflow.estimate_file_tokens(rel_paths)
        self.view.file_tree.set_files(rel_paths, preserve_checked=preserve_checked, file_tokens=tokens)
        self._update_budget_meter()

    def _apply_open_project_result(self, res: OpenProjectResult) -> None:
        self.view.set_project_header(res.config.profile.name, res.config.profile.platform.value)
        self.view.set_tooltips_enabled(res.config.show_tooltips)
        self._apply_blacklist_to_tree(res.config.profile.blacklist)
        self.view.file_tree.watch_directory(Path(res.config.profile.root_path))
        self._apply_map_snapshot([e.rel_path for e in res.map_snapshot.entries], res.overview_markdown, preserve_checked=False)
        self.view.set_undo_count(self.container.loop_workflow.backup_count())
        startup_res = self.container.loop_workflow.check_startup_transaction()
        if startup_res.is_ok and startup_res.unwrap().has_issue:
            self._clipboard_timer.stop()
            self._show_error("Neukončená transakcia", startup_res.unwrap().message)
        rec = self.container.project_workflow.record_recent_project()
        if rec.is_ok and rec.unwrap() is not None:
            state = rec.unwrap()
            assert state is not None
            self.view.set_recent_projects(state.recent_projects, current_path=state.last_project_path)
        shots = self.container.pack_workflow.list_screenshots().unwrap_or(())
        self.view.prompt_edit.set_screenshots(shots)
        wip_res = self.container.wip_workflow.load_state()
        if wip_res.is_ok:
            self._update_wip_ui(wip_res.unwrap(), increment_round=False)
        self.view.set_status_text(f"Projekt {res.config.profile.name} pripravený.")

    def _apply_refresh_result(self, res: MapAndOverviewResult) -> None:
        self._apply_map_snapshot([e.rel_path for e in res.map_snapshot.entries], res.overview_markdown, preserve_checked=True)
        self.view.set_status_text("Mapa projektu a docs/OVERVIEW.md boli aktualizované.")

    def _apply_pack_result(self, res: PackResult) -> None:
        profile = self.resolve_target_profile()
        if self.view.copy_as_text_check.isChecked():
            payload_text = "\n\n".join(part.content for part in res.bundle.parts)
            paste_res = self._browser_paster.start_paste(profile, text=payload_text)
        else:
            files = (*res.written_paths, *res.screenshot_paths)
            paste_res = self._browser_paster.start_paste(profile, file_paths=files)
        if paste_res.is_fail:
            self.view.set_retry_paste_enabled(True)
            self._show_error("Otvorenie prehliadača", paste_res.error or "Vloženie balíka zlyhalo.")

    def _apply_loop_result(self, res: LoopResult) -> None:
        self._last_test_targets = res.parsed.delta.tests
        self._round_number = res.next_round
        self.view.set_undo_count(self.container.loop_workflow.backup_count())
        if res.parsed.delta.need_files:
            self.view.file_tree.set_checked_files(res.parsed.delta.need_files)
        if res.test_file_warnings:
            self._show_error("Upozornenie na zmenu testov", "\n".join(res.test_file_warnings))
        if res.repeated_error_detected:
            self._clipboard_timer.stop()
            self._show_error(
                "Opakovaná chyba",
                f"Detekované 2 zhodné chyby po sebe (error_hash={res.repeated_error_hash}). Automatika zastavená.",
            )
        p = res.planned
        status = "prešli" if res.tests_passed else "ZLYHALI (kód ostáva na disku, Rollback dostupný)"
        self.view.set_status_text(
            f"Kolo {res.parsed.delta.round}: +{len(p.created_files)}/~{len(p.modified_files)}/-{len(p.deleted_files)} | testy {status}."
        )
        self.view.set_test_output(res.error_output or "Testy prešli.", failed=not res.tests_passed)
        if res.tests_passed:
            self._prompt_clear_screenshots()
        self.handle_refresh_map()

    def _prompt_clear_screenshots(self) -> None:
        shots_res = self.container.pack_workflow.list_screenshots()
        if shots_res.is_fail or not shots_res.unwrap():
            return
        from PySide6.QtWidgets import QMessageBox

        reply = QMessageBox.question(
            self.view,
            "Vyčistiť screenshoty",
            "Patch bol úspešne aplikovaný. Chcete odstrániť dočasné screenshoty z .codeup/screenshots?",
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.container.pack_workflow.clear_screenshots()

    def _apply_verify_result(self, res: VerifyResult) -> None:
        self._last_verify_result = res
        lines = [f"{'PASS' if tr.passed else 'FAIL'} | {tr.command} (exit={tr.exit_code})" for tr in res.test_results]
        if res.report.error_output:
            lines.append(res.report.error_output)
        self.view.set_test_output("\n".join(lines) or "Žiadne testy neboli nakonfigurované.", failed=not res.report.passed)
        self._update_wip_ui(res.wip_state, increment_round=False)
        self.view.set_status_text("Testy dokončené." if res.report.passed else "Testy zlyhali.")

    def _update_wip_ui(self, state: RepoWipState, increment_round: bool) -> None:
        base_round = self._round_number + 1 if increment_round else self._round_number
        prev_state = self._prev_wip_state if self._prev_wip_state is not None else state
        stats, next_round = self.container.wip_workflow.compute_round_stats(prev_state, state, base_round)
        self._round_number = next_round
        self._prev_wip_state = state
        self.view.render_round_stats(stats)
        self.view.render_wip_tasks(state.tasks)
        self.view.render_proposals(state.improvements)
        self.view.render_questionnaire(state.questionnaire, saved_answers=state.answers)

    def _refresh_wip_from_result(self, res: Result[RepoWipState]) -> None:
        if res.is_fail:
            self._show_error("Chyba WIP", res.error or "Aktualizácia WIP zlyhala.")
            return
        self._update_wip_ui(res.unwrap(), increment_round=False)

    def _show_error(self, title: str, message: str) -> None:
        _LOG.warning("%s: %s", title, message)
        QMessageBox.warning(self.view, title, message)
