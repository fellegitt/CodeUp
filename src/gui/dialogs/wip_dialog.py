from __future__ import annotations
#FP: [V3|ui:C] | WIP dialóg na zobrazenie úloh, priority, done_criteria, zvýraznenie test_failed a uzavretie awaiting_test.
#FD: id=ui.wip_dialog | triggers=add_task,close_awaiting_test,toggle_priority,delete_task | inputs=WipDialogTask | outputs=Qt_signals

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.gui.theme.icons import get_icon
from src.gui.theme.stylesheet import apply_tooltip

_FAILED_FG: Final[str] = "#F48771"
_FAILED_BG: Final[str] = "#3B1F1F"
_AWAITING_FG: Final[str] = "#CCA700"
_DONE_FG: Final[str] = "#858585"
_PRIO_FG: Final[str] = "#CCA700"


@dataclass(frozen=True, slots=True)
class WipDialogTask:
    """Zobrazovací model jednej WIP úlohy bez väzby na repozitár."""

    task_id: str
    title: str
    status: str
    priority: bool = False
    done_criteria: str = ""
    note: str = ""
    files: tuple[str, ...] = ()


def _task_sort_key(task: WipDialogTask) -> tuple[int, int, int, str]:
    status = task.status.strip().lower()
    is_done = 1 if status == "done" else 0
    is_failed = 0 if status == "test_failed" else 1
    is_prio = 0 if task.priority else 1
    return (is_done, is_failed, is_prio, task.task_id)


def _format_task_tooltip(task: WipDialogTask) -> str:
    parts = [f"ID: {task.task_id}", f"Stav: {task.status}"]
    if task.done_criteria.strip():
        parts.append(f"Done kritérium: {task.done_criteria.strip()}")
    if task.files:
        parts.append(f"Súbory: {', '.join(task.files)}")
    if task.note.strip():
        parts.append(f"Poznámka: {task.note.strip()}")
    return "\n".join(parts)


