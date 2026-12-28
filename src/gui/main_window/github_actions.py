from __future__ import annotations
#FP: [V3|ui:C] | Pomocné akcie pre vytvorenie nového projektu a pravidelnú synchronizáciu s GitHubom.
#FD: id=ui.main_window.github_actions | triggers=prompt_new_project,configure_github_auto_sync | inputs=ProjectWorkflow,QTimer | outputs=NewProjectDialogResult

from typing import TYPE_CHECKING

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget

from src.gui.dialogs.new_project_dialog import NewProjectDialog, NewProjectDialogResult

if TYPE_CHECKING:
    from src.workflows.project_workflow import ProjectWorkflow


def prompt_new_project(
    parent: QWidget,
    workflow: ProjectWorkflow,
    *,
    show_tooltips: bool,
) -> NewProjectDialogResult | None:
    """Otvorí vlastný dialóg pre vytvorenie projektu a vráti zvolené parametre."""
    default_parent = workflow.project_root.parent
    dlg = NewProjectDialog(default_parent_dir=default_parent, show_tooltips=show_tooltips, parent=parent)
    if dlg.exec() != dlg.DialogCode.Accepted:
        return None
    return dlg.result_payload()


def configure_github_auto_sync(workflow: ProjectWorkflow, timer: QTimer) -> None:
    """Nastaví alebo zastaví časovač pravidelného publikovania zmien na GitHub."""
    g_res = workflow.load_global_config()
    if g_res.is_fail:
        timer.stop()
        return
    cfg = g_res.unwrap()
    if not cfg.github_auto_publish_enabled or not cfg.github_token.strip():
        timer.stop()
        return
    timer.setInterval(max(30, cfg.github_auto_publish_interval_sec) * 1000)
    if not timer.isActive():
        timer.start()
