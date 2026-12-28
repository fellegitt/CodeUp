from __future__ import annotations
#FP: [V3|ui:C] | Zdieľané pomocné vykresľovanie WIP stromu a progress baru pre WipDialog a WipPanel.
#FD: id=ui.wip_tree_helper | triggers=populate_wip_tree,build_wip_context_menu | inputs=QTreeWidget,QProgressBar,WipDialogTask | outputs=summary_text

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Final

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import QLabel, QMenu, QProgressBar, QToolButton, QTreeWidget, QTreeWidgetItem

from src.gui.theme.icons import get_color_dot_icon, get_icon

WIP_STATUS_META: Final[dict[str, tuple[str, str]]] = {
    "pending": ("Čaká", "#8A8F9C"),
    "in_progress": ("Prebieha", "#3B82F6"),
    "awaiting_test": ("Čaká na test", "#F4B41A"),
    "test_failed": ("Test zlyhal", "#F48771"),
    "done": ("Hotovo", "#5AA438"),
}


@dataclass(frozen=True, slots=True)
class WipDialogTask:
    task_id: str
    title: str
    status: str
    priority: bool = False
    done_criteria: str = ""
    note: str = ""
    files: tuple[str, ...] = ()


def format_wip_status(status: str) -> tuple[str, str]:
    return WIP_STATUS_META.get(status.strip().lower(), (status, "#8A8F9C"))


def task_sort_key(task: WipDialogTask) -> tuple[int, int, int, str]:
    st = task.status.strip().lower()
    return (1 if st == "done" else 0, 0 if st == "test_failed" else 1, 0 if task.priority else 1, task.task_id)


def format_task_tooltip(task: WipDialogTask) -> str:
    parts = [f"ID: {task.task_id}", f"Stav: {task.status}"]
    if task.done_criteria.strip():
        parts.append(f"Done kritérium: {task.done_criteria.strip()}")
    if task.files:
        parts.append(f"Súbory: {', '.join(task.files)}")
    if task.note.strip():
        parts.append(f"Poznámka: {task.note.strip()}")
    return "\n".join(parts)

_FAILED_FG: Final[str] = "#F48771"
_FAILED_BG: Final[str] = "#3B1F1F"
_AWAITING_FG: Final[str] = "#CCA700"
_DONE_FG: Final[str] = "#858585"


def _style_wip_row(item: QTreeWidgetItem, status: str) -> None:
    if status == "test_failed":
        for col in range(3):
            item.setForeground(col, QColor(_FAILED_FG))
            item.setBackground(col, QColor(_FAILED_BG))
        return
    if status == "awaiting_test":
        item.setForeground(0, QColor(_AWAITING_FG))
    elif status == "done":
        for col in range(3):
            item.setForeground(col, QColor(_DONE_FG))


def populate_wip_tree(
    tree: QTreeWidget,
    progress_bar: QProgressBar,
    summary_label: QLabel,
    clear_done_btn: QToolButton,
    tasks: Sequence[WipDialogTask],
    *,
    tooltips_enabled: bool,
) -> dict[str, WipDialogTask]:
    """Naplní WIP QTreeWidget (Stav, !, Úloha), aktualizuje progress bar a sumár."""
    tree.clear()
    tasks_by_id = {t.task_id: t for t in tasks}
    open_c = fail_c = await_c = done_c = 0
    for task in sorted(tasks, key=task_sort_key):
        st = task.status.strip().lower()
        open_c += int(st != "done")
        done_c += int(st == "done")
        fail_c += int(st == "test_failed")
        await_c += int(st == "awaiting_test")
        st_label, st_color = format_wip_status(task.status)
        item = QTreeWidgetItem([st_label, "", task.title])
        item.setIcon(0, get_color_dot_icon(st_color, size=10))
        if task.priority and st != "done":
            item.setIcon(1, get_icon("exclamation", color="#F4B41A", size=14))
        item.setTextAlignment(1, Qt.AlignmentFlag.AlignCenter)
        item.setData(0, Qt.ItemDataRole.UserRole, task.task_id)
        _style_wip_row(item, st)
        tip = format_task_tooltip(task) if tooltips_enabled else ""
        for col in range(3):
            item.setToolTip(col, tip)
        tree.addTopLevelItem(item)
    total = len(tasks)
    pct = int(round((done_c / total) * 100)) if total > 0 else 0
    progress_bar.setRange(0, total if total > 0 else 100)
    progress_bar.setValue(done_c if total > 0 else 0)
    progress_bar.setFormat(f"{done_c} / {total} ({pct} %)")
    clear_done_btn.setEnabled(done_c > 0)
    summary_label.setText(f"Otvorené: {open_c} | test_failed: {fail_c} | awaiting_test: {await_c} | Dokončené: {done_c}")
    return tasks_by_id


def show_wip_context_menu(
    tree: QTreeWidget,
    pos: QPoint,
    task: WipDialogTask | None,
    has_done: bool,
    *,
    on_add: Callable[[], None],
    on_edit: Callable[[], None],
    on_delete: Callable[[str], None],
    on_clear_done: Callable[[], None],
) -> None:
    """Zobrazí kontextové menu pre WIP strom (pridať, upraviť, odstrániť, vymazať dokončené)."""
    menu = QMenu(tree)
    add_act = QAction(get_icon("add"), "Pridať úlohu...", menu)
    add_act.triggered.connect(on_add)
    menu.addAction(add_act)

    edit_act = QAction(get_icon("fix"), "Upraviť úlohu...", menu)
    edit_act.setEnabled(task is not None)
    edit_act.triggered.connect(on_edit)
    menu.addAction(edit_act)

    menu.addSeparator()
    del_act = QAction(get_icon("trash"), "Odstrániť úlohu", menu)
    del_act.setEnabled(task is not None)
    del_act.triggered.connect(lambda: task is not None and on_delete(task.task_id))
    menu.addAction(del_act)

    clear_act = QAction(get_icon("clear"), "Vymazať dokončené úlohy", menu)
    clear_act.setEnabled(has_done)
    clear_act.triggered.connect(on_clear_done)
    menu.addAction(clear_act)
    menu.exec(tree.viewport().mapToGlobal(pos))
