from __future__ import annotations
#FP: [V3|ui:C] | Strom súborov projektu s rýchlym textovým filtrom, zaškrtávaním a akciou Auto-vybrať z WIP.
#FD: id=ui.file_tree | triggers=set_files,set_checked_files,apply_filter | inputs=rel_paths,query | outputs=selection_changed,auto_select_requested

from collections.abc import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.gui.theme.stylesheet import apply_tooltip


class FileTreePanel(QWidget):
    """Komponent stromu súborov projektu s filtrom a zaškrtávaním súborov."""

    selection_changed = Signal(tuple)
    auto_select_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._file_items: dict[str, QTreeWidgetItem] = {}
        self._tooltips_enabled = True
        self._build_ui()
        self.set_tooltips_enabled(True)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        self.filter_edit = QLineEdit(self)
        self.filter_edit.setPlaceholderText("Filtrovať súbory...")
        self.filter_edit.textChanged.connect(self.apply_filter)
        root.addWidget(self.filter_edit)

        actions_row = QHBoxLayout()
        actions_row.setSpacing(6)
        self.auto_wip_btn = QPushButton("Auto-vybrať z WIP", self)
        self.auto_wip_btn.clicked.connect(self.auto_select_requested.emit)
        self.clear_btn = QPushButton("Zrušiť výber", self)
        self.clear_btn.clicked.connect(self.clear_selection)
        actions_row.addWidget(self.auto_wip_btn)
        actions_row.addWidget(self.clear_btn)
        root.addLayout(actions_row)

        self.tree = QTreeWidget(self)
        self.tree.setHeaderHidden(True)
        self.tree.itemChanged.connect(self._on_item_changed)
        root.addWidget(self.tree, 1)

    def set_tooltips_enabled(self, enabled: bool) -> None:
        """Aktualizuje slovenské tooltipy pre všetky prvky komponentu."""
        self._tooltips_enabled = enabled
        apply_tooltip(self.filter_edit, "Rýchle filtrovanie súborov projektu podľa cesty alebo názvu.", enabled)
        apply_tooltip(self.auto_wip_btn, "Automaticky zaškrtne súbory priradené k aktívnym WIP úlohám.", enabled)
        apply_tooltip(self.clear_btn, "Zruší zaškrtnutie všetkých súborov v strome.", enabled)
        apply_tooltip(self.tree, "Strom súborov projektu na výber kontextu pre AI prompt.", enabled)

    def set_files(self, rel_paths: Sequence[str]) -> None:
        """Naplní strom hierarchiou relatívnych ciest projektu."""
        self.tree.blockSignals(True)
        self.tree.clear()
        self._file_items.clear()
        folder_nodes: dict[str, QTreeWidgetItem] = {}
        for rel_path in sorted(set(rel_paths)):
            clean = rel_path.strip().replace("\\", "/")
            if not clean:
                continue
            self._insert_path(clean, folder_nodes)
        self.tree.expandToDepth(1)
        self.tree.blockSignals(False)
        self.apply_filter(self.filter_edit.text())

    def set_checked_files(self, rel_paths: Sequence[str]) -> None:
        """Zaškrtne zadané súbory v strome a ostatné odškrtne."""
        wanted = {p.strip().replace("\\", "/") for p in rel_paths}
        self.tree.blockSignals(True)
        for rel_path, item in self._file_items.items():
            state = Qt.CheckState.Checked if rel_path in wanted else Qt.CheckState.Unchecked
            item.setCheckState(0, state)
        self.tree.blockSignals(False)
        self.selection_changed.emit(self.checked_files())

    def clear_selection(self) -> None:
        """Odškrtne všetky súbory v strome."""
        self.set_checked_files(())

    def checked_files(self) -> tuple[str, ...]:
        """Vráti zoradenú n-ticu relatívnych ciest zaškrtnutých súborov."""
        selected = [
            rel_path
            for rel_path, item in self._file_items.items()
            if item.checkState(0) == Qt.CheckState.Checked
        ]
        return tuple(sorted(selected))

    def apply_filter(self, query: str) -> None:
        """Zobrazí len položky vyhovujúce textovému filtru a ich rodičovské priečinky."""
        needle = query.strip().lower()
        root = self.tree.invisibleRootItem()
        for idx in range(root.childCount()):
            self._filter_branch(root.child(idx), needle)

    def _insert_path(self, rel_path: str, folder_nodes: dict[str, QTreeWidgetItem]) -> None:
        parts = [part for part in rel_path.split("/") if part]
        if not parts:
            return
        parent_item: QTreeWidgetItem | None = None
        acc: list[str] = []
        for folder in parts[:-1]:
            acc.append(folder)
            key = "/".join(acc)
            node = folder_nodes.get(key)
            if node is None:
                node = QTreeWidgetItem([folder])
                node.setFlags(node.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
                if parent_item is None:
                    self.tree.addTopLevelItem(node)
                else:
                    parent_item.addChild(node)
                folder_nodes[key] = node
            parent_item = node
        leaf = QTreeWidgetItem([parts[-1]])
        leaf.setFlags(leaf.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        leaf.setCheckState(0, Qt.CheckState.Unchecked)
        leaf.setData(0, Qt.ItemDataRole.UserRole, rel_path)
        if parent_item is None:
            self.tree.addTopLevelItem(leaf)
        else:
            parent_item.addChild(leaf)
        self._file_items[rel_path] = leaf

    def _filter_branch(self, item: QTreeWidgetItem, needle: str) -> bool:
        if item.childCount() == 0:
            rel_path = str(item.data(0, Qt.ItemDataRole.UserRole) or item.text(0)).lower()
            visible = not needle or needle in rel_path
            item.setHidden(not visible)
            return visible
        any_visible = False
        for idx in range(item.childCount()):
            if self._filter_branch(item.child(idx), needle):
                any_visible = True
        item.setHidden(not any_visible)
        if needle and any_visible:
            item.setExpanded(True)
        return any_visible

    def _on_item_changed(self, item: QTreeWidgetItem, _column: int) -> None:
        if item.data(0, Qt.ItemDataRole.UserRole):
            self.selection_changed.emit(self.checked_files())
