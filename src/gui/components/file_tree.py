from __future__ import annotations
#FP: [V3|ui:C] | Opt-in strom súborov (Názov, Typ, Tokeny) s icon-only akciami, filtrom a token metrom.
#FD: id=ui.file_tree | triggers=set_files,set_checked_files,apply_filter | inputs=rel_paths,file_tokens,query | outputs=selection_changed

from collections.abc import Mapping, Sequence
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QPoint, QSize, QTimer, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.gui.theme.icons import get_file_type_icon, get_icon, make_icon_button
from src.gui.theme.stylesheet import apply_tooltip

_LEVEL_NAMES: dict[str, str] = {"normal": "mutedLabel", "success": "successLabel", "warning": "warningLabel", "danger": "dangerLabel"}


def _is_blacklisted(rel_path: str, files: set[str], dirs: set[str], exts: set[str]) -> bool:
    norm = rel_path.strip().replace("\\", "/")
    p = Path(norm)
    return norm in files or p.name in files or any(part in dirs for part in p.parts[:-1]) or p.suffix.lower() in exts


def _path_sort_key(rel_path: str) -> tuple[tuple[int, str], ...]:
    parts = [p for p in rel_path.strip().replace("\\", "/").split("/") if p]
    return tuple((1 if i == len(parts) - 1 else 0, part.lower()) for i, part in enumerate(parts))


