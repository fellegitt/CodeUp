from __future__ import annotations
#FP: [V3|ui:C] | Znovupoužiteľný editor zoznamu sekcií inštrukcií s prioritou, filtrovaním a živým odhadom tokenov.

from collections.abc import Callable, Sequence
from uuid import uuid4

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.domain.models_project import InstructionSection
from src.gui.theme.icons import get_icon
from src.gui.theme.stylesheet import apply_tooltip
from src.utils.token_utils import estimate_tokens


class SectionListEditor(QWidget):
    # Editor sekcií inštrukcií (id, title, priority, enabled, locked_priority, content).

    def __init__(
        self,
        sections: Sequence[InstructionSection],
        title_label: str,
        on_tokens_changed: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._items: list[InstructionSection] = sorted(sections, key=lambda s: (s.priority, s.title))
        self._active_index = -1
        self._on_tokens_changed = on_tokens_changed
        self._loading = False
        self._build_ui(title_label)
        self._refresh_list()
        if self._items:
            self.section_list.setCurrentRow(0)

    def _build_ui(self, title_label: str) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)
        header = QHBoxLayout()
        header.addWidget(QLabel(title_label, self))
        header.addStretch(1)
        self.tokens_label = QLabel("~0 tokenov", self)
        header.addWidget(self.tokens_label)
        root.addLayout(header)
        body = QHBoxLayout()
        self.section_list = QListWidget(self)
        self.section_list.setFixedWidth(210)
        self.section_list.currentRowChanged.connect(self._on_row_changed)
        body.addWidget(self.section_list)
        body.addLayout(self._build_editor_col(), 1)
        root.addLayout(body, 1)
        root.addLayout(self._build_action_bar())

    def _build_editor_col(self) -> QVBoxLayout:
        col = QVBoxLayout()
        meta = QHBoxLayout()
        self.enabled_check = QCheckBox("Aktívna", self)
        self.title_edit = QLineEdit(self)
        self.title_edit.setPlaceholderText("Názov sekcie (EN)")
        self.priority_spin = QSpinBox(self)
        self.priority_spin.setRange(1, 999)
        meta.addWidget(self.enabled_check)
        meta.addWidget(self.title_edit, 1)
        meta.addWidget(QLabel("Priorita:", self))
        meta.addWidget(self.priority_spin)
        col.addLayout(meta)
        self.content_edit = QPlainTextEdit(self)
        self.content_edit.setPlaceholderText("Obsah inštrukcie (EN)...")
        col.addWidget(self.content_edit, 1)
        self.enabled_check.toggled.connect(self._sync_current)
        self.title_edit.textChanged.connect(self._sync_current)
        self.priority_spin.valueChanged.connect(self._sync_current)
        self.content_edit.textChanged.connect(self._sync_current)
        return col

    def _build_action_bar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self.add_btn = QToolButton(self)
        self.add_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.add_btn.setIcon(get_icon("plus"))
        self.add_btn.clicked.connect(self._add_section)
        self.remove_btn = QToolButton(self)
        self.remove_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.remove_btn.setIcon(get_icon("trash"))
        self.remove_btn.clicked.connect(self._remove_section)
        row.addWidget(self.add_btn)
        row.addWidget(self.remove_btn)
        row.addStretch(1)
        return row

    def _refresh_list(self) -> None:
        self._loading = True
        self.section_list.clear()
        for sec in self._items:
            prefix = "[Z] " if sec.locked_priority else ""
            state = "" if sec.enabled else " (vyp.)"
            item = QListWidgetItem(f"{sec.priority}. {prefix}{sec.title}{state}")
            self.section_list.addItem(item)
        self._loading = False
        self._update_tokens()

    def _on_row_changed(self, row: int) -> None:
        if self._loading:
            return
        self._active_index = row
        valid = 0 <= row < len(self._items)
        self.enabled_check.setEnabled(valid)
        self.title_edit.setEnabled(valid)
        self.content_edit.setEnabled(valid)
        if not valid:
            self.priority_spin.setEnabled(False)
            self.remove_btn.setEnabled(False)
            return
        sec = self._items[row]
        self._loading = True
        self.enabled_check.setChecked(sec.enabled)
        self.title_edit.setText(sec.title)
        self.priority_spin.setValue(sec.priority)
        self.priority_spin.setEnabled(not sec.locked_priority)
        self.remove_btn.setEnabled(not sec.locked_priority)
        self.content_edit.setPlainText(sec.content)
        self._loading = False

    def _sync_current(self) -> None:
        if self._loading or not (0 <= self._active_index < len(self._items)):
            return
        prev = self._items[self._active_index]
        title = self.title_edit.text().strip() or prev.title
        prio = prev.priority if prev.locked_priority else int(self.priority_spin.value())
        updated = InstructionSection(
            id=prev.id,
            title=title,
            priority=prio,
            enabled=bool(self.enabled_check.isChecked()),
            locked_priority=prev.locked_priority,
            content=self.content_edit.toPlainText(),
        )
        self._items[self._active_index] = updated
        item = self.section_list.item(self._active_index)
        if item is not None:
            prefix = "[Z] " if updated.locked_priority else ""
            state = "" if updated.enabled else " (vyp.)"
            item.setText(f"{updated.priority}. {prefix}{updated.title}{state}")
        self._update_tokens()

    def _add_section(self) -> None:
        next_prio = max((s.priority for s in self._items), default=1) + 1
        new_sec = InstructionSection(
            id=f"sec_{uuid4().hex[:6]}",
            title="New Section",
            priority=next_prio,
            enabled=True,
            locked_priority=False,
            content="",
        )
        self._items.append(new_sec)
        self._refresh_list()
        self.section_list.setCurrentRow(len(self._items) - 1)

    def _remove_section(self) -> None:
        idx = self._active_index
        if not (0 <= idx < len(self._items)) or self._items[idx].locked_priority:
            return
        self._items.pop(idx)
        self._active_index = -1
        self._refresh_list()
        if self._items:
            self.section_list.setCurrentRow(min(idx, len(self._items) - 1))

    def _update_tokens(self) -> None:
        total = self.total_tokens()
        self.tokens_label.setText(f"~{total} tokenov (aktívne)")
        if self._on_tokens_changed is not None:
            self._on_tokens_changed()

    def apply_filter(self, query: str) -> None:
        needle = query.strip().lower()
        for idx, sec in enumerate(self._items):
            item = self.section_list.item(idx)
            if item is None:
                continue
            matched = not needle or needle in sec.title.lower() or needle in sec.content.lower()
            item.setHidden(not matched)

    def set_tooltips_enabled(self, enabled: bool) -> None:
        apply_tooltip(self.section_list, "Zoznam sekcií inštrukcií zoradených podľa priority.", enabled)
        apply_tooltip(self.enabled_check, "Zapne alebo vypne zaradenie sekcie do promptu.", enabled)
        apply_tooltip(self.title_edit, "Názov sekcie inštrukcie (anglicky).", enabled)
        apply_tooltip(self.priority_spin, "Priorita sekcie (1 = najvyššia).", enabled)
        apply_tooltip(self.content_edit, "Obsah sekcie v angličtine.", enabled)
        apply_tooltip(self.add_btn, "Pridá novú sekciu inštrukcií.", enabled)
        apply_tooltip(self.remove_btn, "Odstráni vybranú neuzamknutú sekciu.", enabled)

    def total_tokens(self) -> int:
        return sum(estimate_tokens(sec.content) for sec in self._items if sec.enabled and sec.content.strip())

    def collect_sections(self) -> tuple[InstructionSection, ...]:
        return tuple(sorted(self._items, key=lambda s: (s.priority, s.title)))
