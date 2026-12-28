from __future__ import annotations
#FP: [V3|ui:C] | Karta editora inštrukcií s ľavou navigáciou (Manifest + sekcie), QSplitterom a kontextovým menu.
#FD: id=ui.instructions_sections_tab | triggers=add_section,remove_selected_section,apply_filter,collect | inputs=manifest,sections | outputs=manifest,sections

from collections.abc import Callable, Sequence
from uuid import uuid4

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from src.domain.models_project import InstructionSection
from src.gui.theme.icons import get_icon
from src.gui.theme.stylesheet import apply_tooltip
from src.utils.token_utils import estimate_tokens

MANIFEST_NAV_LABEL = "Manifest"


class ManifestSectionsTab(QWidget):
    """Karta inštrukcií s ľavou navigáciou: prvá položka Manifest (neodstrániteľná), ďalšie sú sekcie."""

    def __init__(
        self,
        manifest: str,
        sections: Sequence[InstructionSection],
        manifest_label: str,
        sections_label: str,
        manifest_tooltip: str,
        on_tokens_changed: Callable[[], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_tokens_changed = on_tokens_changed
        self._manifest_tooltip = manifest_tooltip
        self._items = sorted(sections, key=lambda s: (s.priority, s.title))
        self._active_sec_index = -1
        self._loading = False
        self._build_layout(manifest, manifest_label, sections_label)
        self._refresh_nav_list(select_row=0)
        self._update_tokens()

    def _build_layout(self, manifest: str, manifest_label: str, sections_label: str) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(10)
        nav_container = QWidget(self)
        nav_col = QVBoxLayout(nav_container)
        nav_col.setContentsMargins(0, 0, 0, 0)
        nav_col.setSpacing(6)
        nav_title = QLabel(sections_label, nav_container)
        nav_title.setObjectName("mutedLabel")
        nav_col.addWidget(nav_title)
        self.nav_list = QListWidget(nav_container)
        self.nav_list.setObjectName("instructionsNavList")
        self.nav_list.setMinimumWidth(140)
        self.nav_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.nav_list.customContextMenuRequested.connect(self._show_nav_context_menu)
        self.nav_list.currentRowChanged.connect(self._on_nav_row_changed)
        nav_col.addWidget(self.nav_list, 1)

        self.content_stack = QStackedWidget(self)
        self.content_stack.addWidget(self._build_manifest_page(manifest, manifest_label))
        self.content_stack.addWidget(self._build_section_page())

        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.addWidget(nav_container)
        self.splitter.addWidget(self.content_stack)
        self.splitter.setSizes([220, 600])
        root.addWidget(self.splitter, 1)

    def _build_manifest_page(self, manifest: str, manifest_label: str) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        m_row = QHBoxLayout()
        lock_lbl = QLabel(page)
        lock_lbl.setPixmap(get_icon("lock", size=14).pixmap(14, 14))
        m_row.addWidget(lock_lbl)
        m_row.addWidget(QLabel(manifest_label, page))
        m_row.addStretch(1)
        self.manifest_tokens_label = QLabel("~0 tokenov", page)
        self.manifest_tokens_label.setObjectName("mutedLabel")
        m_row.addWidget(self.manifest_tokens_label)
        layout.addLayout(m_row)
        self.manifest_edit = QPlainTextEdit(manifest, page)
        self.manifest_edit.textChanged.connect(self._update_tokens)
        layout.addWidget(self.manifest_edit, 1)
        return page

    def _build_section_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        meta = QHBoxLayout()
        self.enabled_check = QCheckBox("Aktívna", page)
        self.title_edit = QLineEdit(page)
        self.title_edit.setPlaceholderText("Názov sekcie (EN)")
        self.priority_spin = QSpinBox(page)
        self.priority_spin.setRange(1, 999)
        self.section_tokens_label = QLabel("~0 tokenov", page)
        self.section_tokens_label.setObjectName("mutedLabel")
        for w in (self.enabled_check, self.title_edit, QLabel("Priorita:", page), self.priority_spin, self.section_tokens_label):
            meta.addWidget(w, 1 if w is self.title_edit else 0)
        layout.addLayout(meta)
        self.content_edit = QPlainTextEdit(page)
        self.content_edit.setPlaceholderText("Obsah inštrukcie (EN)...")
        layout.addWidget(self.content_edit, 1)
        for sig in (self.enabled_check.toggled, self.title_edit.textChanged, self.priority_spin.valueChanged, self.content_edit.textChanged):
            sig.connect(self._sync_current_section)
        return page

    def _format_nav_title(self, sec: InstructionSection) -> str:
        return f"{sec.title}{'' if sec.enabled else ' (vyp.)'}"

    def _refresh_nav_list(self, select_row: int = 0) -> None:
        self._loading = True
        self.nav_list.clear()
        manifest_item = QListWidgetItem(get_icon("lock", size=13), MANIFEST_NAV_LABEL)
        manifest_item.setData(Qt.ItemDataRole.UserRole, "__manifest__")
        self.nav_list.addItem(manifest_item)
        for idx, sec in enumerate(self._items):
            icon_name = "lock" if sec.locked_priority else "rules"
            item = QListWidgetItem(get_icon(icon_name, size=13), self._format_nav_title(sec))
            item.setData(Qt.ItemDataRole.UserRole, idx)
            self.nav_list.addItem(item)
        self._loading = False
        clamped = max(0, min(select_row, self.nav_list.count() - 1))
        self.nav_list.setCurrentRow(clamped)
        self._on_nav_row_changed(clamped)

    def _on_nav_row_changed(self, row: int) -> None:
        if self._loading:
            return
        if row <= 0 or (row - 1) >= len(self._items):
            self._active_sec_index = -1
            self.content_stack.setCurrentIndex(0)
            return
        self._active_sec_index = row - 1
        sec = self._items[self._active_sec_index]
        self._loading = True
        self.enabled_check.setChecked(sec.enabled)
        self.title_edit.setText(sec.title)
        self.priority_spin.setValue(sec.priority)
        self.priority_spin.setEnabled(not sec.locked_priority)
        self.content_edit.setPlainText(sec.content)
        self.section_tokens_label.setText(f"~{estimate_tokens(sec.content)} tokenov")
        self._loading = False
        self.content_stack.setCurrentIndex(1)

    def _sync_current_section(self) -> None:
        if self._loading or not (0 <= self._active_sec_index < len(self._items)):
            return
        prev = self._items[self._active_sec_index]
        upd = InstructionSection(
            prev.id,
            self.title_edit.text().strip() or prev.title,
            prev.priority if prev.locked_priority else int(self.priority_spin.value()),
            bool(self.enabled_check.isChecked()),
            prev.locked_priority,
            self.content_edit.toPlainText(),
        )
        self._items[self._active_sec_index] = upd
        if (item := self.nav_list.item(self._active_sec_index + 1)) is not None:
            item.setText(self._format_nav_title(upd))
        self.section_tokens_label.setText(f"~{estimate_tokens(upd.content)} tokenov")
        self._update_tokens()

    def _can_delete_row(self, row: int) -> bool:
        if row <= 0 or (row - 1) >= len(self._items):
            return False
        return not self._items[row - 1].locked_priority

    def _show_nav_context_menu(self, pos: QPoint) -> None:
        item = self.nav_list.itemAt(pos)
        if item is not None:
            self.nav_list.setCurrentItem(item)
        row = self.nav_list.currentRow()
        menu = QMenu(self.nav_list)
        add_act = QAction(get_icon("add"), "Pridať", menu)
        add_act.triggered.connect(self.add_section)
        menu.addAction(add_act)
        del_act = QAction(get_icon("trash"), "Odstrániť", menu)
        del_act.setEnabled(self._can_delete_row(row))
        del_act.triggered.connect(self.remove_selected_section)
        menu.addAction(del_act)
        menu.exec(self.nav_list.viewport().mapToGlobal(pos))

    def add_section(self) -> None:
        next_prio = max((s.priority for s in self._items), default=1) + 1
        self._items.append(InstructionSection(f"sec_{uuid4().hex[:6]}", "New Section", next_prio, True, False, ""))
        self._refresh_nav_list(select_row=len(self._items))
        self._update_tokens()

    def remove_selected_section(self) -> None:
        row = self.nav_list.currentRow()
        if not self._can_delete_row(row):
            return
        self._items.pop(row - 1)
        self._active_sec_index = -1
        self._refresh_nav_list(select_row=max(0, row - 1))
        self._update_tokens()

    def _update_tokens(self) -> None:
        self.manifest_tokens_label.setText(f"~{estimate_tokens(self.manifest_edit.toPlainText())} tokenov")
        self._on_tokens_changed()

    def apply_filter(self, query: str) -> None:
        needle = query.strip().lower()
        if (m_item := self.nav_list.item(0)) is not None:
            m_hit = not needle or needle in MANIFEST_NAV_LABEL.lower() or needle in self.manifest_edit.toPlainText().lower()
            m_item.setHidden(not m_hit)
        for idx, sec in enumerate(self._items):
            if (item := self.nav_list.item(idx + 1)) is not None:
                item.setHidden(bool(needle) and needle not in sec.title.lower() and needle not in sec.content.lower())

    def set_tooltips_enabled(self, enabled: bool) -> None:
        for w, tip in (
            (self.nav_list, "Navigácia inštrukcií (Manifest sa nedá vymazať). Pravý klik: Pridať / Odstrániť."),
            (self.manifest_edit, self._manifest_tooltip),
            (self.enabled_check, "Zapnúť/vypnúť zaradenie sekcie do promptu."),
            (self.title_edit, "Názov sekcie inštrukcie (EN)."),
            (self.priority_spin, "Priorita sekcie (1 = najvyššia)."),
            (self.content_edit, "Obsah sekcie (EN)."),
        ):
            apply_tooltip(w, tip, enabled)

    def total_tokens(self) -> int:
        sec_tokens = sum(estimate_tokens(s.content) for s in self._items if s.enabled and s.content.strip())
        return estimate_tokens(self.manifest_edit.toPlainText()) + sec_tokens

    def collect(self) -> tuple[str, tuple[InstructionSection, ...]]:
        ordered = tuple(sorted(self._items, key=lambda s: (s.priority, s.title)))
        return self.manifest_edit.toPlainText().strip(), ordered
