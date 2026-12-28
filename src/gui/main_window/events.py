from __future__ import annotations
#FP: [V3|ui:C] | Radič udalostí minimalistického hlavného okna prepájajúci GUI signály s workflow vrstvou.
#FD: id=ui.main_window.events | triggers=open_project,pack_prompt,apply_from_clipboard,open_wip_dialog | inputs=AppContainer,MainWindowSignals | outputs=MainWindowView_updates

import logging
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog, QMessageBox

from src.bootstrap import AppContainer, build_app_container
from src.domain.models_project import AiTargetProfile, build_ai_target_profile
from src.domain.models_wip import WipTask, is_high_priority
from src.domain.result import Result
from src.gui.components.browser_paster import BrowserPaster
from src.gui.components.clipboard_io import (
    extract_contract_summary,
    is_contract_payload,
    read_ai_response_from_clipboard,
)
from src.gui.components.screenshot_strip import SCREENSHOT_DIR_REL, save_screenshot_webp
from src.gui.dialogs.settings_dialog import SettingsDialog
from src.gui.dialogs.turn_review_dialog import TurnReviewDialog, TurnReviewInput
from src.gui.dialogs.wip_dialog import WipDialog, WipDialogTask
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
_AUTO_MODE_WARNING = (
    "Lokálne testy môžu automaticky spúšťať kód vygenerovaný AI. "
    "Zapnutím Auto režimu povoľujete ich automatické vykonávanie."
)
type _BgPayload = OpenProjectResult | MapAndOverviewResult | tuple[str, ...] | PackResult | LoopResult | VerifyResult


