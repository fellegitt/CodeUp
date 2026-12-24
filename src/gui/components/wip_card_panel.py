from __future__ import annotations
#FP: [V3|ui:C] | Interaktívna WIP karta so štatistikami kola, zoradením úloh, mazaním a návrhmi vylepšení.
#FD: id=ui.components.wip_card_panel | triggers=add_task,toggle_priority,delete_task,clear_completed,approve_proposal,reject_proposal | inputs=WipTask,RoundStats,ImprovementProposal | outputs=Qt_signals

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.gui.theme.icons import get_icon

from src.domain.enums import ImprovementCategory, WipStatus
from src.domain.models_wip import (
    PRIORITY_PREFIX,
    ImprovementProposal,
    WipRoundStats,
    WipTask,
    is_high_priority,
)
from src.gui.theme.stylesheet import apply_tooltip

_VISIBLE_PROPOSAL_CATEGORIES = frozenset({
    ImprovementCategory.UI_UX,
    ImprovementCategory.WORKFLOW,
    ImprovementCategory.SIMPLICITY,
})


def _task_sort_key(task: WipTask) -> tuple[int, int, int]:
    is_done = 1 if task.status == WipStatus.DONE else 0
    is_failed = 0 if task.status == WipStatus.TEST_FAILED else 1
    is_prio = 0 if is_high_priority(task) else 1
    return (is_done, is_failed, is_prio)


def _build_task_tooltip(task: WipTask) -> str:
    parts: list[str] = []
    if task.description.strip():
        parts.append(task.description.strip())
    if task.files:
        parts.append(f"Súbory: {', '.join(task.files)}")
    if task.last_error.strip():
        parts.append(f"Posledná chyba: {task.last_error.strip()}")
    return "\n".join(parts)


