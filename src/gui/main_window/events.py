from __future__ import annotations
#FP: [V3|ui:C] | Radič udalostí minimalistického hlavného okna prepájajúci GUI signály s workflow vrstvou.
#FD: id=ui.main_window.events | triggers=open_project,pack_prompt,apply_from_clipboard,open_wip_dialog | inputs=AppContainer,MainWindowSignals | outputs=MainWindowView_updates

import logging
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog, QMessageBox

from src.bootstrap import AppContainer, build_app_container
from src.domain.enums import WipTaskStatus
from src.domain.models_project import (
    AiTargetProfile,
    build_ai_target_profile,
    deterministic_project_accent,
)
from src.domain.models_wip import NORMAL_PRIORITY, WipEngineState
from src.domain.result import Result
from src.gui.components.browser_paster import BrowserPaster
from src.gui.components.clipboard_io import (
    ClipboardScanner,
    extract_contract_summary,
    read_ai_response_from_clipboard,
)
from src.gui.components.screenshot_strip import SCREENSHOT_DIR_REL, save_screenshot_webp
from src.gui.dialogs.settings_dialog import SettingsDialog
from src.gui.dialogs.test_runner_dialog import TestRunnerDialog
from src.gui.dialogs.turn_review_dialog import (
    ReviewIdea,
    ReviewQuestion,
    TurnReviewDialog,
    TurnReviewInput,
)
from src.gui.dialogs.wip_dialog import WipDialog, WipDialogTask
from src.gui.main_window.signals import BackgroundTaskResult, MainWindowSignals
from src.gui.main_window.view import MainWindowView
from src.repositories.ai_interaction_repo import (
    AiInteractionPhase,
    AiInteractionRecord,
    AiInteractionStatus,
    AttachedFileMeta,
    utc_now_iso,
)
from src.workflows.loop_workflow import LoopResult
from src.workflows.pack_workflow import PackResult
from src.workflows.project_workflow import OpenProjectResult, ProjectMapSnapshot
from src.workflows.verify_workflow import VerifyResult

if TYPE_CHECKING:
    from src.background.task_runner import CancelToken
    from src.domain.models_project import BlacklistConfig, StoredProjectConfig

_LOG = logging.getLogger(__name__)
_AUTO_MODE_WARNING = (
    "Lokálne testy môžu automaticky spúšťať kód vygenerovaný AI. "
    "Zapnutím Auto režimu povoľujete ich automatické vykonávanie."
)
_AUTO_CONTINUE_SECONDS = 3
_AUTO_MAX_CONSECUTIVE_FAILURES = 3
_AUTO_MAX_ROUNDS = 10
type _BgPayload = OpenProjectResult | ProjectMapSnapshot | tuple[str, ...] | PackResult | LoopResult | VerifyResult


