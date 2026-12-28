from __future__ import annotations
#FP: [V3|ui:C] | Znovupoužiteľný icon-only editor zoznamu sekcií inštrukcií s prioritou, filtrovaním a tokenmi.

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
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from src.domain.models_project import InstructionSection
from src.gui.theme.icons import make_icon_button
from src.gui.theme.stylesheet import apply_tooltip
from src.utils.token_utils import estimate_tokens


class SectionListEditor(QWidget):
    """Editor sekcií inštrukcií (id, title, priority, enabled, locked_priority, content)."""

    def __init__(
        self, sections: Sequence[InstructionSection], title_label: str,
        on_tokens_changed: Callable[[], None] | None = None, parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._items = sorted(sections, key=lambda s: (s.priority, s.title))
        self._active_index, self._on_tokens_changed, self._loading = -1, on_tokens_changed, False
        self._build_ui(title_label)
        self._refresh_list()
        if self._items:
            self.section_list.setCurrentRow(0)

    def _build_ui(self, title_label: str) -> None:
        # FUNCTION-EXCEPTION: qt_section_editor_layout
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)
        hdr = QHBoxLayout()
        hdr.addWidget(QLabel(title_label, self))
        hdr.addStretch(1)
        self.tokens_label = QLabel("~0 tokenov", self)
        self.tokens_label.setObjectName("mutedLabel")
        hdr.addWidget(self.tokens_label)
        root.addLayout(hdr)

        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.section_list = QListWidget(self.splitter)
        self.section_list.setMinimumWidth(140)
        self.section_list.currentRowChanged.connect(self._on_row_changed)
        self.splitter.addWidget(self.section_list)

        right = QWidget(self.splitter)
        col = QVBoxLayout(right)
        col.setContentsMargins(0, 0, 0, 0)
        meta = QHBoxLayout()
        self.enabled_check = QCheckBox("Aktívna", right)
        self.title_edit = QLineEdit(right)
        self.title_edit.setPlaceholderText("Názov sekcie (EN)")
        self.priority_spin = QSpinBox(right)
        self.priority_spin.setRange(1, 999)
        for w in (self.enabled_check, self.title_edit, QLabel("Priorita:", right), self.priority_spin):
            meta.addWidget(w, 1 if w is self.title_edit else 0)
        col.addLayout(meta)
        self.content_edit = QPlainTextEdit(right)
        self.content_edit.setPlaceholderText("Obsah inštrukcie (EN)...")
        col.addWidget(self.content_edit, 1)
        for sig in (self.enabled_check.toggled, self.title_edit.textChanged, self.priority_spin.valueChanged, self.content_edit.textChanged):
            sig.connect(self._sync_current)
        self.splitter.addWidget(right)
        self.splitter.setSizes([200, 560])
        root.addWidget(self.splitter, 1)

        bar = QHBoxLayout()
        self.add_btn = make_icon_button(self, "add")
        self.add_btn.clicked.connect(self._add_section)
        self.remove_btn = make_icon_button(self, "trash")
        self.remove_btn.clicked.connect(self._remove_section)
        bar.addWidget(self.add_btn)
        bar.addWidget(self.remove_btn)
        bar.addStretch(1)
        root.addLayout(bar)

    def _fmt(self, sec: InstructionSection) -> str:
        return f"{sec.priority}. {'[Z] ' if sec.locked_priority else ''}{sec.title}{'' if sec.enabled else ' (vyp.)'}"

    def _refresh_list(self) -> None:
        self._loading = True
        self.section_list.clear()
        for sec in self._items:
            self.section_list.addItem(QListWidgetItem(self._fmt(sec)))
        self._loading = False
        self._update_tokens()

    def _on_row_changed(self, row: int) -> None:
        if self._loading:
            return
        self._active_index = row
        valid = 0 <= row < len(self._items)
        for w in (self.enabled_check, self.title_edit, self.content_edit):
            w.setEnabled(valid)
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
        upd = InstructionSection(
            prev.id, self.title_edit.text().strip() or prev.title,
            prev.priority if prev.locked_priority else int(self.priority_spin.value()),
            bool(self.enabled_check.isChecked()), prev.locked_priority, self.content_edit.toPlainText(),
        )
        self._items[self._active_index] = upd
        if (item := self.section_list.item(self._active_index)) is not None:
            item.setText(self._fmt(upd))
        self._update_tokens()

    def _add_section(self) -> None:
        self._items.append(InstructionSection(f"sec_{uuid4().hex[:6]}", "New Section", max((s.priority for s in self._items), default=1) + 1, True, False, ""))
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
        self.tokens_label.setText(f"~{self.total_tokens()} tokenov (aktívne)")
        if self._on_tokens_changed is not None:
            self._on_tokens_changed()

    def apply_filter(self, query: str) -> None:
        needle = query.strip().lower()
        for idx, sec in enumerate(self._items):
            if (item := self.section_list.item(idx)) is not None:
                item.setHidden(bool(needle) and needle not in sec.title.lower() and needle not in sec.content.lower())

    def set_tooltips_enabled(self, enabled: bool) -> None:
        for w, tip in (
            (self.section_list, "Zoznam sekcií inštrukcií podľa priority."),
            (self.enabled_check, "Zapnúť/vypnúť zaradenie sekcie do promptu."),
            (self.title_edit, "Názov sekcie inštrukcie (EN)."),
            (self.priority_spin, "Priorita sekcie (1 = najvyššia)."),
            (self.content_edit, "Obsah sekcie (EN)."),
            (self.add_btn, "Pridať novú sekciu."),
            (self.remove_btn, "Odstrániť vybranú sekciu."),
        ):
            apply_tooltip(w, tip, enabled)

    def total_tokens(self) -> int:
        return sum(estimate_tokens(s.content) for s in self._items if s.enabled and s.content.strip())

    def collect_sections(self) -> tuple[InstructionSection, ...]:
        return tuple(sorted(self._items, key=lambda s: (s.priority, s.title)))