class WipDialog(QDialog):
    """Samostatný modálny/nemodálny dialóg pre správu WIP úloh podľa plan.md kap. 5.8."""

    add_task_requested = Signal(str, str)
    close_awaiting_requested = Signal(str)
    toggle_priority_requested = Signal(str)
    delete_task_requested = Signal(str)

    def __init__(
        self,
        tasks: Sequence[WipDialogTask] = (),
        show_tooltips: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("WIP úlohy projektu")
        self.resize(860, 520)
        self._tooltips_enabled = show_tooltips
        self._tasks_by_id: dict[str, WipDialogTask] = {}
        self._build_ui()
        self._connect_signals()
        self.set_tasks(tasks)
        self.set_tooltips_enabled(show_tooltips)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(8)

        self.summary_label = QLabel("Otvorené: 0 | test_failed: 0 | awaiting_test: 0", self)
        self.summary_label.setObjectName("mutedLabel")
        root.addWidget(self.summary_label)

        add_row = QHBoxLayout()
        add_row.setSpacing(6)
        self.title_edit = QLineEdit(self)
        self.title_edit.setPlaceholderText("Názov novej WIP úlohy...")
        self.criteria_edit = QLineEdit(self)
        self.criteria_edit.setPlaceholderText("Done kritérium (overiteľný výsledok alebo test)...")
        self.add_btn = self._make_btn("add", "primaryButton", "#FFFFFF")
        add_row.addWidget(self.title_edit, 2)
        add_row.addWidget(self.criteria_edit, 2)
        add_row.addWidget(self.add_btn)
        root.addLayout(add_row)

        self.tree = QTreeWidget(self)
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(["Stav", "Priorita", "Úloha", "Done kritérium"])
        hdr = self.tree.header()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.tree, 1)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.close_awaiting_btn = self._make_btn("check", "primaryButton", "#FFFFFF")
        self.close_awaiting_btn.setText("Uzavrieť awaiting_test")
        self.close_awaiting_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.close_awaiting_btn.setEnabled(False)
        self.toggle_priority_btn = self._make_btn("priority")
        self.delete_btn = self._make_btn("trash")
        self.close_dialog_btn = self._make_btn("close")
        actions.addWidget(self.close_awaiting_btn)
        actions.addWidget(self.toggle_priority_btn)
        actions.addWidget(self.delete_btn)
        actions.addStretch(1)
        actions.addWidget(self.close_dialog_btn)
        root.addLayout(actions)

    def _make_btn(
        self,
        icon_name: str,
        object_name: str = "iconActionBtn",
        color: str | None = None,
    ) -> QToolButton:
        btn = QToolButton(self)
        btn.setObjectName(object_name)
        btn.setIcon(get_icon(icon_name, color=color))
        btn.setAutoRaise(True)
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        return btn

    def _connect_signals(self) -> None:
        self.add_btn.clicked.connect(self._on_add_clicked)
        self.title_edit.returnPressed.connect(self._on_add_clicked)
        self.criteria_edit.returnPressed.connect(self._on_add_clicked)
        self.tree.currentItemChanged.connect(lambda _c, _p: self._sync_action_state())
        self.close_awaiting_btn.clicked.connect(self._on_close_awaiting_clicked)
        self.toggle_priority_btn.clicked.connect(self._on_toggle_priority_clicked)
        self.delete_btn.clicked.connect(self._on_delete_clicked)
        self.close_dialog_btn.clicked.connect(self.accept)

    def set_tasks(self, tasks: Sequence[WipDialogTask]) -> None:
        """Naplní tabuľku úloh a zvýrazní stavy test_failed a awaiting_test."""
        self.tree.clear()
        self._tasks_by_id = {task.task_id: task for task in tasks}
        ordered = sorted(tasks, key=_task_sort_key)
        open_count = 0
        failed_count = 0
        awaiting_count = 0

        for task in ordered:
            status = task.status.strip().lower()
            if status != "done":
                open_count += 1
            if status == "test_failed":
                failed_count += 1
            if status == "awaiting_test":
                awaiting_count += 1
            prio_label = "Vysoká" if task.priority else "Bežná"
            item = QTreeWidgetItem([task.status, prio_label, task.title, task.done_criteria])
            item.setData(0, Qt.ItemDataRole.UserRole, task.task_id)
            self._apply_row_style(item, task, status)
            tip = _format_task_tooltip(task) if self._tooltips_enabled else ""
            for col in range(4):
                item.setToolTip(col, tip)
            self.tree.addTopLevelItem(item)

        self.summary_label.setText(
            f"Otvorené: {open_count} | test_failed: {failed_count} | awaiting_test: {awaiting_count}"
        )
        self._sync_action_state()

    def _apply_row_style(self, item: QTreeWidgetItem, task: WipDialogTask, status: str) -> None:
        if status == "test_failed":
            fg = QColor(_FAILED_FG)
            bg = QColor(_FAILED_BG)
            for col in range(4):
                item.setForeground(col, fg)
                item.setBackground(col, bg)
            return
        if status == "awaiting_test":
            item.setForeground(0, QColor(_AWAITING_FG))
        elif status == "done":
            fg = QColor(_DONE_FG)
            for col in range(4):
                item.setForeground(col, fg)
        if task.priority and status != "done":
            item.setForeground(1, QColor(_PRIO_FG))

    def selected_task_id(self) -> str:
        """Vráti ID aktuálne vybranej úlohy alebo prázdny reťazec."""
        item = self.tree.currentItem()
        if item is None:
            return ""
        return str(item.data(0, Qt.ItemDataRole.UserRole) or "")

    def _sync_action_state(self) -> None:
        task_id = self.selected_task_id()
        task = self._tasks_by_id.get(task_id)
        is_awaiting = task is not None and task.status.strip().lower() == "awaiting_test"
        self.close_awaiting_btn.setEnabled(is_awaiting)
        self.toggle_priority_btn.setEnabled(task is not None)
        self.delete_btn.setEnabled(task is not None)

    def _on_add_clicked(self) -> None:
        title = self.title_edit.text().strip()
        if not title:
            return
        criteria = self.criteria_edit.text().strip()
        self.title_edit.clear()
        self.criteria_edit.clear()
        self.add_task_requested.emit(title, criteria)

    def _on_close_awaiting_clicked(self) -> None:
        task_id = self.selected_task_id()
        task = self._tasks_by_id.get(task_id)
        if task is not None and task.status.strip().lower() == "awaiting_test":
            self.close_awaiting_requested.emit(task_id)

    def _on_toggle_priority_clicked(self) -> None:
        task_id = self.selected_task_id()
        if task_id:
            self.toggle_priority_requested.emit(task_id)

    def _on_delete_clicked(self) -> None:
        task_id = self.selected_task_id()
        if task_id:
            self.delete_task_requested.emit(task_id)

    def set_tooltips_enabled(self, enabled: bool) -> None:
        """Nastaví alebo skryje slovenské tooltipy všetkých prvkov dialógu."""
        self._tooltips_enabled = enabled
        tooltips = {
            self.summary_label: "Počet otvorených, zlyhaných a na test čakajúcich WIP úloh.",
            self.title_edit: "Názov novej úlohy, ktorú chcete pridať do WIP.",
            self.criteria_edit: "Overiteľné kritérium dokončenia novej úlohy.",
            self.add_btn: "Pridá novú úlohu do WIP fronty.",
            self.tree: "Zoznam WIP úloh projektu. Stavy test_failed sú farebne zvýraznené.",
            self.close_awaiting_btn: "Ručne uzavrie vybranú úlohu v stave awaiting_test.",
            self.toggle_priority_btn: "Prepne vysokú prioritu vybranej WIP úlohy.",
            self.delete_btn: "Odstráni vybranú úlohu z WIP fronty.",
            self.close_dialog_btn: "Zavrie okno WIP úloh.",
        }
        for widget, text in tooltips.items():
            apply_tooltip(widget, text, enabled)
