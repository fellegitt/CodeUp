from __future__ import annotations
#FP: [V3|ui:C] | Radič udalostí hlavného okna prepájajúci icon-only GUI signály s workflow vrstvou.
# SLOC-EXCEPTION: main_window_controller
#FD: id=ui.main_window.events | triggers=open_project,pack_prompt,apply_from_clipboard,open_wip_dialog | inputs=AppContainer,MainWindowSignals | outputs=MainWindowView_updates

import logging
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog, QMessageBox

from src.bootstrap import AppContainer, build_app_container
from src.domain.enums import AiInteractionPhase, AiInteractionStatus, WipTaskStatus
from src.domain.models_patch import AttachedFileMeta
from src.domain.models_project import AiTargetProfile, build_ai_target_profile, deterministic_project_accent
from src.domain.models_wip import NORMAL_PRIORITY, WipEngineState
from src.domain.result import Result
from src.gui.components.browser_paster import BrowserPaster
from src.gui.components.clipboard_io import (
    ClipboardScanner,
    clean_clipboard_response_text,
    extract_contract_summary,
    read_ai_response_from_clipboard,
)
from src.gui.components.screenshot_strip import SCREENSHOT_DIR_REL, save_screenshot_webp
from src.gui.dialogs.about_dialog import AboutDialog
from src.gui.dialogs.settings_dialog import SettingsDialog
from src.gui.dialogs.test_runner_dialog import TestRunnerDialog
from src.gui.dialogs.turn_review_dialog import ReviewIdea, ReviewQuestion, TurnReviewDialog, TurnReviewInput
from src.gui.dialogs.wip_dialog import WipDialog, WipDialogTask
from src.gui.main_window.dialog_actions import open_instructions_dialog, open_settings_dialog
from src.gui.main_window.github_actions import configure_github_auto_sync, prompt_new_project
from src.gui.main_window.project_launcher import handle_project_run_finished, launch_project_with_monitoring, trigger_auto_fix_prompt
from src.gui.main_window.signals import BackgroundTaskResult, MainWindowSignals
from src.gui.main_window.tree_actions import add_pattern_to_blacklist, delete_project_entry, open_project_file, render_loop_console, send_runtime_errors_to_ai
from src.gui.main_window.view import MainWindowView
from src.workflows.loop_workflow import LoopResult
from src.workflows.pack_workflow import PackResult
from src.workflows.project_workflow import OpenProjectResult, ProjectMapSnapshot
from src.workflows.verify_workflow import VerifyResult

if TYPE_CHECKING:
    from src.background.task_runner import CancelToken
    from src.domain.models_project import BlacklistConfig, StoredProjectConfig

_LOG = logging.getLogger(__name__)
_AUTO_CONTINUE_SECONDS = 3
_AUTO_MAX_CONSECUTIVE_FAILURES = 3
_AUTO_MAX_ROUNDS = 10
type _BgPayload = OpenProjectResult | ProjectMapSnapshot | tuple[str, ...] | PackResult | LoopResult | VerifyResult | Path | str | bool


def _resolve_existing_binary_paths(raw_paths: tuple[str | Path, ...], project_root: Path) -> tuple[Path, ...]:
    resolved: list[Path] = []
    for item in raw_paths:
        path = Path(item.strip()) if isinstance(item, str) else item
        if isinstance(item, str) and not item.strip():
            continue
        candidate = path if path.is_absolute() else (project_root / path)
        if candidate.is_file():
            resolved.append(candidate)
    return tuple(resolved)


