from __future__ import annotations
#FP: [V3|ui:C] | Definícia Qt signálov minimalistického hlavného okna a prenosu výsledkov z pozadia.
#FD: id=ui.main_window.signals | triggers=user_actions,background_result_ready | inputs=Qt_events | outputs=Signal

from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QObject, Signal

from src.domain.result import Result


@dataclass(frozen=True, slots=True)
class BackgroundTaskResult:
    """Typovaný obal výsledku úlohy na pozadí pre prenos cez Qt signál."""

    op_name: str
    result: Result[Any]


class MainWindowSignals(QObject):
    """Centrálne Qt signály spájajúce deklaratívny view s radičom udalostí."""

    create_project_requested = Signal()
    open_project_requested = Signal(str)
    remove_recent_project_requested = Signal(str)
    refresh_map_requested = Signal()
    auto_continue_cancelled = Signal()
    auto_continue_now_requested = Signal()
    pack_requested = Signal()
    retry_paste_requested = Signal()
    apply_clipboard_requested = Signal()
    undo_requested = Signal()
    run_tests_requested = Signal()
    run_project_requested = Signal()
    github_publish_requested = Signal()
    fix_runtime_errors_requested = Signal()
    project_log_ready = Signal(str)
    project_run_finished = Signal(int, str, str)
    prepare_fix_prompt_requested = Signal()
    cancel_background_requested = Signal()
    open_wip_dialog_requested = Signal()
    open_instructions_dialog_requested = Signal()
    open_settings_dialog_requested = Signal()
    open_about_dialog_requested = Signal()
    add_wip_task_requested = Signal(str, str)
    manual_close_wip_requested = Signal(str)
    toggle_priority_requested = Signal(str)
    delete_wip_task_requested = Signal(str)
    screenshot_pasted = Signal(bytes, str)
    screenshot_removed = Signal(str)
    sidebar_toggled = Signal(bool)
    background_result_ready = Signal(object)
    budget_result_ready = Signal(object)
    test_progress_updated = Signal(object)