class FileTreePanel(QWidget):
    """Viacstĺpcový komponent stromu súborov projektu s filtrom, blacklistom a sledovaním zmien."""

    selection_changed = Signal(tuple)
    files_changed_on_disk = Signal()
    blacklist_pattern_requested = Signal(str)
    open_file_requested = Signal(str)
    delete_path_requested = Signal(str, bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        # FUNCTION-EXCEPTION: file_tree_layout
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

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)
        top = QHBoxLayout()
        self.filter_edit = QLineEdit(self)
        self.filter_edit.setPlaceholderText("Filtrovať súbory...")
        self.filter_edit.textChanged.connect(self.apply_filter)
        self.clear_btn = make_icon_button(self, "close")
        self.clear_btn.clicked.connect(self.clear_selection)
        top.addWidget(self.filter_edit, 1)
        top.addWidget(self.clear_btn)
        root.addLayout(top)
        self.budget_label = QLabel("Vybrané: 0 súborov | ~0 tokenov | 1 časť", self)
        self.budget_label.setObjectName("mutedLabel")
        root.addWidget(self.budget_label)
        self.tree = QTreeWidget(self)
        self.tree.setObjectName("fileTreeWidget")
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["Názov", "Typ", "Tok"])
        self.tree.setUniformRowHeights(True)
        self.tree.setIconSize(QSize(16, 16))
        self.tree.setIndentation(16)
        self.tree.setRootIsDecorated(True)
        self.tree.setItemsExpandable(True)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_context_menu)
        hdr = self.tree.header()
        hdr.setMinimumSectionSize(36)
        for col, mode in ((0, QHeaderView.ResizeMode.Stretch), (1, QHeaderView.ResizeMode.ResizeToContents), (2, QHeaderView.ResizeMode.ResizeToContents)):
            hdr.setSectionResizeMode(col, mode)
        self.tree.itemChanged.connect(self._on_item_changed)
        root.addWidget(self.tree, 1)
        self.set_tooltips_enabled(True)

    def set_tooltips_enabled(self, enabled: bool) -> None:
        self._tooltips_enabled = enabled
        for w, tip in (
            (self.filter_edit, "Filtrovanie súborov podľa cesty (Ctrl+F)."),
            (self.clear_btn, "Zrušiť zaškrtnutie všetkých súborov."),
            (self.budget_label, "Živý odhad vybraných súborov a tokenov."),
            (self.tree, "Opt-in strom súborov projektu."),
        ):
            apply_tooltip(w, tip, enabled)
        self._refresh_item_tooltips()

    def set_budget_status(self, text: str, level: str = "normal") -> None:
        self.budget_label.setText(text)
        obj = _LEVEL_NAMES.get(level, "mutedLabel")
        if self.budget_label.objectName() != obj:
            self.budget_label.setObjectName(obj)
            self.budget_label.style().unpolish(self.budget_label)
            self.budget_label.style().polish(self.budget_label)

    def set_files(self, rel_paths: Sequence[str], preserve_checked: bool = True, file_tokens: Mapping[str, int] | None = None) -> None:
        prev_checked = set(self.checked_files()) if preserve_checked else set()
        if file_tokens is not None:
            self._file_tokens = {k.strip().replace("\\", "/"): v for k, v in file_tokens.items()}
        self.tree.blockSignals(True)
        self.tree.clear()
        self._file_items.clear()
        folders: dict[str, QTreeWidgetItem] = {}
        for rel in sorted(set(rel_paths), key=_path_sort_key):
            clean = rel.strip().replace("\\", "/")
            if clean and not _is_blacklisted(clean, self._bl_files, self._bl_dirs, self._bl_exts):
                self._insert_path(clean, folders)
        for rel, item in self._file_items.items():
            if rel in prev_checked:
                item.setCheckState(0, Qt.CheckState.Checked)
        self._sync_all_folders(self.tree.invisibleRootItem())
        self.tree.collapseAll()
        self.tree.blockSignals(False)
        self._refresh_item_tooltips()
        self.apply_filter(self.filter_edit.text())
        if preserve_checked and prev_checked:
            self.selection_changed.emit(self.checked_files())

    def set_blacklist_patterns(self, files: Sequence[str] = (), dirs: Sequence[str] = (), extensions: Sequence[str] = ()) -> None:
        self._bl_files = {f.strip().replace("\\", "/") for f in files if f.strip()}
        self._bl_dirs = {d.strip().strip("/\\") for d in dirs if d.strip()}
        self._bl_exts = {(e.strip().lower() if e.strip().startswith(".") else f".{e.strip().lower()}") for e in extensions if e.strip()}

    def watch_directory(self, root_path: Path | None) -> None:
        self.stop_watching()
        if root_path is None or not root_path.is_dir():
            return
        ignored = {".git", ".venv", "__pycache__", ".codeup"} | self._bl_dirs
        dirs = [str(root_path)] + [str(sub) for sub in root_path.rglob("*") if sub.is_dir() and not any(p in ignored for p in sub.relative_to(root_path).parts)]
        self._watcher.addPaths(dirs[:256])

    def stop_watching(self) -> None:
        self._watch_timer.stop()
        for items in (self._watcher.directories(), self._watcher.files()):
            if items:
                self._watcher.removePaths(items)

    def set_checked_files(self, rel_paths: Sequence[str]) -> None:
        wanted = {p.strip().replace("\\", "/") for p in rel_paths}
        self.tree.blockSignals(True)
        for rel, item in self._file_items.items():
            item.setCheckState(0, Qt.CheckState.Checked if rel in wanted else Qt.CheckState.Unchecked)
        self._sync_all_folders(self.tree.invisibleRootItem())
        self.tree.blockSignals(False)
        self.selection_changed.emit(self.checked_files())

    def clear_selection(self) -> None:
        self.set_checked_files(())

    def checked_files(self) -> tuple[str, ...]:
        return tuple(sorted(rel for rel, item in self._file_items.items() if item.checkState(0) == Qt.CheckState.Checked))

    def apply_filter(self, query: str) -> None:
        needle, root = query.strip().lower(), self.tree.invisibleRootItem()
        for idx in range(root.childCount()):
            self._filter_branch(root.child(idx), needle)

    def _insert_path(self, rel_path: str, folders: dict[str, QTreeWidgetItem]) -> None:
        parts = [p for p in rel_path.split("/") if p]
        if not parts:
            return
        parent: QTreeWidgetItem | None = None
        acc: list[str] = []
        for folder in parts[:-1]:
            acc.append(folder)
            key = "/".join(acc)
            if (node := folders.get(key)) is None:
                node = QTreeWidgetItem([folder, "Priečinok", ""])
                node.setIcon(0, get_file_type_icon(key, is_dir=True))
                node.setFlags(node.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                node.setCheckState(0, Qt.CheckState.Unchecked)
                node.setData(0, Qt.ItemDataRole.UserRole, key)
                node.setData(0, Qt.ItemDataRole.UserRole + 1, True)
                self.tree.addTopLevelItem(node) if parent is None else parent.addChild(node)
                folders[key] = node
            parent = node
        tok = self._file_tokens.get(rel_path)
        tok_text = f"{tok}" if tok is not None else "—"
        leaf = QTreeWidgetItem([parts[-1], Path(rel_path).suffix.upper() or "Súbor", tok_text])
        leaf.setIcon(0, get_file_type_icon(rel_path, is_dir=False))
        leaf.setFlags(leaf.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        leaf.setCheckState(0, Qt.CheckState.Unchecked)
        leaf.setData(0, Qt.ItemDataRole.UserRole, rel_path)
        leaf.setData(0, Qt.ItemDataRole.UserRole + 1, False)
        leaf.setTextAlignment(2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.tree.addTopLevelItem(leaf) if parent is None else parent.addChild(leaf)
        self._file_items[rel_path] = leaf

    def _refresh_item_tooltips(self) -> None:
        for rel, item in self._file_items.items():
            tok = self._file_tokens.get(rel)
            item.setToolTip(0, (f"{rel} (~{tok} tokenov)" if tok is not None else rel) if self._tooltips_enabled else "")

    def _filter_branch(self, item: QTreeWidgetItem, needle: str) -> bool:
        if item.childCount() == 0:
            vis = not needle or needle in str(item.data(0, Qt.ItemDataRole.UserRole) or item.text(0)).lower()
            item.setHidden(not vis)
            return vis
        any_vis = any(self._filter_branch(item.child(i), needle) for i in range(item.childCount()))
        item.setHidden(not any_vis)
        if needle and any_vis:
            item.setExpanded(True)
        return any_vis

    def _set_subtree(self, item: QTreeWidgetItem, state: Qt.CheckState) -> None:
        for i in range(item.childCount()):
            child = item.child(i)
            child.setCheckState(0, state)
            if child.childCount() > 0:
                self._set_subtree(child, state)

    def _sync_parents(self, item: QTreeWidgetItem | None) -> None:
        while item is not None:
            states = {item.child(i).checkState(0) for i in range(item.childCount())}
            if states:
                item.setCheckState(0, next(iter(states)) if len(states) == 1 else Qt.CheckState.PartiallyChecked)
            item = item.parent()

    def _sync_all_folders(self, parent: QTreeWidgetItem) -> Qt.CheckState:
        if parent.childCount() == 0:
            return parent.checkState(0)
        states = {self._sync_all_folders(parent.child(i)) for i in range(parent.childCount())}
        state = next(iter(states)) if len(states) == 1 else Qt.CheckState.PartiallyChecked
        if parent is not self.tree.invisibleRootItem():
            parent.setCheckState(0, state)
        return state

    def _show_context_menu(self, pos: QPoint) -> None:
        item = self.tree.itemAt(pos)
        if item is None:
            return
        self.tree.setCurrentItem(item)
        rel_path = str(item.data(0, Qt.ItemDataRole.UserRole) or "").strip()
        is_dir = bool(item.data(0, Qt.ItemDataRole.UserRole + 1)) or item.childCount() > 0
        if not rel_path:
            return
        menu = QMenu(self.tree)
        if not is_dir:
            open_act = QAction(get_icon("folder_open"), "Otvoriť súbor", menu)
            open_act.triggered.connect(lambda: self.open_file_requested.emit(rel_path))
            menu.addAction(open_act)
            menu.addSeparator()
            self._add_file_blacklist_actions(menu, rel_path)
        else:
            folder_pat = f"{rel_path.strip('/').split('/')[-1]}/"
            bl_dir_act = QAction(get_icon("cancel"), f"Pridať priečinok '{folder_pat}' do blacklistu", menu)
            bl_dir_act.triggered.connect(lambda: self.blacklist_pattern_requested.emit(folder_pat))
            menu.addAction(bl_dir_act)
        menu.addSeparator()
        del_lbl = "Odstrániť priečinok" if is_dir else "Odstrániť súbor"
        del_act = QAction(get_icon("trash"), del_lbl, menu)
        del_act.triggered.connect(lambda: self.delete_path_requested.emit(rel_path, is_dir))
        menu.addAction(del_act)
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _add_file_blacklist_actions(self, menu: QMenu, rel_path: str) -> None:
        bl_file_act = QAction(get_icon("cancel"), "Pridať súbor do blacklistu", menu)
        bl_file_act.triggered.connect(lambda: self.blacklist_pattern_requested.emit(rel_path))
        menu.addAction(bl_file_act)
        parts = rel_path.strip("/").split("/")
        if len(parts) > 1:
            folder_pat = f"{parts[-2]}/"
            bl_dir_act = QAction(get_icon("cancel"), f"Pridať priečinok '{folder_pat}' do blacklistu", menu)
            bl_dir_act.triggered.connect(lambda: self.blacklist_pattern_requested.emit(folder_pat))
            menu.addAction(bl_dir_act)
        if ext := Path(rel_path).suffix.lower():
            ext_pat = f"*{ext}"
            bl_ext_act = QAction(get_icon("cancel"), f"Pridať príponu '{ext_pat}' do blacklistu", menu)
            bl_ext_act.triggered.connect(lambda: self.blacklist_pattern_requested.emit(ext_pat))
            menu.addAction(bl_ext_act)

    def _on_item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        if column != 0:
            return
        self.tree.blockSignals(True)
        if item.childCount() > 0 and item.checkState(0) != Qt.CheckState.PartiallyChecked:
            self._set_subtree(item, item.checkState(0))
        self._sync_parents(item.parent())
        self.tree.blockSignals(False)
        self.selection_changed.emit(self.checked_files())
