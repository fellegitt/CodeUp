from __future__ import annotations
#FP: [V3|ui:C] | Viacstĺpcový strom súborov (Názov, Typ, Tokeny) s propagáciou priečinkov, filtrom a token metrom.
#FD: id=ui.file_tree | triggers=set_files,set_checked_files,apply_filter | inputs=rel_paths,file_tokens,query | outputs=selection_changed,auto_select_requested,git_select_requested

from collections.abc import Mapping, Sequence
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QTimer, Qt, Signal
from PySide6.QtWidgets import (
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

_LEVEL_OBJECT_NAMES: dict[str, str] = {
    "normal": "mutedLabel",
    "success": "successLabel",
    "warning": "warningLabel",
    "danger": "dangerLabel",
}


def _file_type_label(rel_path: str) -> str:
    suffix = Path(rel_path).suffix.upper()
    return suffix if suffix else "Súbor"


def _token_text(tokens: int | None) -> str:
    return f"{tokens} tok" if tokens is not None else "—"


def _is_blacklisted(rel_path: str, files: set[str], dirs: set[str], exts: set[str]) -> bool:
    norm = rel_path.strip().replace("\\", "/")
    if norm in files:
        return True
    p = Path(norm)
    if p.name in files:
        return True
    if any(part in dirs for part in p.parts[:-1]):
        return True
    return bool(p.suffix.lower() in exts)


class FileTreePanel(QWidget):
    """Viacstĺpcový komponent stromu súborov projektu s filtrom, blacklistom a sledovaním zmien."""

    selection_changed = Signal(tuple)
    auto_select_requested = Signal()
    git_select_requested = Signal()
    files_changed_on_disk = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._file_items: dict[str, QTreeWidgetItem] = {}
        self._file_tokens: dict[str, int] = {}
        self._bl_files: set[str] = set()
        self._bl_dirs: set[str] = set()
        self._bl_exts: set[str] = set()
        self._tooltips_enabled = True
        self._watcher = QFileSystemWatcher(self)
        self._watch_timer = QTimer(self)
        self._watch_timer.setSingleShot(True)
        self._watch_timer.setInterval(300)
        self._watch_timer.timeout.connect(self.files_changed_on_disk.emit)
        self._watcher.directoryChanged.connect(lambda _p: self._watch_timer.start())
        self._watcher.fileChanged.connect(lambda _p: self._watch_timer.start())
        self._build_ui()
        self.set_tooltips_enabled(True)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        top_row = QHBoxLayout()
        top_row.setSpacing(4)
        self.filter_edit = QLineEdit(self)
        self.filter_edit.setPlaceholderText("Filtrovať súbory...")
        self.filter_edit.textChanged.connect(self.apply_filter)
        top_row.addWidget(self.filter_edit, 1)

        self.auto_wip_btn = QToolButton(self)
        self.auto_wip_btn.setObjectName("iconActionBtn")
        self.auto_wip_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.auto_wip_btn.setIcon(get_icon("wip"))
        self.auto_wip_btn.setAutoRaise(True)
        self.auto_wip_btn.clicked.connect(self.auto_select_requested.emit)

        self.git_select_btn = QToolButton(self)
        self.git_select_btn.setObjectName("iconActionBtn")
        self.git_select_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.git_select_btn.setIcon(get_icon("git"))
        self.git_select_btn.setAutoRaise(True)
        self.git_select_btn.clicked.connect(self.git_select_requested.emit)

        self.clear_btn = QToolButton(self)
        self.clear_btn.setObjectName("iconActionBtn")
        self.clear_btn.setIcon(get_icon("close"))
        self.clear_btn.setAutoRaise(True)
        self.clear_btn.clicked.connect(self.clear_selection)

        for btn in (self.auto_wip_btn, self.git_select_btn, self.clear_btn):
            top_row.addWidget(btn)
        root.addLayout(top_row)

        self.budget_label = QLabel("Vybrané: 0 súborov | ~0 tokenov | 1 časť", self)
        self.budget_label.setObjectName("mutedLabel")
        root.addWidget(self.budget_label)

        self.tree = QTreeWidget(self)
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["Názov", "Typ", "Tokeny"])
        self.tree.setHeaderHidden(False)
        hdr = self.tree.header()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.itemChanged.connect(self._on_item_changed)
        root.addWidget(self.tree, 1)

    def set_tooltips_enabled(self, enabled: bool) -> None:
        """Aktualizuje slovenské tooltipy pre všetky prvky komponentu."""
        self._tooltips_enabled = enabled
        apply_tooltip(self.filter_edit, "Rýchle filtrovanie súborov projektu podľa cesty alebo názvu (Ctrl+F).", enabled)
        apply_tooltip(self.auto_wip_btn, "Automaticky zaškrtne súbory priradené k aktívnym WIP úlohám.", enabled)
        apply_tooltip(self.git_select_btn, "Automaticky zaškrtne súbory zmenené podľa Git statusu.", enabled)
        apply_tooltip(self.clear_btn, "Zruší zaškrtnutie všetkých súborov v strome.", enabled)
        apply_tooltip(self.budget_label, "Živý odhad počtu vybraných súborov, tokenov a častí prompt_XX.txt.", enabled)
        apply_tooltip(self.tree, "Strom súborov projektu (priečinky umožňujú hromadný výber podstromu).", enabled)
        self._refresh_item_tooltips()

    def set_budget_status(self, text: str, level: str = "normal") -> None:
        """Aktualizuje živý indikátor tokenového rozpočtu a jeho farebný štýl."""
        self.budget_label.setText(text)
        obj_name = _LEVEL_OBJECT_NAMES.get(level, "mutedLabel")
        if self.budget_label.objectName() != obj_name:
            self.budget_label.setObjectName(obj_name)
            self.budget_label.style().unpolish(self.budget_label)
            self.budget_label.style().polish(self.budget_label)

    def set_files(
        self,
        rel_paths: Sequence[str],
        preserve_checked: bool = True,
        file_tokens: Mapping[str, int] | None = None,
    ) -> None:
        """Naplní strom hierarchiou relatívnych ciest so zachovaním zaškrtnutých súborov."""
        prev_checked = set(self.checked_files()) if preserve_checked else set()
        if file_tokens is not None:
            self._file_tokens = {k.strip().replace("\\", "/"): v for k, v in file_tokens.items()}
        self.tree.blockSignals(True)
        self.tree.clear()
        self._file_items.clear()
        folder_nodes: dict[str, QTreeWidgetItem] = {}
        for rel_path in sorted(set(rel_paths)):
            clean = rel_path.strip().replace("\\", "/")
            if clean and not _is_blacklisted(clean, self._bl_files, self._bl_dirs, self._bl_exts):
                self._insert_path(clean, folder_nodes)
        for rel_path, item in self._file_items.items():
            if rel_path in prev_checked:
                item.setCheckState(0, Qt.CheckState.Checked)
        self._sync_all_folders(self.tree.invisibleRootItem())
        self.tree.collapseAll()
        self.tree.blockSignals(False)
        self._refresh_item_tooltips()
        self.apply_filter(self.filter_edit.text())
        if preserve_checked and prev_checked:
            self.selection_changed.emit(self.checked_files())

    def set_blacklist_patterns(
        self,
        files: Sequence[str] = (),
        dirs: Sequence[str] = (),
        extensions: Sequence[str] = (),
    ) -> None:
        """Nastaví pravidlá blacklistu pre skrytie položiek v strome súborov."""
        self._bl_files = {f.strip().replace("\\", "/") for f in files if f.strip()}
        self._bl_dirs = {d.strip().strip("/\\") for d in dirs if d.strip()}
        self._bl_exts = {
            (e.strip().lower() if e.strip().startswith(".") else f".{e.strip().lower()}")
            for e in extensions
            if e.strip()
        }

    def watch_directory(self, root_path: Path | None) -> None:
        """Sleduje zmeny súborov v koreňovom priečinku projektu a podpriečinkoch."""
        self.stop_watching()
        if root_path is None or not root_path.is_dir():
            return
        ignored = {".git", ".venv", "__pycache__", ".codeup"} | self._bl_dirs
        dirs_to_watch = [str(root_path)]
        for sub in root_path.rglob("*"):
            if sub.is_dir() and not any(part in ignored for part in sub.relative_to(root_path).parts):
                dirs_to_watch.append(str(sub))
        if dirs_to_watch:
            self._watcher.addPaths(dirs_to_watch[:256])

    def stop_watching(self) -> None:
        """Ukončí sledovanie zmien na disku."""
        self._watch_timer.stop()
        watched_dirs = self._watcher.directories()
        if watched_dirs:
            self._watcher.removePaths(watched_dirs)
        watched_files = self._watcher.files()
        if watched_files:
            self._watcher.removePaths(watched_files)

    def set_checked_files(self, rel_paths: Sequence[str]) -> None:
        """Zaškrtne zadané súbory v strome a ostatné odškrtne."""
        wanted = {p.strip().replace("\\", "/") for p in rel_paths}
        self.tree.blockSignals(True)
        for rel_path, item in self._file_items.items():
            item.setCheckState(0, Qt.CheckState.Checked if rel_path in wanted else Qt.CheckState.Unchecked)
        self._sync_all_folders(self.tree.invisibleRootItem())
        self.tree.blockSignals(False)
        self.selection_changed.emit(self.checked_files())

    def clear_selection(self) -> None:
        """Odškrtne všetky súbory v strome."""
        self.set_checked_files(())

    def checked_files(self) -> tuple[str, ...]:
        """Vráti zoradenú n-ticu relatívnych ciest zaškrtnutých súborov."""
        return tuple(
            sorted(
                rel_path
                for rel_path, item in self._file_items.items()
                if item.checkState(0) == Qt.CheckState.Checked
            )
        )

    def apply_filter(self, query: str) -> None:
        """Zobrazí len položky vyhovujúce textovému filtru a ich rodičovské priečinky."""
        needle = query.strip().lower()
        root = self.tree.invisibleRootItem()
        for idx in range(root.childCount()):
            self._filter_branch(root.child(idx), needle)

    def _get_or_create_folder(
        self, folder: str, key: str, parent_item: QTreeWidgetItem | None, folder_nodes: dict[str, QTreeWidgetItem]
    ) -> QTreeWidgetItem:
        existing = folder_nodes.get(key)
        if existing is not None:
            return existing
        node = QTreeWidgetItem([folder, "Priečinok", ""])
        node.setFlags(node.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        node.setCheckState(0, Qt.CheckState.Unchecked)
        self.tree.addTopLevelItem(node) if parent_item is None else parent_item.addChild(node)
        folder_nodes[key] = node
        return node

    def _insert_path(self, rel_path: str, folder_nodes: dict[str, QTreeWidgetItem]) -> None:
        parts = [part for part in rel_path.split("/") if part]
        if not parts:
            return
        parent_item: QTreeWidgetItem | None = None
        acc: list[str] = []
        for folder in parts[:-1]:
            acc.append(folder)
            parent_item = self._get_or_create_folder(folder, "/".join(acc), parent_item, folder_nodes)
        tokens = self._file_tokens.get(rel_path)
        leaf = QTreeWidgetItem([parts[-1], _file_type_label(rel_path), _token_text(tokens)])
        leaf.setFlags(leaf.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        leaf.setCheckState(0, Qt.CheckState.Unchecked)
        leaf.setData(0, Qt.ItemDataRole.UserRole, rel_path)
        leaf.setTextAlignment(2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.tree.addTopLevelItem(leaf) if parent_item is None else parent_item.addChild(leaf)
        self._file_items[rel_path] = leaf

    def _refresh_item_tooltips(self) -> None:
        for rel_path, item in self._file_items.items():
            if not self._tooltips_enabled:
                item.setToolTip(0, "")
                continue
            tokens = self._file_tokens.get(rel_path)
            item.setToolTip(0, f"{rel_path} (~{tokens} tokenov)" if tokens is not None else rel_path)

    def _filter_branch(self, item: QTreeWidgetItem, needle: str) -> bool:
        if item.childCount() == 0:
            rel_path = str(item.data(0, Qt.ItemDataRole.UserRole) or item.text(0)).lower()
            visible = not needle or needle in rel_path
            item.setHidden(not visible)
            return visible
        any_visible = any(self._filter_branch(item.child(idx), needle) for idx in range(item.childCount()))
        item.setHidden(not any_visible)
        if needle and any_visible:
            item.setExpanded(True)
        return any_visible

    def _set_subtree_check_state(self, item: QTreeWidgetItem, state: Qt.CheckState) -> None:
        for idx in range(item.childCount()):
            child = item.child(idx)
            child.setCheckState(0, state)
            if child.childCount() > 0:
                self._set_subtree_check_state(child, state)

    def _sync_parent_states(self, item: QTreeWidgetItem | None) -> None:
        while item is not None:
            states = {item.child(i).checkState(0) for i in range(item.childCount())}
            if states == {Qt.CheckState.Checked}:
                item.setCheckState(0, Qt.CheckState.Checked)
            elif states == {Qt.CheckState.Unchecked}:
                item.setCheckState(0, Qt.CheckState.Unchecked)
            elif states:
                item.setCheckState(0, Qt.CheckState.PartiallyChecked)
            item = item.parent()

    def _sync_all_folders(self, parent: QTreeWidgetItem) -> Qt.CheckState:
        if parent.childCount() == 0:
            return parent.checkState(0)
        states = {self._sync_all_folders(parent.child(i)) for i in range(parent.childCount())}
        state = (
            Qt.CheckState.Checked
            if states == {Qt.CheckState.Checked}
            else (Qt.CheckState.Unchecked if states == {Qt.CheckState.Unchecked} else Qt.CheckState.PartiallyChecked)
        )
        if parent is not self.tree.invisibleRootItem():
            parent.setCheckState(0, state)
        return state

    def _on_item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        if column != 0:
            return
        self.tree.blockSignals(True)
        if item.childCount() > 0 and item.checkState(0) != Qt.CheckState.PartiallyChecked:
            self._set_subtree_check_state(item, item.checkState(0))
        self._sync_parent_states(item.parent())
        self.tree.blockSignals(False)
        self.selection_changed.emit(self.checked_files())