def _resolve_existing_binary_paths(
    raw_paths: tuple[str | Path, ...],
    project_root: Path,
) -> tuple[Path, ...]:
    """Bezpečne prevedie cesty binárnych príloh na existujúce Path voči project_root."""
    resolved: list[Path] = []
    for item in raw_paths:
        if isinstance(item, str):
            clean = item.strip()
            if not clean:
                continue
            path = Path(clean)
        else:
            path = item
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
        self.container = container
        self.view = view
        self.signals = signals
        self._clipboard_scanner = (
            clipboard_scanner if clipboard_scanner is not None else ClipboardScanner(parent=self.view)
        )
        self._clipboard_scanner.contract_detected.connect(self._on_contract_detected)
        self._browser_paster = browser_paster if browser_paster is not None else BrowserPaster(
            ignored_hwnd_provider=lambda: int(self.view.winId()),
            on_register_outgoing_hash=self._clipboard_scanner.register_outgoing_hash,
            parent=self.view,
        )
        self._browser_paster.status_changed.connect(self.view.set_status_text)
        self._browser_paster.manual_paste_required.connect(self._on_manual_paste_required)
        self._browser_paster.paste_completed.connect(self._on_paste_completed)
        self._active_wip_dialog: WipDialog | None = None
        self._active_test_dialog: TestRunnerDialog | None = None
        self._auto_mode_enabled = True
        self._auto_continue_timer = QTimer(self.view)
        self._auto_continue_timer.setInterval(1000)
        self._auto_continue_timer.timeout.connect(self._on_auto_continue_tick)
        self._budget_debounce_timer = QTimer(self.view)
        self._budget_debounce_timer.setSingleShot(True)
        self._budget_debounce_timer.setInterval(300)
        self._budget_debounce_timer.timeout.connect(self._update_budget_meter)
        self._reset_session_state()
        self._wire_signals()

    def _reset_session_state(self) -> None:
        self._last_test_targets: tuple[str, ...] = ()
        self._last_verify_result: VerifyResult | None = None
        self._round_number = 1
        self._last_scanned_clipboard = ""
        self._auto_round_count = 0
        self._auto_consecutive_failures = 0
        self._auto_countdown_remaining = 0
        self._auto_continue_timer.stop()
        self._budget_generation = 0
        self._budget_debounce_timer.stop()
        self._active_bg_ops = 0

    def _wire_signals(self) -> None:
        s = self.signals
        s.create_project_requested.connect(self.handle_create_project)
        s.open_project_requested.connect(self.handle_open_project)
        s.auto_continue_cancelled.connect(self._cancel_auto_continue)
        s.auto_continue_now_requested.connect(self._trigger_auto_continue_now)
        s.refresh_map_requested.connect(self.handle_refresh_map)
        s.pack_requested.connect(self.handle_pack)
        s.retry_paste_requested.connect(self.handle_retry_paste)
        s.apply_clipboard_requested.connect(self.handle_apply_from_clipboard)
        s.undo_requested.connect(self.handle_undo)
        s.run_tests_requested.connect(self.handle_run_all_tests)
        s.test_progress_updated.connect(self._on_test_progress_updated)
        s.prepare_fix_prompt_requested.connect(self.handle_prepare_fix_prompt)
        s.cancel_background_requested.connect(self.handle_cancel_background)
        s.open_wip_dialog_requested.connect(self.handle_open_wip_dialog)
        s.open_settings_dialog_requested.connect(self.handle_open_settings_dialog)
        s.screenshot_pasted.connect(self.handle_screenshot_pasted)
        s.screenshot_removed.connect(self.handle_screenshot_removed)
        s.background_result_ready.connect(self._on_background_result)
        s.budget_result_ready.connect(self._on_budget_result)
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

    def handle_open_project(self, directory: str | bool = "") -> None:
        """Otvorí vybraný priečinok projektu a znova zapojí AppContainer."""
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
        state_path = self.container.project_workflow.app_state_path()
        self.container = build_app_container(Path(chosen), app_state_path=state_path)
        self.initialize_project()

    def _pause_auto_mode(self, reason: str) -> None:
        self._auto_continue_timer.stop()
        self.view.hide_auto_continue_banner()
        self.view.set_status_text(reason)

    def _start_auto_continue(self) -> None:
        self._auto_countdown_remaining = _AUTO_CONTINUE_SECONDS
        self.view.show_auto_continue_banner(self._auto_countdown_remaining)
        self._auto_continue_timer.start()

    def _cancel_auto_continue(self) -> None:
        self._auto_continue_timer.stop()
        self.view.hide_auto_continue_banner()
        self.view.set_status_text("Automatické pokračovanie bolo zrušené.")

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
        if not res.tests_passed:
            return "Testy zlyhali."
        if res.parsed is not None and res.parsed.delta.questions:
            return "AI položila otázky vyžadujúce odpoveď."
        if not any(task.status != WipTaskStatus.DONE for task in res.wip_state.tasks):
            return "WIP je prázdny (žiadne otvorené úlohy)."
        if self._auto_consecutive_failures >= _AUTO_MAX_CONSECUTIVE_FAILURES:
            return f"Dosiahnutý limit {_AUTO_MAX_CONSECUTIVE_FAILURES} zlyhaní po sebe."
        if self._auto_round_count >= _AUTO_MAX_ROUNDS:
            return f"Dosiahnutý limit {_AUTO_MAX_ROUNDS} automatických kôl."
        return ""

    def handle_refresh_map(self) -> None:
        """Spustí inkrementálnu obnovu map.txt."""
        self._submit_bg("refresh_map", lambda _t: self.container.project_workflow.refresh_map(), "Obnovujem mapu projektu...")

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
            err_msg = clip_res.error or "Schránka neobsahuje text."
            self._log_interaction(
                phase=AiInteractionPhase.RESPONSE_RECEIVE,
                status=AiInteractionStatus.FAILED,
                error_code=clip_res.error_code or "CLIPBOARD_ERROR",
                error_message=err_msg,
                metadata=(("source", "clipboard_manual"),),
            )
            self._show_error("Schránka", err_msg)
            return
        raw = clip_res.unwrap()
        self._log_interaction(
            phase=AiInteractionPhase.RESPONSE_RECEIVE,
            status=AiInteractionStatus.OK,
            response_text=raw,
            result_summary=f"Prijatá AI odpoveď zo schránky ({len(raw)} znakov).",
            metadata=(("source", "clipboard_manual"),),
        )
        self._clipboard_scanner.mark_processed(raw)
        self._submit_bg("apply", lambda _t: self.container.loop_workflow.execute_round(raw), "Aplikujem pracovnú transakciu...")

    def handle_undo(self) -> None:
        """Obnoví zdrojové súbory aj wip_state.json cez manuálny Rollback s kontrolou ROLLBACK_CONFLICT."""
        res = self.container.loop_workflow.rollback()
        if res.is_fail:
            self._show_error("Rollback zlyhal", res.error or "Nie je dostupná žiadna záloha.")
            return
        self.view.set_undo_count(self.container.loop_workflow.backup_count())
        wip_res = self.container.loop_workflow.load_wip_engine_state()
        if wip_res.is_ok:
            self._update_wip_badge(wip_res.unwrap())
        self.view.set_status_text(f"Rollback obnovil {len(res.unwrap())} súborov (history.jsonl zachované).")
        self.handle_refresh_map()

    def handle_prepare_fix_prompt(self) -> None:
        """Predvyplní opravný prompt a zlyhané súbory."""
        wip_res = self.container.wip_workflow.load_state()
        tasks: list = list(wip_res.unwrap().tasks) if wip_res.is_ok else []
        engine_res = self.container.loop_workflow.load_wip_engine_state()
        if engine_res.is_ok:
            known_ids = {t.id for t in tasks}
            failed_engine_tasks = [
                t for t in engine_res.unwrap().tasks
                if t.status == WipTaskStatus.TEST_FAILED and t.id not in known_ids
            ]
            tasks.extend(failed_engine_tasks)
        task_tuple = tuple(tasks)
        failed_tests = self._last_verify_result.report.failed_tests if self._last_verify_result is not None else ()
        files = self.container.verify_workflow.collect_failed_files(self._last_test_targets, task_tuple, failed_tests)
        self.view.file_tree.set_checked_files(files)
        prompt = self.container.verify_workflow.build_fix_prompt(task_tuple, self._last_verify_result, self.view.test_output_edit.toPlainText())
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
        self._active_bg_ops = 0
        self.view.set_busy(False, "Úloha na pozadí bola zrušená.")

    def _to_dialog_tasks(self, state: WipEngineState) -> list[WipDialogTask]:
        return [
            WipDialogTask(
                task_id=task.id,
                title=task.title,
                status=task.status.value,
                priority=task.priority > NORMAL_PRIORITY,
                done_criteria=task.done_criteria,
                note=task.note,
                files=task.files,
            )
            for task in state.tasks
        ]

    def handle_open_wip_dialog(self) -> None:
        """Otvorí dialóg WipDialog s aktuálnymi úlohami projektu z wip_state.json."""
        cfg_res = self.container.project_workflow.load_config()
        show_tips = cfg_res.unwrap().show_tooltips if cfg_res.is_ok else True
        wip_res = self.container.loop_workflow.load_wip_engine_state()
        tasks = self._to_dialog_tasks(wip_res.unwrap()) if wip_res.is_ok else []
        dlg = WipDialog(tasks=tasks, show_tooltips=show_tips, parent=self.view)
        dlg.add_task_requested.connect(self._on_wip_add_task)
        dlg.toggle_priority_requested.connect(
            lambda tid: self._refresh_wip_from_result(self.container.loop_workflow.toggle_engine_task_priority(tid))
        )
        dlg.delete_task_requested.connect(
            lambda tid: self._refresh_wip_from_result(self.container.loop_workflow.delete_engine_task(tid))
        )
        dlg.close_awaiting_requested.connect(self._on_wip_close_awaiting)
        self._active_wip_dialog = dlg
        dlg.exec()
        self._active_wip_dialog = None

    def _on_wip_add_task(self, title: str, done_criteria: str) -> None:
        self._refresh_wip_from_result(self.container.loop_workflow.add_engine_task(title, done_criteria))

    def _on_wip_close_awaiting(self, task_id: str) -> None:
        res = self.container.loop_workflow.manually_close_awaiting_test(task_id)
        if res.is_fail:
            self._show_error("Ručné uzavretie zlyhalo", res.error or f"Úlohu {task_id} sa nepodarilo uzavrieť.")
            return
        self._update_wip_badge(res.unwrap())
        self.signals.manual_close_wip_requested.emit(task_id)
        self.view.set_status_text(f"Úloha {task_id} bola ručne uzavretá (done).")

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
            accent_color=payload.accent_color,
        )
        if save_res.is_fail:
            self._show_error("Nastavenia", save_res.error or "Uloženie nastavení zlyhalo.")
            return
        self._apply_saved_settings(save_res.unwrap(), payload.show_tooltips)

    def _apply_saved_settings(self, saved_cfg: StoredProjectConfig, show_tooltips: bool) -> None:
        accent_color = saved_cfg.profile.accent_color
        if not accent_color:
            self.view.apply_accent_theme(accent_color)
        self.view.set_project_header(
            saved_cfg.profile.name,
            saved_cfg.profile.platform.value,
            accent_color=accent_color,
        )
        self._refresh_recent_projects_menu(saved_cfg.profile.root_path, accent_color)
        self._apply_blacklist_to_tree(saved_cfg.profile.blacklist)
        self.view.set_tooltips_enabled(show_tooltips)
        self._update_budget_meter()
        self.view.set_status_text("Nastavenia projektu a blacklist boli uložené.")
        self.handle_refresh_map()

    def handle_run_all_tests(self) -> None:
        """Otvorí TestRunnerDialog a spustí všetky testy v projekte na pozadí."""
        dlg = TestRunnerDialog(show_tooltips=self._resolve_show_tooltips(), parent=self.view)
        dlg.cancel_requested.connect(self.handle_cancel_background)
        dlg.send_failed_to_ai_requested.connect(self._send_failed_tests_to_ai)
        self._active_test_dialog = dlg
        dlg.show()
        self._submit_bg(
            "verify",
            lambda token: self.container.verify_workflow.verify_all_streaming(
                on_progress=lambda ev: self.signals.test_progress_updated.emit(ev),
                cancel_token=token,
            ),
            "Spúšťam všetky testy v projekte...",
        )

    def _on_test_progress_updated(self, event: object) -> None:
        if self._active_test_dialog is not None:
            self._active_test_dialog.update_progress(event)  # type: ignore[arg-type]

    def _send_failed_tests_to_ai(self) -> None:
        self.handle_prepare_fix_prompt()
        self.handle_pack()

    def _on_contract_detected(self, raw: str) -> None:
        self._last_scanned_clipboard = raw
        self._log_interaction(
            phase=AiInteractionPhase.RESPONSE_RECEIVE,
            status=AiInteractionStatus.OK,
            response_text=raw,
            result_summary=f"Automatický skener zachytil AI odpoveď ({len(raw)} znakov).",
            metadata=(("source", "clipboard_scanner"), ("auto_mode", str(self._auto_mode_enabled).lower())),
        )
        if self._auto_mode_enabled:
            self._submit_bg(
                "clipboard_apply",
                lambda _t: self.container.loop_workflow.execute_round(raw),
                "Auto režim: spracúvam pracovnú transakciu zo schránky...",
            )
            return
        summary = extract_contract_summary(raw)
        reply = QMessageBox.question(
            self.view,
            "Zachytená AI odpoveď v schránke",
            f"V schránke bola rozpoznaná odpoveď podľa kontraktu:\n\n{summary}\n\nChcete ju teraz aplikovať?",
        )
        if reply != QMessageBox.StandardButton.Yes:
            self._log_interaction(
                phase=AiInteractionPhase.RESPONSE_RECEIVE,
                status=AiInteractionStatus.SKIPPED,
                result_summary="Používateľ odmietol aplikovať zachytenú AI odpoveď.",
                metadata=(("source", "clipboard_scanner"),),
            )
            return
        self._submit_bg(
            "clipboard_apply",
            lambda _t: self.container.loop_workflow.execute_round(raw),
            "Spracúvam pracovnú transakciu zo schránky...",
        )

    def _apply_blacklist_to_tree(self, blacklist: BlacklistConfig) -> None:
        self.view.file_tree.set_blacklist_patterns(
            files=blacklist.files,
            dirs=blacklist.dirs,
            extensions=blacklist.normalized_extensions(),
        )

    def resolve_target_profile(self) -> AiTargetProfile:
        """Vráti profil vybraného cieľa AI (Gemini alebo AI Studio) vrátane globálneho paste_delay_ms."""
        target = self.view.selected_prompt_target()
        cfg_res = self.container.project_workflow.load_config()
        if cfg_res.is_ok:
            stored = cfg_res.unwrap()
            profile = build_ai_target_profile(
                target,
                gemini_url=stored.gemini_url,
                ai_studio_url=stored.ai_studio_url,
            )
        else:
            profile = build_ai_target_profile(target)
        global_res = self.container.project_workflow.load_global_config()
        if global_res.is_ok:
            return replace(profile, paste_delay_ms=global_res.unwrap().paste_delay_ms)
        return profile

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
        self._log_interaction(
            phase=AiInteractionPhase.PROMPT_SEND_BROWSER,
            status=AiInteractionStatus.FAILED,
            error_code="MANUAL_PASTE_REQUIRED",
            error_message=message,
        )
        self.view.set_status_text(message)
        self.view.set_retry_paste_enabled(True)

    def _on_paste_completed(self, message: str) -> None:
        self._log_interaction(
            phase=AiInteractionPhase.PROMPT_SEND_BROWSER,
            status=AiInteractionStatus.OK,
            result_summary=message,
        )
        self.view.set_status_text(message)
        self.view.set_retry_paste_enabled(False)

    def shutdown(self) -> None:
        """Čisto ukončí automat vkladania, skener, časovače, watcher a pracovné vlákno runnera."""
        self._budget_debounce_timer.stop()
        self._browser_paster.cancel()
        self._clipboard_scanner.stop()
        self._auto_continue_timer.stop()
        self.view.file_tree.stop_watching()
        self.container.task_runner.shutdown(wait=True)

    def _submit_bg[T](self, op_name: str, fn: Callable[[CancelToken], Result[T]], busy_text: str) -> None:
        self._active_bg_ops += 1
        self.view.set_busy(True, busy_text)
        self.container.task_runner.submit(
            fn,
            on_done=lambda res: self.signals.background_result_ready.emit(
                BackgroundTaskResult(op_name=op_name, result=res)
            ),
        )

    def _handle_bg_failure(self, op_name: str, err_msg: str) -> None:
        if op_name in ("apply", "clipboard_apply", "pack", "verify"):
            self._auto_consecutive_failures += 1
            if self._auto_mode_enabled:
                self._pause_auto_mode(f"Auto pokračovanie pozastavené: chyba {op_name} ({err_msg}).")
        if op_name == "verify" and self._active_test_dialog is not None:
            self._active_test_dialog.set_finished(None, error_message=err_msg)
        self.view.set_status_text(err_msg)
        self._show_error("Operácia zlyhala", err_msg)

    def _on_background_result(self, bg_result: BackgroundTaskResult) -> None:
        self._active_bg_ops = max(0, self._active_bg_ops - 1)
        op_name = bg_result.op_name
        result: Result[_BgPayload] = bg_result.result
        try:
            if result.is_fail:
                self._handle_bg_failure(op_name, result.error or "Operácia zlyhala.")
                return
            match payload := result.unwrap():
                case OpenProjectResult():
                    self._apply_open_project_result(payload)
                case ProjectMapSnapshot():
                    self._apply_refresh_result(payload)
                case PackResult():
                    self._apply_pack_result(payload)
                case LoopResult():
                    review_shown = self._apply_loop_result(payload)
                    if (
                        op_name == "clipboard_apply"
                        and not review_shown
                        and not self._auto_mode_enabled
                        and payload.tests_passed
                        and not payload.repeated_error_detected
                    ):
                        self.confirm_and_open_next_prompt(self._last_scanned_clipboard)
                case VerifyResult():
                    self._apply_verify_result(payload)
        finally:
            if self._active_bg_ops == 0:
                self.view.set_busy(False)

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
            estimate = self.container.pack_workflow.estimate_budget(prompt_text, selected)
            used_tokens = estimate.used_tokens
            limit_tokens = estimate.max_tokens
            exceeds_limit = limit_tokens > 0 and used_tokens > limit_tokens
            near_limit = limit_tokens > 0 and used_tokens >= int(limit_tokens * 0.8)
            level = "danger" if exceeds_limit else ("warning" if near_limit else "normal")
            summary = f"Vybrané: {len(selected)} súborov | ~{used_tokens} / {limit_tokens} tokenov"
            return Result.ok((gen, used_tokens, summary, level))

        self.container.task_runner.submit(_calc, on_done=self.signals.budget_result_ready.emit)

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
        accent_color = res.config.profile.accent_color
        self.view.set_project_header(
            res.config.profile.name,
            res.config.profile.platform.value,
            accent_color=accent_color,
        )
        self.view.set_tooltips_enabled(res.config.show_tooltips)
        self._apply_blacklist_to_tree(res.config.profile.blacklist)
        self.view.file_tree.watch_directory(Path(res.config.profile.root_path))
        self._apply_map_snapshot([e.rel_path for e in res.map_snapshot.entries], preserve_checked=False)
        self.view.set_undo_count(self.container.loop_workflow.backup_count())
        self._clipboard_scanner.start()
        startup_res = self.container.loop_workflow.check_startup_transaction()
        if startup_res.is_ok and startup_res.unwrap().has_issue:
            self._clipboard_scanner.stop()
            self._show_error("Neukončená transakcia", startup_res.unwrap().message)
        self._refresh_recent_projects_menu(res.config.profile.root_path, accent_color)
        shots = self.container.pack_workflow.list_screenshots().unwrap_or(())
        self.view.prompt_edit.set_screenshots(shots)
        wip_res = self.container.loop_workflow.load_wip_engine_state()
        if wip_res.is_ok:
            self._update_wip_badge(wip_res.unwrap())
        self.view.set_status_text(f"Projekt {res.config.profile.name} pripravený.")

    def _refresh_recent_projects_menu(self, root_path: str, accent_color: str) -> None:
        rec = self.container.project_workflow.record_recent_project()
        if rec.is_fail or rec.unwrap() is None:
            return
        state = rec.unwrap()
        assert state is not None
        project_colors = {
            path: (
                accent_color
                if path == root_path
                else deterministic_project_accent(path)
            )
            for path in state.recent_projects
        }
        self.view.set_recent_projects(
            state.recent_projects,
            current_path=state.last_project_path,
            project_colors=project_colors,
        )

    def _apply_refresh_result(self, res: ProjectMapSnapshot) -> None:
        self._apply_map_snapshot([e.rel_path for e in res.entries], preserve_checked=True)
        self.view.set_status_text("Mapa projektu bola aktualizovaná.")

    def _to_attached_meta(self, paths: tuple[Path, ...]) -> tuple[AttachedFileMeta, ...]:
        items: list[AttachedFileMeta] = []
        root = self.container.project_root.resolve()
        for path in paths:
            try:
                rel = path.resolve().relative_to(root).as_posix()
            except ValueError:
                rel = path.as_posix() if path.as_posix() else path.name
            size = path.stat().st_size if path.is_file() else 0
            items.append(AttachedFileMeta(rel_path=rel or path.name, size_bytes=size))
        return tuple(items)

    def _log_interaction(
        self,
        *,
        phase: AiInteractionPhase,
        status: AiInteractionStatus,
        attached_files: tuple[AttachedFileMeta, ...] = (),
        response_text: str = "",
        result_summary: str = "",
        error_code: str = "",
        error_message: str = "",
        metadata: tuple[tuple[str, str], ...] = (),
    ) -> None:
        repo = self.container.ai_interaction_repo
        if repo is None:
            return
        record = AiInteractionRecord(
            phase=phase,
            timestamp=utc_now_iso(),
            run_id=f"ui-round-{self._round_number}",
            round_number=self._round_number,
            status=status,
            attached_files=attached_files,
            response_text=response_text,
            result_summary=result_summary,
            error_code=error_code,
            error_message=error_message,
            metadata=metadata,
        )
        res = repo.append_record(record)
        if res.is_fail:
            _LOG.warning("Zápis UI interakcie (%s) zlyhal: %s", phase.value, res.error)

    def _apply_pack_result(self, res: PackResult) -> None:
        profile = self.resolve_target_profile()
        if self.view.copy_as_text_check.isChecked():
            payload_text = "\n\n".join(part.content for part in res.bundle.parts)
            paste_res = self._browser_paster.start_paste(profile, text=payload_text)
            self._log_interaction(
                phase=AiInteractionPhase.PROMPT_SEND_CLIPBOARD,
                status=AiInteractionStatus.OK if paste_res.is_ok else AiInteractionStatus.FAILED,
                attached_files=self._to_attached_meta(res.written_paths),
                result_summary=f"Odoslaný prompt cez schránku ({len(res.bundle.parts)} častí, {len(payload_text)} znakov).",
                error_code="" if paste_res.is_ok else (paste_res.error_code or "PASTE_START_FAILED"),
                error_message="" if paste_res.is_ok else (paste_res.error or "Vloženie balíka zlyhalo."),
                metadata=(("target", profile.target.value),),
            )
        else:
            binary_files = _resolve_existing_binary_paths(res.attached_binary_files, self.container.project_root)
            files = (*res.written_paths, *res.screenshot_paths, *binary_files)
            paste_res = self._browser_paster.start_paste(profile, file_paths=files)
            self._log_interaction(
                phase=AiInteractionPhase.PROMPT_SEND_BROWSER,
                status=AiInteractionStatus.OK if paste_res.is_ok else AiInteractionStatus.FAILED,
                attached_files=self._to_attached_meta(files),
                result_summary=f"Spustené vloženie {len(files)} súborov do prehliadača.",
                error_code="" if paste_res.is_ok else (paste_res.error_code or "PASTE_START_FAILED"),
                error_message="" if paste_res.is_ok else (paste_res.error or "Vloženie balíka zlyhalo."),
                metadata=(("target", profile.target.value),),
            )
        if paste_res.is_fail:
            self.view.set_retry_paste_enabled(True)
            self._show_error("Otvorenie prehliadača", paste_res.error or "Vloženie balíka zlyhalo.")

    def _trigger_auto_repair_pack(self, affected_files: tuple[str, ...]) -> None:
        self._submit_bg(
            "pack",
            lambda _t: self.container.pack_workflow.pack_prompt(
                "", affected_files, False, False, screenshot_paths=(), is_manual_round=False
            ),
            "Automatická oprava: balím opravný balík (round + 1)...",
        )

    def _resolve_show_tooltips(self) -> bool:
        cfg_res = self.container.project_workflow.load_config()
        return cfg_res.unwrap().show_tooltips if cfg_res.is_ok else True

    def _update_loop_ui_status(self, res: LoopResult, round_label: int) -> None:
        p = res.planned
        if p is not None:
            status = "prešli" if res.tests_passed else "ZLYHALI (kód ostáva na disku, Rollback dostupný)"
            self.view.set_status_text(
                f"Kolo {round_label}: +{len(p.created_files)}/~{len(p.modified_files)}/-{len(p.deleted_files)} | testy {status}."
            )
        else:
            self.view.set_status_text(
                f"Kolo {round_label}: patch zlyhal ({res.error_code or 'PATCH_ERROR'})."
            )
        self.view.set_test_output(res.error_output or "Testy prešli.", failed=not res.tests_passed)
        if res.tests_passed:
            self.container.pack_workflow.clear_screenshots()
            self.view.prompt_edit.screenshot_strip.clear_screenshots()
            self.view.file_tree.clear_selection()
        self.handle_refresh_map()

    def _run_turn_review_dialog(self, res: LoopResult, summary_text: str, auto_stop_reason: str) -> None:
        diag = auto_stop_reason or (
            f"Opakovaná chyba ({res.repeated_error_hash})" if res.repeated_error_detected else ""
        )
        closed_tasks = (
            tuple(
                task.id
                for task in res.parsed.delta.tasks
                if task.status.strip().lower() == WipTaskStatus.DONE.value
            )
            if res.parsed is not None
            else ()
        )
        review_questions = tuple(
            ReviewQuestion(
                question_id=q.question_id,
                prompt=q.prompt,
                question_type=q.question_type,
                options=q.options,
            )
            for q in res.wip_state.questions
            if not q.resolved
        )
        review_ideas = tuple(
            ReviewIdea(
                idea_id=idea.idea_id,
                category=idea.category,
                title=idea.title,
                description=idea.description,
            )
            for idea in res.wip_state.ideas
            if idea.status not in ("approved", "rejected")
        )
        review_dlg = TurnReviewDialog(
            TurnReviewInput(
                summary=summary_text,
                tests_passed=res.tests_passed,
                test_details=res.error_output[:300] if res.error_output else "",
                closed_tasks=closed_tasks,
                test_file_warnings=res.test_file_warnings,
                stagnation_rounds=res.wip_state.stagnation_rounds,
                diagnostics=diag,
                questions=review_questions,
                ideas=review_ideas,
            ),
            show_tooltips=self._resolve_show_tooltips(), parent=self.view,
        )
        review_dlg.exec()
        decision = review_dlg.decision_payload()
        if decision is None:
            return
        if decision.answers or decision.idea_decisions:
            save_res = self.container.loop_workflow.apply_turn_review_decisions(
                decision.answers,
                decision.idea_decisions,
            )
            if save_res.is_ok:
                self._update_wip_badge(save_res.unwrap())
            else:
                self._show_error("Chyba WIP", save_res.error or "Uloženie rozhodnutí z revízie zlyhalo.")
        if decision.outcome == "rollback":
            self.handle_undo()
        elif decision.outcome == "continue":
            if decision.new_prompt:
                self.view.prompt_edit.setPlainText(decision.new_prompt)
            self.handle_pack()

    def _apply_loop_result(self, res: LoopResult) -> bool:
        if res.parsed is not None:
            self._last_test_targets = res.parsed.delta.tests
        round_label = res.parsed.delta.round if res.parsed is not None else max(1, res.next_round - 1)
        summary_text = res.parsed.delta.summary if res.parsed is not None else (
            f"Chyba patchu ({res.error_code}): {res.error_output[:160]}"
        )
        self._round_number = res.next_round
        self.view.set_undo_count(self.container.loop_workflow.backup_count())
        self._update_wip_badge(res.wip_state)
        if res.test_file_warnings:
            self._show_error("Upozornenie na zmenu testov", "\n".join(res.test_file_warnings))
        self._auto_consecutive_failures = 0 if res.tests_passed else self._auto_consecutive_failures + 1
        if res.repeated_error_detected:
            self._clipboard_scanner.stop()
            self._show_error(
                "Opakovaná chyba",
                f"Detekované 2 zhodné chyby po sebe (error_hash={res.repeated_error_hash}). Automatika zastavená.",
            )
        auto_stop_reason = self._evaluate_auto_stop_reason(res) if self._auto_mode_enabled else ""
        if auto_stop_reason and not res.auto_repair_needed:
            self._pause_auto_mode(f"Auto režim zastavený: {auto_stop_reason}")
        self._update_loop_ui_status(res, round_label)
        if res.auto_repair_needed and not res.repeated_error_detected:
            affected = res.pending_repair.affected_files if res.pending_repair is not None else ()
            self._trigger_auto_repair_pack(affected)
            return True
        if self._auto_mode_enabled and not auto_stop_reason:
            self._start_auto_continue()
        should_review = (not self._auto_mode_enabled) or bool(auto_stop_reason) or (not res.tests_passed) or res.repeated_error_detected
        if should_review:
            self._run_turn_review_dialog(res, summary_text, auto_stop_reason)
        return should_review

    def _apply_verify_result(self, res: VerifyResult) -> None:
        self._last_verify_result = res
        lines = [f"{'PASS' if tr.passed else 'FAIL'} | {tr.command} (exit={tr.exit_code})" for tr in res.test_results]
        if res.report.error_output:
            lines.append(res.report.error_output)
        self.view.set_test_output("\n".join(lines) or "Žiadne testy neboli nakonfigurované.", failed=not res.report.passed)
        if self._active_test_dialog is not None:
            self._active_test_dialog.set_finished(res)
        wip_res = self.container.loop_workflow.load_wip_engine_state()
        if wip_res.is_ok:
            self._update_wip_badge(wip_res.unwrap())
        if not res.report.passed and self._auto_mode_enabled:
            self._auto_consecutive_failures += 1
            self._pause_auto_mode("Auto pokračovanie pozastavené: verifikačné testy zlyhali.")
            return
        self.view.set_status_text("Testy dokončené." if res.report.passed else "Testy zlyhali.")

    def _update_wip_badge(self, state: WipEngineState) -> None:
        open_count = sum(1 for task in state.tasks if task.status != WipTaskStatus.DONE)
        failed_count = sum(1 for task in state.tasks if task.status == WipTaskStatus.TEST_FAILED)
        self.view.set_wip_badge(open_count, failed_count)
        if self._active_wip_dialog is not None:
            self._active_wip_dialog.set_tasks(self._to_dialog_tasks(state))

    def _refresh_wip_from_result(self, res: Result[WipEngineState]) -> None:
        if res.is_fail:
            self._show_error("Chyba WIP", res.error or "Aktualizácia WIP zlyhala.")
            return
        self._update_wip_badge(res.unwrap())

    def _show_error(self, title: str, message: str) -> None:
        _LOG.warning("%s: %s", title, message)
        QMessageBox.warning(self.view, title, message)