class ProposalRowWidget(QWidget):
    """Dedikovaný widget jedného riadku návrhu vylepšenia so správou tooltipov a štýlov."""

    approve_clicked = Signal(str)
    reject_clicked = Signal(str)

    def __init__(
        self,
        proposal: ImprovementProposal,
        tooltips_enabled: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._proposal_id = proposal.proposal_id
        self._raw_tooltip = proposal.description.strip()
        self.setObjectName("proposalRowWidget")
        row_layout = QHBoxLayout(self)
        row_layout.setContentsMargins(4, 2, 4, 2)
        row_layout.setSpacing(6)
        self.title_label = QLabel(f"[{proposal.category.value}] {proposal.title}", self)
        self.title_label.setObjectName("proposalTitleLabel")
        self.add_btn = self._create_action_button("add", "proposalApproveBtn")
        self.reject_btn = self._create_action_button("close", "proposalRejectBtn")
        self.add_btn.clicked.connect(lambda _=False: self.approve_clicked.emit(self._proposal_id))
        self.reject_btn.clicked.connect(lambda _=False: self.reject_clicked.emit(self._proposal_id))
        row_layout.addWidget(self.title_label, 1)
        row_layout.addWidget(self.add_btn)
        row_layout.addWidget(self.reject_btn)
        self.set_tooltips_enabled(tooltips_enabled)

    def _create_action_button(self, icon_name: str, object_name: str) -> QToolButton:
        btn = QToolButton(self)
        btn.setObjectName(object_name)
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        btn.setIcon(get_icon(icon_name))
        btn.setAutoRaise(True)
        return btn

    def set_tooltips_enabled(self, enabled: bool) -> None:
        """Nastaví alebo skryje tooltipy nadpisu a tlačidiel riadku návrhu."""
        apply_tooltip(self.title_label, self._raw_tooltip, enabled)
        apply_tooltip(self.add_btn, "Schváli návrh a pridá ho ako úlohu do WIP.", enabled)
        apply_tooltip(self.reject_btn, "Zamietne a odstráni tento návrh vylepšenia.", enabled)


class WipCardPanel(QWidget):
    """Kompaktná WIP karta s prehľadom kola, krokmi a návrhmi vylepšení."""

    add_task_requested = Signal(str)
    toggle_priority_requested = Signal(str)
    delete_task_requested = Signal(str)
    clear_completed_requested = Signal()
    approve_proposal_requested = Signal(str)
    reject_proposal_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tooltips_enabled = True
        self._proposal_rows: list[ProposalRowWidget] = []
        self._task_tooltips: list[tuple[QListWidgetItem, str]] = []
        self._build_ui()
        self._connect_signals()
        self.set_tooltips_enabled(True)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.stats_label = QLabel("Kolo #1 | Ukončené: 0 | Zlyhané: 0 | Nové: 0 | Auto-tech: 0 | Aktívne: 0", self)
        self.stats_label.setObjectName("mutedLabel")
        layout.addWidget(self.stats_label)
        layout.addLayout(self._build_quick_row())
        layout.addWidget(QLabel("Aktívna WIP fronta:", self))
        self.wip_list = QListWidget(self)
        layout.addWidget(self.wip_list, 2)
        layout.addLayout(self._build_wip_buttons())
        layout.addWidget(QLabel("Návrhy vylepšení (ui_ux, workflow, simplicity):", self))
        self.proposals_list = QListWidget(self)
        layout.addWidget(self.proposals_list, 1)

    def _build_quick_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self.quick_task_edit = QLineEdit(self)
        self.quick_task_edit.setPlaceholderText("Rýchle pridanie WIP úlohy...")
        self.add_task_btn = QToolButton(self)
        self.add_task_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.add_task_btn.setIcon(get_icon("add"))
        self.add_task_btn.setAutoRaise(True)
        row.addWidget(self.quick_task_edit, 1)
        row.addWidget(self.add_task_btn)
        return row

    def _build_wip_buttons(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self.toggle_priority_btn = QToolButton(self)
        self.toggle_priority_btn.setIcon(get_icon("priority"))
        self.delete_task_btn = QToolButton(self)
        self.delete_task_btn.setIcon(get_icon("trash"))
        self.clear_completed_btn = QToolButton(self)
        self.clear_completed_btn.setIcon(get_icon("clear"))
        for btn in (self.toggle_priority_btn, self.delete_task_btn, self.clear_completed_btn):
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            btn.setAutoRaise(True)
            row.addWidget(btn)
        return row

    def _connect_signals(self) -> None:
        self.add_task_btn.clicked.connect(self._emit_add_task)
        self.quick_task_edit.returnPressed.connect(self._emit_add_task)
        self.toggle_priority_btn.clicked.connect(self._emit_toggle_priority)
        self.delete_task_btn.clicked.connect(self._emit_delete_task)
        self.clear_completed_btn.clicked.connect(self.clear_completed_requested.emit)

    def _emit_add_task(self) -> None:
        title = self.quick_task_edit.text().strip()
        if not title:
            return
        self.quick_task_edit.clear()
        self.add_task_requested.emit(title)

    def _emit_toggle_priority(self) -> None:
        item = self.wip_list.currentItem()
        if item is not None:
            self.toggle_priority_requested.emit(str(item.data(Qt.ItemDataRole.UserRole) or ""))

    def _emit_delete_task(self) -> None:
        item = self.wip_list.currentItem()
        if item is not None:
            self.delete_task_requested.emit(str(item.data(Qt.ItemDataRole.UserRole) or ""))

    def render_round_stats(self, stats: WipRoundStats) -> None:
        """Aktualizuje horný pruh štatistík aktuálneho kola."""
        self.stats_label.setText(
            f"Kolo #{stats.round_number} | Ukončené: {stats.done_count} | "
            f"Zlyhané: {stats.failed_count} | Nové: {stats.added_count} | "
            f"Auto-tech: {stats.auto_tech_count} | Aktívne: {stats.active_count}"
        )

    def render_tasks(self, tasks: tuple[WipTask, ...]) -> None:
        """Vykreslí WIP kroky zoradené podľa priority a stavu bez zdvojeného [!]."""
        self.wip_list.clear()
        self._task_tooltips.clear()
        for task in sorted(tasks, key=_task_sort_key):
            high = is_high_priority(task)
            clean_title = (
                task.title[len(PRIORITY_PREFIX):].strip()
                if task.title.startswith(PRIORITY_PREFIX)
                else task.title
            )
            prio = f"{PRIORITY_PREFIX} " if high else ""
            item = QListWidgetItem(f"{prio}[{task.status.value}] {clean_title or task.title}")
            item.setData(Qt.ItemDataRole.UserRole, task.task_id)
            raw_tip = _build_task_tooltip(task)
            item.setToolTip(raw_tip if self._tooltips_enabled else "")
            self._task_tooltips.append((item, raw_tip))
            self.wip_list.addItem(item)

    def render_proposals(self, proposals: tuple[ImprovementProposal, ...]) -> None:
        """Vykreslí návrhy vylepšení s 1-klik tlačidlami Pridať do WIP a Zamietnuť."""
        self._proposal_rows.clear()
        self.proposals_list.clear()
        for prop in proposals:
            if prop.accepted or prop.category not in _VISIBLE_PROPOSAL_CATEGORIES:
                continue
            self._add_proposal_row(prop)

    def _add_proposal_row(self, prop: ImprovementProposal) -> None:
        item = QListWidgetItem(self.proposals_list)
        item.setData(Qt.ItemDataRole.UserRole, prop.proposal_id)
        row_widget = ProposalRowWidget(
            prop,
            tooltips_enabled=self._tooltips_enabled,
            parent=self.proposals_list,
        )
        row_widget.approve_clicked.connect(self.approve_proposal_requested.emit)
        row_widget.reject_clicked.connect(self.reject_proposal_requested.emit)
        item.setSizeHint(row_widget.sizeHint())
        self.proposals_list.addItem(item)
        self.proposals_list.setItemWidget(item, row_widget)
        self._proposal_rows.append(row_widget)

    def set_tooltips_enabled(self, enabled: bool) -> None:
        """Nastaví alebo skryje slovenské tooltipy všetkých prvkov WIP karty."""
        self._tooltips_enabled = enabled
        tooltips = {
            self.stats_label: "Súhrnné štatistiky aktuálneho kola implementácie.",
            self.quick_task_edit: "Názov novej úlohy na rýchle pridanie do WIP fronty.",
            self.add_task_btn: "Pridá zadanú úlohu do aktívnej WIP fronty.",
            self.wip_list: "Zoznam WIP úloh projektu zoradený podľa stavu a priority.",
            self.toggle_priority_btn: "Prepne vysokú prioritu [!] vybranej WIP úlohy.",
            self.delete_task_btn: "Odstráni vybranú úlohu z WIP fronty.",
            self.clear_completed_btn: "Odstráni dokončené úlohy zo zobrazenej WIP fronty.",
            self.proposals_list: "Návrhy vylepšení pre kategórie ui_ux, workflow a simplicity.",
        }
        for widget, text in tooltips.items():
            apply_tooltip(widget, text, enabled)
        for item, raw_tip in self._task_tooltips:
            item.setToolTip(raw_tip if enabled else "")
        for row_widget in self._proposal_rows:
            row_widget.set_tooltips_enabled(enabled)