class MainWindowController:
    """Radič udalostí minimalistického hlavného okna bez priameho blokovania GUI."""

    def __init__(
        self,
        container: AppContainer,
        view: MainWindowView,
        signals: MainWindowSignals,
        browser_paster: BrowserPaster | None = None,
        clipboard_scanner: ClipboardScanner | None = None,
    ) -> None:
        self.container, self.view, self.signals = container, view, signals
        self._clipboard_scanner = clipboard_scanner or ClipboardScanner(parent=self.view)
        self._clipboard_scanner.contract_detected.connect(self._on_contract_detected)
        self._browser_paster = browser_paster or BrowserPaster(
            ignored_hwnd_provider=lambda: int(self.view.winId()),
            on_register_outgoing_hash=self._clipboard_scanner.register_outgoing_hash,
            parent=self.view,
        )
        self._browser_paster.status_changed.connect(self.view.set_status_text)
        self._browser_paster.manual_paste_required.connect(self._on_manual_paste_required)
        self._browser_paster.paste_completed.connect(self._on_paste_completed)
        self._active_wip_dialog: WipDialog | None = None
        self._active_test_dialog: TestRunnerDialog | None = None
        self._loading_ui_prefs = False
        self._auto_mode_enabled = True
        self._auto_continue_timer = QTimer(self.view)
        self._auto_continue_timer.setInterval(1000)
        self._auto_continue_timer.timeout.connect(self._on_auto_continue_tick)
        self._budget_debounce_timer = QTimer(self.view)
        self._budget_debounce_timer.setSingleShot(True)
        self._budget_debounce_timer.setInterval(300)
        self._budget_debounce_timer.timeout.connect(self._update_budget_meter)
        self._github_sync_timer = QTimer(self.view)
        self._github_sync_timer.timeout.connect(self._on_github_auto_sync_tick)
        self._reset_session_state()
        self._wire_signals()

    def _reset_session_state(self) -> None:
        self._last_test_targets: tuple[str, ...] = ()
        self._last_verify_result: VerifyResult | None = None
        self._round_number = 1
        self._last_scanned_clipboard = ""
        self._auto_round_count = self._auto_consecutive_failures = self._auto_countdown_remaining = 0
        self._budget_generation = self._active_bg_ops = 0
        self._auto_continue_timer.stop()
        self._budget_debounce_timer.stop()
        self._github_sync_timer.stop()

    def _wire_signals(self) -> None:
        s = self.signals
        for sig, slot in (
            (s.create_project_requested, self.handle_create_project),
            (s.open_project_requested, self.handle_open_project),
            (s.remove_recent_project_requested, self.handle_remove_recent_project),
            (s.auto_continue_cancelled, self._cancel_auto_continue),
            (s.auto_continue_now_requested, self._trigger_auto_continue_now),
            (s.refresh_map_requested, self.handle_refresh_map),
            (s.pack_requested, self.handle_pack),
            (s.retry_paste_requested, self.handle_retry_paste),
            (s.apply_clipboard_requested, self.handle_apply_from_clipboard),
            (s.undo_requested, self.handle_undo),
            (s.run_tests_requested, self.handle_run_all_tests),
            (s.github_publish_requested, self.handle_publish_github),
            (s.test_progress_updated, self._on_test_progress_updated),
            (s.prepare_fix_prompt_requested, self.handle_prepare_fix_prompt),
            (s.cancel_background_requested, self.handle_cancel_background),
            (s.open_wip_dialog_requested, self.handle_open_wip_dialog),
            (s.open_instructions_dialog_requested, self.handle_open_instructions_dialog),
            (s.open_settings_dialog_requested, self.handle_open_settings_dialog),
            (s.open_about_dialog_requested, self.handle_open_about_dialog),
            (s.screenshot_pasted, self.handle_screenshot_pasted),
            (s.screenshot_removed, self.handle_screenshot_removed),
            (s.background_result_ready, self._on_background_result),
            (s.budget_result_ready, self._on_budget_result),
        ):
            sig.connect(slot)
        self.view.file_tree.selection_changed.connect(lambda _f: self._budget_debounce_timer.start())
        self.view.prompt_edit.textChanged.connect(self._budget_debounce_timer.start)
        self._wire_ui_persistence_signals()
        self._wire_wip_widget(self.view.wip_panel)

    def _wire_wip_widget(self, wp: object) -> None:
        lw = self.container.loop_workflow
        wp.add_task_requested.connect(lambda t, c: self._refresh_wip_from_result(lw.add_engine_task(t, c)))  # type: ignore[attr-defined]
        wp.add_task_full_requested.connect(lambda t, c, n, p: self._refresh_wip_from_result(lw.add_engine_task(t, c, n, p)))  # type: ignore[attr-defined]
        wp.edit_task_requested.connect(lambda tid, t, c, n, p: self._refresh_wip_from_result(lw.update_engine_task(tid, t, c, n, p)))  # type: ignore[attr-defined]
        wp.toggle_priority_requested.connect(lambda tid: self._refresh_wip_from_result(lw.toggle_engine_task_priority(tid)))  # type: ignore[attr-defined]
        wp.delete_task_requested.connect(lambda tid: self._refresh_wip_from_result(lw.delete_engine_task(tid)))  # type: ignore[attr-defined]
        wp.clear_done_requested.connect(lambda: self._refresh_wip_from_result(lw.clear_done_engine_tasks()))  # type: ignore[attr-defined]
        wp.close_awaiting_requested.connect(self._on_wip_close_awaiting)  # type: ignore[attr-defined]

    def _wire_ui_persistence_signals(self) -> None:
        v, s = self.view, self.signals
        for sig in (v.prompt_target_combo.currentIndexChanged, v.copy_as_text_check.toggled, v.right_sidebar.toggled, v.nav_group.idClicked):
            sig.connect(lambda _x=None: self._persist_ui_preferences())
        for spl in (v.splitter, v.center_splitter):
            spl.splitterMoved.connect(lambda _p, _i: self._persist_ui_preferences())
        v.file_tree.blacklist_pattern_requested.connect(lambda p: add_pattern_to_blacklist(self.container.project_workflow, p, self._apply_blacklist_to_tree, v.set_status_text, self.handle_refresh_map, self._show_error))
        v.file_tree.open_file_requested.connect(lambda p: open_project_file(v, self.container.project_root, p, self._show_error))
        v.file_tree.delete_path_requested.connect(lambda p, d: delete_project_entry(v, self.container.project_workflow, p, d, v.set_status_text, self.handle_refresh_map, self._show_error))
        for sig, slot in ((s.run_project_requested, self.handle_run_project), (s.fix_runtime_errors_requested, lambda: send_runtime_errors_to_ai(self.container, v, self.handle_pack)), (s.project_log_ready, v.tests_panel.append_console_line), (s.project_run_finished, lambda c, k, o: handle_project_run_finished(self.container, v, c, k, o, self.handle_pack)), (v.tests_panel.run_requested, self.handle_run_all_tests), (v.tests_panel.cancel_requested, self.handle_cancel_background), (v.tests_panel.fix_requested, self.handle_prepare_fix_prompt)):
            sig.connect(slot)

    def initialize_project(self) -> None:
        self._submit_bg("open_project", lambda _t: self.container.project_workflow.open_project(), "Načítavam projekt...")

    def handle_create_project(self) -> None:
        if (payload := prompt_new_project(self.view, self.container.project_workflow, show_tooltips=self._resolve_show_tooltips())) is None:
            return
        self._submit_bg(
            "create_project",
            lambda _t: self.container.project_workflow.create_project(
                payload.parent_dir, payload.name, create_venv=payload.create_venv, create_git=payload.create_git,
            ),
            f"Vytváram projekt {payload.name}...",
        )

    def handle_publish_github(self) -> None:
        self._submit_bg("github_publish", lambda _t: self.container.project_workflow.publish_to_github(), "Publikujem projekt na GitHub...")

    def _configure_github_auto_sync(self) -> None:
        configure_github_auto_sync(self.container.project_workflow, self._github_sync_timer)

    def _on_github_auto_sync_tick(self) -> None:
        if self._active_bg_ops > 0:
            return
        self._submit_bg("github_sync", lambda _t: self.container.project_workflow.sync_github_changes(), "Auto-publish zmien na GitHub...")

    def handle_open_project(self, directory: str | bool = "") -> None:
        raw_dir = directory if isinstance(directory, str) else ""
        chosen = raw_dir.strip() or QFileDialog.getExistingDirectory(self.view, "Vyberte koreňový priečinok projektu")
        if not chosen:
            return
        self._clipboard_scanner.stop()
        self._auto_continue_timer.stop()
        self.view.hide_auto_continue_banner()
        self.view.file_tree.stop_watching()
        self.container.task_runner.shutdown(wait=True)
        self._reset_session_state()
        self.view.set_undo_count(0)
        self.view.set_test_output("", failed=False)
        self.container = build_app_container(Path(chosen), app_state_path=self.container.project_workflow.app_state_path())
        self.initialize_project()

    def handle_remove_recent_project(self, directory: str) -> None:
        raw_dir = directory.strip()
        if not raw_dir:
            return
        res = self.container.project_workflow.remove_recent_project(Path(raw_dir))
        if res.is_fail:
            self._show_error("Projekty", res.error or "Odstránenie projektu zo zoznamu zlyhalo.")
            return
        state = res.unwrap()
        if state is None:
            return
        colors = {p: deterministic_project_accent(p) for p in state.recent_projects}
        self.view.set_recent_projects(state.recent_projects, current_path=state.last_project_path, project_colors=colors)
        self.view.set_status_text(f"Projekt odstránený zo zoznamu: {Path(raw_dir).name}")

    def _pause_auto_mode(self, reason: str) -> None:
        self._auto_continue_timer.stop()
        self.view.hide_auto_continue_banner()
        self.view.set_status_text(reason)

    def _start_auto_continue(self) -> None:
        self._auto_countdown_remaining = _AUTO_CONTINUE_SECONDS
        self.view.show_auto_continue_banner(self._auto_countdown_remaining)
        self._auto_continue_timer.start()

    def _cancel_auto_continue(self) -> None:
        self._pause_auto_mode("Automatické pokračovanie bolo zrušené.")

    def _trigger_auto_continue_now(self) -> None:
        self._auto_continue_timer.stop()
        self.view.hide_auto_continue_banner()
        self._auto_round_count += 1
        self.handle_pack()

    def _on_auto_continue_tick(self) -> None:
        self._auto_countdown_remaining -= 1
        if self._auto_countdown_remaining <= 0:
            self._trigger_auto_continue_now()
            return
        self.view.show_auto_continue_banner(self._auto_countdown_remaining)

    def _evaluate_auto_stop_reason(self, res: LoopResult) -> str:
        if res.repeated_error_detected:
            return f"Detekované 2 zhodné error_hash chyby po sebe ({res.repeated_error_hash})."
        if not res.tests_passed and not res.wip_state.pending_need_files:
            return "Testy zlyhali."
        if res.parsed is not None and res.parsed.delta.questions:
            return "AI položila otázky vyžadujúce odpoveď."
        if not res.wip_state.pending_need_files and not any(t.status != WipTaskStatus.DONE for t in res.wip_state.tasks):
            return "WIP je prázdny (žiadne otvorené úlohy)."
        if self._auto_consecutive_failures >= _AUTO_MAX_CONSECUTIVE_FAILURES:
            return f"Dosiahnutý limit {_AUTO_MAX_CONSECUTIVE_FAILURES} zlyhaní po sebe."
        if self._auto_round_count >= _AUTO_MAX_ROUNDS:
            return f"Dosiahnutý limit {_AUTO_MAX_ROUNDS} automatických kôl."
        return ""

    def handle_refresh_map(self) -> None:
        self._submit_bg("refresh_map", lambda _t: self.container.project_workflow.refresh_map(), "Obnovujem mapu projektu...")

    def handle_screenshot_pasted(self, data: bytes, filename: str) -> None:
        result = save_screenshot_webp(data, filename, self.container.project_root / SCREENSHOT_DIR_REL)
        self.view.prompt_edit.add_screenshot_preview(result.saved_path)
        if result.error_message:
            self._show_error("Screenshot", result.error_message)
            self.view.set_status_text(result.error_message)
            return
        self.view.set_status_text(f"Priložený WebP screenshot {result.saved_path.name}.")

    def handle_screenshot_removed(self, filename: str) -> None:
        res = self.container.pack_workflow.delete_screenshot(filename)
        if res.is_fail:
            self._show_error("Screenshot", res.error or "Odstránenie screenshotu zlyhalo.")
            return
        self.view.prompt_edit.set_screenshots(self.container.pack_workflow.list_screenshots().unwrap_or(()))
        self.view.set_status_text(f"Odstránený screenshot {filename}.")

    def handle_pack(self) -> None:
        prompt, selected, shots = self.view.prompt_edit.toPlainText(), self.view.file_tree.checked_files(), self.view.prompt_edit.screenshots()
        self._submit_bg("pack", lambda _t: self.container.pack_workflow.pack_prompt(prompt, selected, False, False, screenshot_paths=shots), "Balím prompt...")

    def handle_apply_from_clipboard(self) -> None:
        clip_res = read_ai_response_from_clipboard()
        if clip_res.is_fail:
            err = clip_res.error or "Schránka neobsahuje text."
            self._log_interaction(phase=AiInteractionPhase.RESPONSE_RECEIVE, status=AiInteractionStatus.FAILED, error_code=clip_res.error_code or "CLIPBOARD_ERROR", error_message=err, metadata=(("source", "clipboard_manual"),))
            self._show_error("Schránka", err)
            return
        raw = clip_res.unwrap()
        self._log_interaction(phase=AiInteractionPhase.RESPONSE_RECEIVE, status=AiInteractionStatus.OK, response_text=raw, result_summary=f"Prijatá AI odpoveď ({len(raw)} znakov).", metadata=(("source", "clipboard_manual"),))
        self._clipboard_scanner.mark_processed(raw)
        self.view.switch_to_tests_tab()
        self.view.tests_panel.set_console_output("Aplikujem transakciu zo schránky...", summary="Aplikujem patch...")
        self._submit_bg("apply", lambda _t: self.container.loop_workflow.execute_round(raw), "Aplikujem transakciu...")

    def handle_undo(self) -> None:
        res = self.container.loop_workflow.rollback()
        if res.is_fail:
            self._show_error("Rollback zlyhal", res.error or "Nie je dostupná žiadna záloha.")
            return
        self.view.set_undo_count(self.container.loop_workflow.backup_count())
        if (wr := self.container.loop_workflow.load_wip_engine_state()).is_ok:
            self._update_wip_badge(wr.unwrap())
        self.view.set_status_text(f"Rollback obnovil {len(res.unwrap())} súborov.")
        self.handle_refresh_map()

    def handle_prepare_fix_prompt(self) -> None:
        engine_res = self.container.loop_workflow.load_wip_engine_state()
        tasks = tuple(t for t in engine_res.unwrap().tasks if t.status == WipTaskStatus.TEST_FAILED) if engine_res.is_ok else ()
        failed_tests = self._last_verify_result.report.failed_tests if self._last_verify_result else ()
        files = self.container.verify_workflow.collect_failed_files(self._last_test_targets, tasks, failed_tests)
        self.view.file_tree.set_checked_files(files)
        self.view.prompt_edit.setPlainText(self.container.verify_workflow.build_fix_prompt(tasks, self._last_verify_result, self.view.test_output_edit.toPlainText()))
        self.view.set_status_text("Opravný prompt a zlyhané súbory boli pripravené.")

    def handle_retry_paste(self) -> None:
        self.view.set_retry_paste_enabled(False)
        self.handle_pack()

    def handle_cancel_background(self) -> None:
        self.container.task_runner.cancel_all()
        self._active_bg_ops = 0
        self.view.set_busy(False, "Úloha na pozadí bola zrušená.")

    def _to_dialog_tasks(self, state: WipEngineState) -> list[WipDialogTask]:
        return [WipDialogTask(t.id, t.title, t.status.value, t.priority > NORMAL_PRIORITY, t.done_criteria, t.note, t.files) for t in state.tasks]

    def handle_open_wip_dialog(self) -> None:
        wip_res = self.container.loop_workflow.load_wip_engine_state()
        dlg = WipDialog(tasks=self._to_dialog_tasks(wip_res.unwrap()) if wip_res.is_ok else [], show_tooltips=self._resolve_show_tooltips(), parent=self.view)
        self._wire_wip_widget(dlg)
        self._active_wip_dialog = dlg
        dlg.exec()
        self._active_wip_dialog = None

    def _on_wip_close_awaiting(self, task_id: str) -> None:
        res = self.container.loop_workflow.manually_close_awaiting_test(task_id)
        if res.is_fail:
            self._show_error("Ručné uzavretie zlyhalo", res.error or f"Úlohu {task_id} sa nepodarilo uzavrieť.")
            return
        self._update_wip_badge(res.unwrap())
        self.signals.manual_close_wip_requested.emit(task_id)
        self.view.set_status_text(f"Úloha {task_id} bola ručne uzavretá (done).")

    def handle_open_instructions_dialog(self) -> None:
        open_instructions_dialog(
            self.view,
            self.container.project_workflow,
            lambda: (self._update_budget_meter(), self.view.set_status_text("Inštrukcie boli uložené.")),
            self._show_error,
        )

    def handle_open_about_dialog(self) -> None:
        AboutDialog(show_tooltips=self._resolve_show_tooltips(), parent=self.view).exec()

    def handle_open_settings_dialog(self) -> None:
        open_settings_dialog(self.view, self.container.project_workflow, self._apply_saved_settings, self._show_error, dialog_cls=SettingsDialog)

    def _apply_global_appearance(self) -> None:
        g_res = self.container.project_workflow.load_global_config()
        if g_res.is_ok:
            cfg = g_res.unwrap()
            self.view.apply_appearance(cfg.appearance)
            self._loading_ui_prefs = True
            try:
                self.view.apply_ui_preferences(cfg.ui_prefs)
            finally:
                self._loading_ui_prefs = False

    def _persist_ui_preferences(self) -> None:
        if self._loading_ui_prefs:
            return
        g_res = self.container.project_workflow.load_global_config()
        if g_res.is_fail:
            return
        updated = replace(g_res.unwrap(), ui_prefs=self.view.collect_ui_preferences())
        self.container.project_workflow.save_global_config(updated)

    def _apply_saved_settings(self, saved_cfg: StoredProjectConfig, show_tooltips: bool) -> None:
        self._apply_global_appearance()
        self._configure_github_auto_sync()
        self.view.set_project_header(saved_cfg.profile.name, saved_cfg.profile.platform.value)
        self._refresh_recent_projects_menu(saved_cfg.profile.root_path, saved_cfg.profile.accent_color)
        self._apply_blacklist_to_tree(saved_cfg.profile.blacklist)
        self.view.set_tooltips_enabled(show_tooltips)
        self._update_budget_meter()
        self.view.set_status_text("Nastavenia projektu boli uložené.")
        self.handle_refresh_map()

    def handle_run_project(self) -> None:
        launch_project_with_monitoring(self.container, self.view, self.signals, lambda st, err, files: trigger_auto_fix_prompt(self.container, self.view, st, err, files, self.handle_pack))

    def handle_run_all_tests(self) -> None:
        self.view.switch_to_tests_tab()
        self.view.tests_panel.start_run("Spúšťam testy projektu...")
        self._active_test_dialog = None
        self._submit_bg(
            "verify",
            lambda tok: self.container.verify_workflow.verify_all_streaming(on_progress=self.signals.test_progress_updated.emit, cancel_token=tok),
            "Spúšťam testy projektu...",
        )

    def _on_test_progress_updated(self, event: object) -> None:
        self.view.tests_panel.update_progress(event)  # type: ignore[arg-type]
        if self._active_test_dialog is not None:
            self._active_test_dialog.update_progress(event)  # type: ignore[arg-type]
        pct = event.percent  # type: ignore[attr-defined]
        failed = event.failed_count  # type: ignore[attr-defined]
        if event.total_count > 0 or pct > 0:  # type: ignore[attr-defined]
            self.view.task_progress_bar.setRange(0, 100)
            self.view.task_progress_bar.setValue(pct)
            self.view.set_status_text(f"Testy: {pct} % | zlyhané: {failed}")

    def _on_contract_detected(self, raw: str) -> None:
        cleaned = clean_clipboard_response_text(raw)
        self._last_scanned_clipboard = cleaned
        self._log_interaction(phase=AiInteractionPhase.RESPONSE_RECEIVE, status=AiInteractionStatus.OK, response_text=cleaned, result_summary=f"Skener zachytil AI odpoveď ({len(cleaned)} znakov).", metadata=(("source", "clipboard_scanner"), ("auto_mode", str(self._auto_mode_enabled).lower())))
        if not self._auto_mode_enabled:
            summary = extract_contract_summary(cleaned)
            if QMessageBox.question(self.view, "Zachytená AI odpoveď", f"Rozpoznaná odpoveď:\n\n{summary}\n\nAplikovať teraz?") != QMessageBox.StandardButton.Yes:
                self._log_interaction(phase=AiInteractionPhase.RESPONSE_RECEIVE, status=AiInteractionStatus.SKIPPED, result_summary="Používateľ odmietol aplikovať zachytenú AI odpoveď.", metadata=(("source", "clipboard_scanner"),))
                return
        self._submit_bg("clipboard_apply", lambda _t: self.container.loop_workflow.execute_round(cleaned), "Spracúvam AI odpoveď zo schránky...")

    def _apply_blacklist_to_tree(self, blacklist: BlacklistConfig) -> None:
        self.view.file_tree.set_blacklist_patterns(files=blacklist.files, dirs=blacklist.dirs, extensions=blacklist.normalized_extensions())

    def resolve_target_profile(self) -> AiTargetProfile:
        target = self.view.selected_prompt_target()
        cfg = self.container.project_workflow.load_config()
        if cfg.is_fail:
            return build_ai_target_profile(target)
        cfg_val = cfg.unwrap()
        base = build_ai_target_profile(target, gemini_url=cfg_val.gemini_url, ai_studio_url=cfg_val.ai_studio_url)
        g_res = self.container.project_workflow.load_global_config()
        return replace(base, paste_delay_ms=g_res.unwrap().paste_delay_ms) if g_res.is_ok else base

    def confirm_and_open_next_prompt(self, raw_payload: str) -> None:
        summary = extract_contract_summary(raw_payload)
        if QMessageBox.question(self.view, "Pokračovať ďalším promptom?", f"Odpoveď spracovaná:\n\n{summary}\n\nOtvoriť ďalšie kolo?") == QMessageBox.StandardButton.Yes:
            self.handle_pack()

    def _on_manual_paste_required(self, message: str) -> None:
        self.view.set_retry_paste_enabled(True)
        self.view.set_status_text(message)
        self._log_interaction(phase=AiInteractionPhase.PROMPT_SEND_BROWSER, status=AiInteractionStatus.FAILED, error_code="MANUAL_PASTE_REQUIRED", error_message=message)
        self._show_error("Manuálne vloženie", message)

    def _on_paste_completed(self, message: str) -> None:
        self.view.set_retry_paste_enabled(False)
        self.view.set_status_text(message)
        self._log_interaction(phase=AiInteractionPhase.PROMPT_SEND_BROWSER, status=AiInteractionStatus.OK, result_summary=message)

    def shutdown(self) -> None:
        self._clipboard_scanner.stop()
        self._browser_paster.cancel()
        self._auto_continue_timer.stop()
        self._budget_debounce_timer.stop()
        self._github_sync_timer.stop()
        self.view.file_tree.stop_watching()
        self.container.task_runner.shutdown(wait=True)

    def _submit_bg[T](self, op_name: str, fn: Callable[[CancelToken], Result[T]], busy_text: str) -> None:
        self._active_bg_ops += 1
        self.view.set_busy(True, busy_text)
        self.container.task_runner.submit(fn, on_done=lambda res: self.signals.background_result_ready.emit(BackgroundTaskResult(op_name=op_name, result=res)))

    def _handle_bg_failure(self, op_name: str, err_msg: str) -> None:
        if op_name in ("apply", "clipboard_apply", "pack", "verify"):
            self._auto_consecutive_failures += 1
            if self._auto_mode_enabled:
                self._pause_auto_mode(f"Auto pokračovanie pozastavené: chyba {op_name} ({err_msg}).")
        if op_name == "verify":
            self.view.tests_panel.set_finished(None, error_message=err_msg)
            if self._active_test_dialog is not None:
                self._active_test_dialog.set_finished(None, error_message=err_msg)
        self.view.set_status_text(err_msg)
        self._show_error("Operácia zlyhala", err_msg)

    def _on_background_result(self, bg_result: BackgroundTaskResult) -> None:
        self._active_bg_ops = max(0, self._active_bg_ops - 1)
        op_name, result = bg_result.op_name, bg_result.result
        try:
            if result.is_fail:
                self._handle_bg_failure(op_name, result.error or "Operácia zlyhala.")
                return
            match payload := result.unwrap():
                case OpenProjectResult():
                    self._apply_open_project_result(payload)
                case ProjectMapSnapshot():
                    self._apply_map_snapshot([e.rel_path for e in payload.entries], preserve_checked=True)
                    self.view.set_status_text("Mapa projektu bola aktualizovaná.")
                case PackResult():
                    self._apply_pack_result(payload)
                case LoopResult():
                    review_shown = self._apply_loop_result(payload)
                    if op_name == "clipboard_apply" and not review_shown and not self._auto_mode_enabled and payload.tests_passed and not payload.repeated_error_detected:
                        self.confirm_and_open_next_prompt(self._last_scanned_clipboard)
                case VerifyResult():
                    self._apply_verify_result(payload)
                case Path() if op_name == "create_project":
                    self.view.set_status_text(f"Projekt vytvorený: {payload}")
                    self.handle_open_project(str(payload))
                case str() if op_name == "github_publish":
                    self.view.set_status_text(payload)
                case bool() if op_name == "github_sync":
                    self.view.set_status_text("Auto-publish na GitHub dokončený." if payload else "GitHub: žiadne nové zmeny.")
        finally:
            if self._active_bg_ops == 0:
                self.view.set_busy(False)

    def _update_budget_meter(self) -> None:
        self._budget_generation += 1
        gen, selected, header = self._budget_generation, self.view.file_tree.checked_files(), self.view.prompt_edit.toPlainText()
        def _compute(_token: CancelToken) -> Result[tuple[int, int, str, str]]:
            est = self.container.pack_workflow.estimate_budget(header, selected)
            ratio = (est.used_tokens / est.max_tokens) if est.max_tokens > 0 else 0.0
            lvl = "danger" if ratio > 1.0 else ("warning" if ratio >= 0.8 else "normal")
            return Result.ok((gen, est.used_tokens, f"{len(selected)} súborov | {est.used_tokens} / {est.max_tokens} tok", lvl))
        self.container.task_runner.submit(_compute, on_done=self.signals.budget_result_ready.emit)

    def _on_budget_result(self, res: Result[tuple[int, int, str, str]]) -> None:
        if res.is_ok and (data := res.unwrap())[0] == self._budget_generation:
            self.view.file_tree.set_budget_status(data[2], level=data[3])
            self.view.set_token_badge(data[1], data[2])

    def _apply_map_snapshot(self, rel_paths: list[str], preserve_checked: bool) -> None:
        tree_files = list(self.container.project_workflow.list_tree_files()) or rel_paths
        self.view.file_tree.set_files(tree_files, preserve_checked=preserve_checked, file_tokens=self.container.pack_workflow.estimate_file_tokens(tree_files))
        self._update_budget_meter()

    def _apply_open_project_result(self, res: OpenProjectResult) -> None:
        prof = res.config.profile
        self._apply_global_appearance()
        self._configure_github_auto_sync()
        self.view.set_project_header(prof.name, prof.platform.value)
        self.view.set_tooltips_enabled(res.config.show_tooltips)
        self._apply_blacklist_to_tree(prof.blacklist)
        self.view.file_tree.watch_directory(Path(prof.root_path))
        self._apply_map_snapshot([e.rel_path for e in res.map_snapshot.entries], preserve_checked=False)
        self.view.set_undo_count(self.container.loop_workflow.backup_count())
        self._clipboard_scanner.start()
        if (st := self.container.loop_workflow.check_startup_transaction()).is_ok and st.unwrap().has_issue:
            self._clipboard_scanner.stop()
            self._show_error("Neukončená transakcia", st.unwrap().message)
        self._refresh_recent_projects_menu(prof.root_path, prof.accent_color)
        self.view.prompt_edit.set_screenshots(self.container.pack_workflow.list_screenshots().unwrap_or(()))
        if (wr := self.container.loop_workflow.load_wip_engine_state()).is_ok:
            self._update_wip_badge(wr.unwrap())
        if self.container.error_log_repo is not None:
            self.view.set_runtime_error_count(len(self.container.error_log_repo.load_entries().unwrap_or(())))
        self.view.set_status_text(f"Projekt {prof.name} pripravený.")

    def _refresh_recent_projects_menu(self, root_path: str, accent_color: str) -> None:
        self.container.project_workflow.prune_missing_recent_projects()
        rec = self.container.project_workflow.record_recent_project()
        if rec.is_fail or (state := rec.unwrap()) is None:
            return
        colors = {p: (accent_color if p == root_path else deterministic_project_accent(p)) for p in state.recent_projects}
        self.view.set_recent_projects(state.recent_projects, current_path=state.last_project_path, project_colors=colors)

    def _to_attached_meta(self, paths: tuple[Path, ...]) -> tuple[AttachedFileMeta, ...]:
        root = self.container.project_root.resolve()
        items: list[AttachedFileMeta] = []
        for path in paths:
            try:
                rel = path.resolve().relative_to(root).as_posix()
            except ValueError:
                rel = path.as_posix() or path.name
            items.append(AttachedFileMeta(rel_path=rel or path.name, size_bytes=path.stat().st_size if path.is_file() else 0))
        return tuple(items)

    def _log_interaction(self, *, phase: AiInteractionPhase, status: AiInteractionStatus, **kwargs: object) -> None:
        self.container.pack_workflow.log_ui_interaction(
            phase=phase, run_id=f"ui-round-{self._round_number}", round_number=self._round_number, status=status, **kwargs,  # type: ignore[arg-type]
        )

    def _apply_pack_result(self, res: PackResult) -> None:
        if res.wip_state is not None:
            self._update_wip_badge(res.wip_state)
        profile = self.resolve_target_profile()
        if self.view.copy_as_text_check.isChecked():
            payload_text = "\n\n".join(part.content for part in res.bundle.parts)
            self._clipboard_scanner.register_outgoing_text(payload_text)
            paste_res = self._browser_paster.start_paste(profile, text=payload_text)
            phase, files, summary = AiInteractionPhase.PROMPT_SEND_CLIPBOARD, res.written_paths, f"Odoslaný prompt cez schránku ({len(res.bundle.parts)} častí, {len(payload_text)} znakov)."
        else:
            files = (*res.written_paths, *res.screenshot_paths, *_resolve_existing_binary_paths(res.attached_binary_files, self.container.project_root))
            paste_res = self._browser_paster.start_paste(profile, file_paths=files)
            phase, summary = AiInteractionPhase.PROMPT_SEND_BROWSER, f"Spustené vloženie {len(files)} súborov do prehliadača."
        self._log_interaction(
            phase=phase, status=AiInteractionStatus.OK if paste_res.is_ok else AiInteractionStatus.FAILED,
            attached_files=self._to_attached_meta(files), result_summary=summary,
            error_code="" if paste_res.is_ok else (paste_res.error_code or "PASTE_START_FAILED"),
            error_message="" if paste_res.is_ok else (paste_res.error or "Vloženie balíka zlyhalo."),
            metadata=(("target", profile.name),),
        )
        if paste_res.is_fail:
            self.view.set_retry_paste_enabled(True)
            self._show_error("Otvorenie prehliadača", paste_res.error or "Vloženie balíka zlyhalo.")

    def _resolve_show_tooltips(self) -> bool:
        cfg_res = self.container.project_workflow.load_config()
        return cfg_res.unwrap().show_tooltips if cfg_res.is_ok else True

    def _run_turn_review_dialog(self, res: LoopResult, summary_text: str, auto_stop_reason: str) -> None:
        diag = auto_stop_reason or (f"Opakovaná chyba ({res.repeated_error_hash})" if res.repeated_error_detected else "")
        closed = tuple(t.id for t in res.parsed.delta.tasks if t.status.strip().lower() == WipTaskStatus.DONE.value) if res.parsed else ()
        qs = tuple(ReviewQuestion(q.question_id, q.prompt, q.question_type, q.options) for q in res.wip_state.questions if not q.resolved)
        ideas = tuple(ReviewIdea(i.idea_id, i.category, i.title, i.description) for i in res.wip_state.ideas if i.status not in ("approved", "rejected"))
        dlg = TurnReviewDialog(
            TurnReviewInput(summary_text, res.tests_passed, (res.error_output or "")[:300], closed, res.test_file_warnings, res.wip_state.stagnation_rounds, diag, qs, ideas),
            show_tooltips=self._resolve_show_tooltips(), parent=self.view,
        )
        dlg.exec()
        if (dec := dlg.decision_payload()) is None:
            return
        if dec.answers or dec.idea_decisions:
            sr = self.container.loop_workflow.apply_turn_review_decisions(dec.answers, dec.idea_decisions)
            self._update_wip_badge(sr.unwrap()) if sr.is_ok else self._show_error("Chyba WIP", sr.error or "Uloženie rozhodnutí zlyhalo.")
        if dec.outcome == "rollback":
            self.handle_undo()
        elif dec.outcome == "continue":
            if dec.new_prompt:
                self.view.prompt_edit.setPlainText(dec.new_prompt)
            self.handle_pack()

    def _apply_loop_result(self, res: LoopResult) -> bool:
        if res.parsed is not None:
            self._last_test_targets = res.parsed.delta.tests
        round_lbl = res.parsed.delta.round if res.parsed else max(1, res.next_round - 1)
        summary = res.parsed.delta.summary if res.parsed else f"Chyba patchu ({res.error_code}): {res.error_output[:160]}"
        self._round_number = res.next_round
        self.view.set_undo_count(self.container.loop_workflow.backup_count())
        self._update_wip_badge(res.wip_state)
        if res.test_file_warnings:
            self._show_error("Upozornenie na zmenu testov", "\n".join(res.test_file_warnings))
        self._auto_consecutive_failures = 0 if res.tests_passed else self._auto_consecutive_failures + 1
        if res.repeated_error_detected:
            self._clipboard_scanner.stop()
            self._show_error("Opakovaná chyba", f"Detekované 2 zhodné chyby po sebe (error_hash={res.repeated_error_hash}). Automatika zastavená.")
        stop_reason = self._evaluate_auto_stop_reason(res) if self._auto_mode_enabled else ""
        if stop_reason and not res.auto_repair_needed:
            self._pause_auto_mode(f"Auto režim zastavený: {stop_reason}")
        p = res.planned
        status_msg = (
            f"Kolo {round_lbl}: +{len(p.created_files)}/~{len(p.modified_files)}/-{len(p.deleted_files)} | testy {'prešli' if res.tests_passed else 'ZLYHALI'}."
            if p else f"Kolo {round_lbl}: patch zlyhal ({res.error_code or 'PATCH_ERROR'})."
        )
        render_loop_console(self.view, res, round_lbl, status_msg)
        if res.tests_passed:
            self.container.pack_workflow.clear_screenshots()
            self.view.prompt_edit.screenshot_strip.clear_screenshots()
            self.view.file_tree.clear_selection()
        self.handle_refresh_map()
        if res.auto_repair_needed and not res.repeated_error_detected:
            affected = res.pending_repair.affected_files if res.pending_repair else ()
            self._submit_bg("pack", lambda _t: self.container.pack_workflow.pack_prompt("", affected, False, False, screenshot_paths=(), is_manual_round=False), "Automatická oprava: balím opravný balík...")
            return True
        if self._auto_mode_enabled and not stop_reason:
            self._start_auto_continue()
        should_review = (not self._auto_mode_enabled) or bool(stop_reason) or (not res.tests_passed and not res.wip_state.pending_need_files) or res.repeated_error_detected
        if should_review:
            self._run_turn_review_dialog(res, summary, stop_reason)
        return should_review

    def _apply_verify_result(self, res: VerifyResult) -> None:
        self._last_verify_result = res
        lines = [f"{'PASS' if tr.passed else 'FAIL'} | {tr.command} (exit={tr.exit_code})" for tr in res.test_results]
        if res.report.error_output:
            lines.append(res.report.error_output)
        self.view.set_test_output("\n".join(lines) or "Žiadne testy neboli nakonfigurované.", failed=not res.report.passed)
        self.view.tests_panel.set_finished(res)
        if self._active_test_dialog is not None:
            self._active_test_dialog.set_finished(res)
        self._update_wip_badge(res.wip_state)
        if not res.report.passed and self._auto_mode_enabled:
            self._auto_consecutive_failures += 1
            self._pause_auto_mode("Auto pokračovanie pozastavené: verifikačné testy zlyhali.")
            return
        self.view.set_status_text("Testy dokončené." if res.report.passed else "Testy zlyhali.")

    def _update_wip_badge(self, state: WipEngineState) -> None:
        self.view.set_wip_badge(
            sum(1 for t in state.tasks if t.status != WipTaskStatus.DONE),
            sum(1 for t in state.tasks if t.status == WipTaskStatus.TEST_FAILED),
        )
        tasks = self._to_dialog_tasks(state)
        self.view.wip_panel.set_tasks(tasks)
        if self._active_wip_dialog is not None:
            self._active_wip_dialog.set_tasks(tasks)

    def _refresh_wip_from_result(self, res: Result[WipEngineState]) -> None:
        self._update_wip_badge(res.unwrap()) if res.is_ok else self._show_error("Chyba WIP", res.error or "Aktualizácia WIP zlyhala.")

    def _show_error(self, title: str, message: str) -> None:
        _LOG.warning("%s: %s", title, message)
        QTimer.singleShot(0, lambda t=title, m=message: QMessageBox.warning(self.view, t, m))
