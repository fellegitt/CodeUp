from __future__ import annotations
#FP: [V3|ui:C] | Definícia Qt signálov hlavného okna a bezpečného prenosu výsledkov z background vlákna.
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
    refresh_map_requested = Signal()
    clipboard_scan_toggled = Signal(bool)
    auto_select_wip_requested = Signal()
    git_select_requested = Signal()
    pack_requested = Signal()
    retry_paste_requested = Signal()
    overview_audit_requested = Signal()
    apply_clipboard_requested = Signal()
    undo_requested = Signal()
    run_tests_requested = Signal()
    prepare_fix_prompt_requested = Signal()
    cancel_background_requested = Signal()
    open_rules_editor_requested = Signal()
    open_overview_dialog_requested = Signal()
    open_settings_dialog_requested = Signal()
    open_instructions_dialog_requested = Signal()
    add_wip_task_requested = Signal(str)
    toggle_priority_requested = Signal(str)
    delete_wip_task_requested = Signal(str)
    clear_completed_requested = Signal()
    approve_proposal_requested = Signal(str)
    reject_proposal_requested = Signal(str)
    save_questionnaire_requested = Signal()
    screenshot_pasted = Signal(bytes, str)
    screenshot_removed = Signal(str)
    navigation_changed = Signal(int)
    sidebar_toggled = Signal(bool)
    background_result_ready = Signal(object)
