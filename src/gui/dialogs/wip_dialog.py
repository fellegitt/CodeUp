from __future__ import annotations
#FP: [V3|ui:C] | Moderný icon-only WIP dialóg na správu úloh, priority, done_criteria a uzavretie awaiting_test.
#FD: id=ui.wip_dialog | triggers=add_task,close_awaiting_test,toggle_priority,delete_task | inputs=WipDialogTask | outputs=Qt_signals

from collections.abc import Sequence

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QProgressBar,
    QTreeWidget,
    QVBoxLayout,
    QWidget,
)

from src.gui.components.wip_tree_helper import (
    WipDialogTask,
    populate_wip_tree,
    show_wip_context_menu,
)
from src.gui.dialogs.wip_task_edit_dialog import WipTaskEditDialog
from src.gui.theme.icons import make_icon_button
from src.gui.theme.stylesheet import apply_dark_title_bar, apply_tooltip


class WipDialog(QDialog):
    """Icon-only dialóg pre správu WIP úloh projektu."""

    add_task_requested = Signal(str, str)
    add_task_full_requested = Signal(str, str, str, bool)
    edit_task_requested = Signal(str, str, str, str, bool)
    close_awaiting_requested = Signal(str)
    toggle_priority_requested = Signal(str)
    delete_task_requested = Signal(str)
    clear_done_requested = Signal()

    def __init__(self, tasks: Sequence[WipDialogTask] = (), show_tooltips: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("WIP úlohy")
        self.resize(840, 500)
        apply_dark_title_bar(self)
        self._tooltips_enabled = show_tooltips
        self._tasks_by_id: dict[str, WipDialogTask] = {}
        self._build_ui()
        self._connect_signals()
        self.set_tasks(tasks)
        self.set_tooltips_enabled(show_tooltips)

    def _build_ui(self) -> None:
        # FUNCTION-EXCEPTION: wip_dialog_layout
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(8)
        self.summary_label = QLabel("Otvorené: 0 | Dokončené: 0 / 0", self)
        self.summary_label.setObjectName("mutedLabel")
        root.addWidget(self.summary_label)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setObjectName("wipProgressBar")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("0 / 0 (0 %)")
        root.addWidget(self.progress_bar)

        add_row = QHBoxLayout()
        self.title_edit = QLineEdit(self)
        self.title_edit.setPlaceholderText("Názov novej WIP úlohy...")
        self.add_btn = make_icon_button(self, "add", obj_name="primaryButton", icon_color="#FFFFFF")
        add_row.addWidget(self.title_edit, 1)
        add_row.addWidget(self.add_btn)
        root.addLayout(add_row)

        self.tree = QTreeWidget(self)
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["Stav", "!", "Úloha"])
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        hdr = self.tree.header()
        for col, mode in ((0, QHeaderView.ResizeMode.ResizeToContents), (1, QHeaderView.ResizeMode.ResizeToContents), (2, QHeaderView.ResizeMode.Stretch)):
            hdr.setSectionResizeMode(col, mode)
        root.addWidget(self.tree, 1)

        actions = QHBoxLayout()
        self.close_awaiting_btn = make_icon_button(self, "check", obj_name="primaryButton", icon_color="#FFFFFF")
        self.close_awaiting_btn.setEnabled(False)
        self.toggle_priority_btn = make_icon_button(self, "priority")
        self.delete_btn = make_icon_button(self, "trash")
        self.clear_done_btn = make_icon_button(self, "clear")
        self.clear_done_btn.setEnabled(False)
        self.close_dialog_btn = make_icon_button(self, "close")
        for w in (self.close_awaiting_btn, self.toggle_priority_btn, self.delete_btn, self.clear_done_btn):
            actions.addWidget(w)
        actions.addStretch(1)
        actions.addWidget(self.close_dialog_btn)
        root.addLayout(actions)

    def _connect_signals(self) -> None:
        self.add_btn.clicked.connect(self._on_add_clicked)
        self.title_edit.returnPressed.connect(self._on_add_clicked)
        self.tree.currentItemChanged.connect(lambda _c, _p: self._sync_action_state())
        self.tree.customContextMenuRequested.connect(self._show_context_menu)
        self.tree.itemDoubleClicked.connect(lambda _it, _col: self._open_edit_dialog())
        self.close_awaiting_btn.clicked.connect(self._on_close_awaiting_clicked)
        self.toggle_priority_btn.clicked.connect(lambda: (tid := self.selected_task_id()) and self.toggle_priority_requested.emit(tid))
        self.delete_btn.clicked.connect(lambda: (tid := self.selected_task_id()) and self.delete_task_requested.emit(tid))
        self.clear_done_btn.clicked.connect(self.clear_done_requested.emit)
        self.close_dialog_btn.clicked.connect(self.accept)

    def set_tasks(self, tasks: Sequence[WipDialogTask]) -> None:
        self._tasks_by_id = populate_wip_tree(
            self.tree, self.progress_bar, self.summary_label, self.clear_done_btn,
            tasks, tooltips_enabled=self._tooltips_enabled,
        )
        self._sync_action_state()

    def selected_task_id(self) -> str:
        item = self.tree.currentItem()
        return str(item.data(0, Qt.ItemDataRole.UserRole) or "") if item else ""

    def _sync_action_state(self) -> None:
        task = self._tasks_by_id.get(self.selected_task_id())
        self.close_awaiting_btn.setEnabled(task is not None and task.status.strip().lower() == "awaiting_test")
        self.toggle_priority_btn.setEnabled(task is not None)
        self.delete_btn.setEnabled(task is not None)

    def _show_context_menu(self, pos: QPoint) -> None:
        show_wip_context_menu(
            self.tree, pos, self._tasks_by_id.get(self.selected_task_id()),
            any(t.status.strip().lower() == "done" for t in self._tasks_by_id.values()),
            on_add=self._open_add_dialog, on_edit=self._open_edit_dialog,
            on_delete=self.delete_task_requested.emit, on_clear_done=self.clear_done_requested.emit,
        )

    def _open_add_dialog(self) -> None:
        dlg = WipTaskEditDialog(window_title="Nová WIP úloha", show_tooltips=self._tooltips_enabled, parent=self)
        if dlg.exec() == dlg.DialogCode.Accepted and (res := dlg.result_payload()) is not None:
            self.add_task_full_requested.emit(res.title, res.done_criteria, res.note, res.priority)

    def _open_edit_dialog(self) -> None:
        task = self._tasks_by_id.get(self.selected_task_id())
        if task is None:
            return
        dlg = WipTaskEditDialog(
            window_title=f"Upraviť WIP úlohu ({task.task_id})",
            title=task.title, done_criteria=task.done_criteria, note=task.note,
            priority=task.priority, show_tooltips=self._tooltips_enabled, parent=self,
        )
        if dlg.exec() == dlg.DialogCode.Accepted and (res := dlg.result_payload()) is not None:
            self.edit_task_requested.emit(task.task_id, res.title, res.done_criteria, res.note, res.priority)

    def _on_add_clicked(self) -> None:
        if not (title := self.title_edit.text().strip()):
            return
        self.title_edit.clear()
        self.add_task_requested.emit(title, "")

    def _on_close_awaiting_clicked(self) -> None:
        task = self._tasks_by_id.get(self.selected_task_id())
        if task is not None and task.status.strip().lower() == "awaiting_test":
            self.close_awaiting_requested.emit(task.task_id)

    def set_tooltips_enabled(self, enabled: bool) -> None:
        self._tooltips_enabled = enabled
        for w, tip in (
            (self.summary_label, "Počet otvorených, zlyhaných, na test čakajúcich a dokončených WIP úloh."),
            (self.progress_bar, "Priebeh dokončenia WIP úloh podľa počtu úloh."),
            (self.title_edit, "Názov novej úlohy do WIP."),
            (self.add_btn, "Pridať novú úlohu do WIP."),
            (self.tree, "Zoznam WIP úloh projektu."),
            (self.close_awaiting_btn, "Ručne uzavrieť vybranú úlohu (awaiting_test -> done)."),
            (self.toggle_priority_btn, "Prepnúť prioritu vybranej úlohy."),
            (self.delete_btn, "Odstrániť vybranú úlohu."),
            (self.clear_done_btn, "Odstrániť všetky úplne dokončené úlohy (done) z WIP."),
            (self.close_dialog_btn, "Zavrieť WIP dialóg."),
        ):
            apply_tooltip(w, tip, enabled)