class MainWindowController:
    """Radič udalostí minimalistického hlavného okna bez priameho blokovania GUI."""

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
        self._active_wip_dialog: WipDialog | None = None
        self._auto_mode_enabled = False
        self._reset_session_state()
        self._wire_signals()

    def _reset_session_state(self) -> None:
        self._last_test_targets: tuple[str, ...] = ()
        self._last_verify_result: VerifyResult | None = None
        self._round_number = 1
        self._last_scanned_clipboard = ""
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
        s.auto_mode_toggled.connect(self.handle_auto_mode_toggled)
        s.auto_continue_cancelled.connect(self.view.hide_auto_continue_banner)
        s.auto_continue_now_requested.connect(lambda: self.handle_pack())
        s.clipboard_scan_toggled.connect(self.handle_clipboard_scan_toggled)
        s.refresh_map_requested.connect(self.handle_refresh_map)
        s.pack_requested.connect(self.handle_pack)
        s.retry_paste_requested.connect(self.handle_retry_paste)
        s.apply_clipboard_requested.connect(self.handle_apply_from_clipboard)
        s.undo_requested.connect(self.handle_undo)
        s.run_tests_requested.connect(
            lambda: self._submit_bg(
                "verify",
                lambda _t: self.container.verify_workflow.verify(self._last_test_targets),
                "Spúšťam lokálne testy...",
            )
        )
        s.prepare_fix_prompt_requested.connect(self.handle_prepare_fix_prompt)
        s.cancel_background_requested.connect(self.handle_cancel_background)
        s.open_wip_dialog_requested.connect(self.handle_open_wip_dialog)
        s.open_settings_dialog_requested.connect(self.handle_open_settings_dialog)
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

    def handle_auto_mode_toggled(self, enabled: bool) -> None:
        """Prepne Auto režim s povinným bezpečnostným upozornením."""
        if enabled:
            self.view.set_status_text(_AUTO_MODE_WARNING)
        else:
            self.view.hide_auto_continue_banner()
            self.view.set_status_text("Auto režim je vypnutý.")
        self._auto_mode_enabled = enabled

    def handle_refresh_map(self) -> None:
        """Spustí inkrementálnu obnovu map.txt."""
        self._submit_bg("refresh_map", lambda _t: self.container.project_workflow.refresh_map_and_overview(), "Obnovujem mapu projektu...")

    def handle_screenshot_pasted(self, data: bytes, filename: str) -> None:
        """Skonvertuje vložený screenshot na WebP do .codeup/screenshots/ a zobrazí miniatúru."""
        shots_dir = self.container.project_root / SCREENSHOT_DIR_REL
        result = save_screenshot_webp(data, filename, shots_dir)
        self.view.prompt_edit.add_screenshot_preview(result.saved_path)
        if result.error_message:
            self._show_error("Screenshot", result.error_message)
            self.view.set_status_text(result.error_message)
            return
        self.view.set_status_text(f"Priložený WebP screenshot {result.saved_path.name}.")

    def handle_screenshot_removed(self, filename: str) -> None:
        """Odstráni dočasný screenshot a aktualizuje lištu miniatúr."""
        res = self.container.pack_workflow.delete_screenshot(filename)
        if res.is_fail:
            self._show_error("Screenshot", res.error or "Odstránenie screenshotu zlyhalo.")
            return
        shots = self.container.pack_workflow.list_screenshots().unwrap_or(())
        self.view.prompt_edit.set_screenshots(shots)
        self.view.set_status_text(f"Odstránený screenshot {filename}.")

    def handle_pack(self) -> None:
        """Zabalí čerstvý balík prompt_01..N.txt na pozadí a vloží ho do schránky."""
        prompt_text = self.view.prompt_edit.toPlainText()
        selected = self.view.file_tree.checked_files()
        shots = self.view.prompt_edit.screenshots()
        self._submit_bg(
            "pack",
            lambda _t: self.container.pack_workflow.pack_prompt(
                prompt_text, selected, False, False, screenshot_paths=shots
            ),
            "Balím prompt do súborov...",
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
        """Predvyplní opravný prompt a zlyhané súbory."""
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
        self.handle_pack()

    def handle_cancel_background(self) -> None:
        """Zruší aktívnu background úlohu aj prebiehajúci automat vkladania."""
        self._browser_paster.cancel()
        self.container.task_runner.cancel_all()
        self.view.set_busy(False, "Úloha na pozadí bola zrušená.")

    def _to_dialog_tasks(self, state: RepoWipState) -> list[WipDialogTask]:
        return [
            WipDialogTask(
                task_id=task.task_id,
                title=task.title,
                status=task.status.value,
                priority=is_high_priority(task),
                done_criteria=task.description,
                note=task.last_error,
                files=task.files,
            )
            for task in state.tasks
        ]

    def handle_open_wip_dialog(self) -> None:
        """Otvorí dialóg WipDialog s aktuálnymi úlohami projektu."""
        cfg_res = self.container.project_workflow.load_config()
        show_tips = cfg_res.unwrap().show_tooltips if cfg_res.is_ok else True
        wip_res = self.container.wip_workflow.load_state()
        tasks = self._to_dialog_tasks(wip_res.unwrap()) if wip_res.is_ok else []
        dlg = WipDialog(tasks=tasks, show_tooltips=show_tips, parent=self.view)
        dlg.add_task_requested.connect(self._on_wip_add_task)
        dlg.toggle_priority_requested.connect(lambda tid: self._refresh_wip_from_result(self.container.wip_workflow.toggle_priority(tid)))
        dlg.delete_task_requested.connect(lambda tid: self._refresh_wip_from_result(self.container.wip_workflow.delete_task(tid)))
        dlg.close_awaiting_requested.connect(self._on_wip_close_awaiting)
        self._active_wip_dialog = dlg
        dlg.exec()
        self._active_wip_dialog = None

    def _on_wip_add_task(self, title: str, done_criteria: str) -> None:
        task = WipTask(task_id=f"user-{uuid4().hex[:8]}", title=title, description=done_criteria)
        self._refresh_wip_from_result(self.container.wip_workflow.add_task(task))

    def _on_wip_close_awaiting(self, task_id: str) -> None:
        self.signals.manual_close_wip_requested.emit(task_id)
        self.view.set_status_text(f"Úloha {task_id} označená na ručné uzavretie (awaiting_test).")

    def handle_open_settings_dialog(self) -> None:
        """Otvorí dialóg Nastavenia."""
        cfg_res = self.container.project_workflow.load_config()
        if cfg_res.is_fail:
            self._show_error("Nastavenia", cfg_res.error or "Najprv otvorte projekt.")
            return
        stored = cfg_res.unwrap()
        global_cfg = self.container.project_workflow.load_global_config().unwrap_or(None)
        dlg = SettingsDialog(stored, global_config=global_cfg, parent=self.view)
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
            platform=payload.platform,
            project_manifest=payload.project_manifest,
            project_sections=payload.project_sections,
            overrides=payload.overrides,
            global_config=payload.global_config,
        )
        if save_res.is_fail:
            self._show_error("Nastavenia", save_res.error or "Uloženie nastavení zlyhalo.")
            return
        self._apply_blacklist_to_tree(save_res.unwrap().profile.blacklist)
        self.view.set_tooltips_enabled(payload.show_tooltips)
        self._update_budget_meter()
        self.view.set_status_text("Nastavenia projektu a blacklist boli uložené.")
        self.handle_refresh_map()

    def handle_clipboard_scan_toggled(self, enabled: bool) -> None:
        """Zapne alebo vypne skener schránky podľa kontraktu."""
        if enabled:
            self._clipboard_timer.start()
            self.view.set_status_text("Skener schránky je zapnutý.")
        else:
            self._clipboard_timer.stop()
            self.view.set_status_text("Skener schránky je vypnutý.")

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
            return build_ai_target_profile(target, gemini_url=stored.gemini_url, ai_studio_url=stored.ai_studio_url)
        return build_ai_target_profile(target)

    def confirm_and_open_next_prompt(self, raw_payload: str) -> None:
        """Po potvrdení vždy zostaví čerstvý balík a otvorí vybraný cieľ AI."""
        summary = extract_contract_summary(raw_payload)
        reply = QMessageBox.question(
            self.view,
            "Pokračovať v úlohe?",
            f"Odpoveď bola spracovaná.\n\n{summary}\n\nZostaviť čerstvý balík a otvoriť AI v prehliadači?",
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.handle_pack()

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
            case PackResult():
                self._apply_pack_result(payload)
            case LoopResult():
                self._apply_loop_result(payload)
                if op_name == "clipboard_apply" and payload.tests_passed and not payload.repeated_error_detected:
                    self.confirm_and_open_next_prompt(self._last_scanned_clipboard)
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

    def _apply_map_snapshot(self, rel_paths: list[str], preserve_checked: bool) -> None:
        tokens = self.container.pack_workflow.estimate_file_tokens(rel_paths)
        self.view.file_tree.set_files(rel_paths, preserve_checked=preserve_checked, file_tokens=tokens)
        self._update_budget_meter()

    def _apply_open_project_result(self, res: OpenProjectResult) -> None:
        self.view.set_project_header(res.config.profile.name, res.config.profile.platform.value)
        self.view.set_tooltips_enabled(res.config.show_tooltips)
        self._apply_blacklist_to_tree(res.config.profile.blacklist)
        self.view.file_tree.watch_directory(Path(res.config.profile.root_path))
        self._apply_map_snapshot([e.rel_path for e in res.map_snapshot.entries], preserve_checked=False)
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
            self._update_wip_badge(wip_res.unwrap())
        self.view.set_status_text(f"Projekt {res.config.profile.name} pripravený.")

    def _apply_refresh_result(self, res: MapAndOverviewResult) -> None:
        self._apply_map_snapshot([e.rel_path for e in res.map_snapshot.entries], preserve_checked=True)
        self.view.set_status_text("Mapa projektu bola aktualizovaná.")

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
            self.container.pack_workflow.clear_screenshots()
            self.view.prompt_edit.screenshot_strip.clear_screenshots()
            self.view.file_tree.clear_selection()
        self.handle_refresh_map()
        should_review = (not self._auto_mode_enabled) or (not res.tests_passed) or res.repeated_error_detected
        if should_review:
            review_dlg = TurnReviewDialog(
                TurnReviewInput(
                    summary=res.parsed.delta.summary,
                    tests_passed=res.tests_passed,
                    test_details=res.error_output[:300] if res.error_output else "",
                    test_file_warnings=res.test_file_warnings,
                    diagnostics=(
                        f"Opakovaná chyba ({res.repeated_error_hash})" if res.repeated_error_detected else ""
                    ),
                ),
                parent=self.view,
            )
            review_dlg.exec()
            decision = review_dlg.decision_payload()
            if decision is not None and decision.outcome == "rollback":
                self.handle_undo()
            elif decision is not None and decision.new_prompt:
                self.view.prompt_edit.setPlainText(decision.new_prompt)

    def _apply_verify_result(self, res: VerifyResult) -> None:
        self._last_verify_result = res
        lines = [f"{'PASS' if tr.passed else 'FAIL'} | {tr.command} (exit={tr.exit_code})" for tr in res.test_results]
        if res.report.error_output:
            lines.append(res.report.error_output)
        self.view.set_test_output("\n".join(lines) or "Žiadne testy neboli nakonfigurované.", failed=not res.report.passed)
        self._update_wip_badge(res.wip_state)
        self.view.set_status_text("Testy dokončené." if res.report.passed else "Testy zlyhali.")

    def _update_wip_badge(self, state: RepoWipState) -> None:
        open_count = sum(1 for task in state.tasks if task.status.value != "done")
        failed_count = sum(1 for task in state.tasks if task.status.value == "test_failed")
        self.view.set_wip_badge(open_count, failed_count)
        if self._active_wip_dialog is not None:
            self._active_wip_dialog.set_tasks(self._to_dialog_tasks(state))

    def _refresh_wip_from_result(self, res: Result[RepoWipState]) -> None:
        if res.is_fail:
            self._show_error("Chyba WIP", res.error or "Aktualizácia WIP zlyhala.")
            return
        self._update_wip_badge(res.unwrap())

    def _show_error(self, title: str, message: str) -> None:
        _LOG.warning("%s: %s", title, message)
        QMessageBox.warning(self.view, title, message)
