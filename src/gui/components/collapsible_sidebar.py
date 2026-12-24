from __future__ import annotations
#FP: [V3|ui:C] | Zbaliteľný pravý sidebar s prepnutím v hlavičke, úzkym zvislým pruhom a zachovaním šírky v splitteri.
#FD: id=ui.collapsible_sidebar | triggers=toggle,set_expanded | inputs=content_widget,expanded | outputs=toggled

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSplitter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.gui.theme.icons import get_icon
from src.gui.theme.stylesheet import apply_tooltip


class CollapsibleSidebar(QWidget):
    """Zbaliteľný bočný panel so zachovaním šírky v QSplitter a slovenskými tooltipmi."""

    toggled = Signal(bool)

    def __init__(
        self,
        title: str,
        content_widget: QWidget,
        expanded_width: int = 360,
        collapsed_width: int = 34,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._expanded = True
        self._expanded_width = max(220, expanded_width)
        self._collapsed_width = max(28, collapsed_width)
        self._tooltips_enabled = True
        self._content_widget = content_widget
        self._build_ui(title)
        self.set_tooltips_enabled(True)

    def _build_ui(self, title: str) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._expanded_frame = QFrame(self)
        self._expanded_frame.setObjectName("collapsibleSidebar")
        exp_layout = QVBoxLayout(self._expanded_frame)
        exp_layout.setContentsMargins(8, 8, 8, 8)
        exp_layout.setSpacing(6)

        header = QHBoxLayout()
        header.setSpacing(6)
        self.title_label = QLabel(title, self._expanded_frame)
        self.collapse_btn = QToolButton(self._expanded_frame)
        self.collapse_btn.setObjectName("sidebarToggleBtn")
        self.collapse_btn.setIcon(get_icon("chevron_right"))
        self.collapse_btn.setAutoRaise(True)
        self.collapse_btn.setFixedSize(26, 26)
        self.collapse_btn.clicked.connect(lambda: self.set_expanded(False))
        header.addWidget(self.title_label, 1)
        header.addWidget(self.collapse_btn)
        exp_layout.addLayout(header)
        exp_layout.addWidget(self._content_widget, 1)

        self._collapsed_frame = QFrame(self)
        self._collapsed_frame.setObjectName("collapsedStrip")
        self._collapsed_frame.setFixedWidth(self._collapsed_width)
        col_layout = QVBoxLayout(self._collapsed_frame)
        col_layout.setContentsMargins(3, 8, 3, 8)
        col_layout.setSpacing(8)
        self.expand_btn = QToolButton(self._collapsed_frame)
        self.expand_btn.setObjectName("sidebarToggleBtn")
        self.expand_btn.setIcon(get_icon("chevron_left"))
        self.expand_btn.setAutoRaise(True)
        self.expand_btn.setFixedSize(26, 26)
        self.expand_btn.clicked.connect(lambda: self.set_expanded(True))
        col_layout.addWidget(self.expand_btn, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        col_layout.addStretch(1)
        self._collapsed_frame.setVisible(False)

        root.addWidget(self._expanded_frame, 1)
        root.addWidget(self._collapsed_frame)

    def is_expanded(self) -> bool:
        """Vráti aktuálny stav rozbalenia panela."""
        return self._expanded

    def toggle(self) -> None:
        """Prepne stav zbalenia alebo rozbalenia panela."""
        self.set_expanded(not self._expanded)

    def set_expanded(self, expanded: bool) -> None:
        """Rozbalí alebo zbalí bočný panel a prispôsobí šírku v rodičovskom splitteri."""
        if self._expanded == expanded:
            return
        splitter = self.parent() if isinstance(self.parent(), QSplitter) else None
        if not expanded and splitter is not None:
            idx = splitter.indexOf(self)
            sizes = splitter.sizes()
            if 0 <= idx < len(sizes) and sizes[idx] > self._collapsed_width + 40:
                self._expanded_width = sizes[idx]
        self._expanded = expanded
        self._expanded_frame.setVisible(expanded)
        self._collapsed_frame.setVisible(not expanded)
        self.setMinimumWidth(0 if expanded else self._collapsed_width)
        self.setMaximumWidth(16777215 if expanded else self._collapsed_width)
        if splitter is not None:
            self._sync_splitter_sizes(splitter, expanded)
        self.toggled.emit(expanded)

    def _sync_splitter_sizes(self, splitter: QSplitter, expanded: bool) -> None:
        idx = splitter.indexOf(self)
        sizes = splitter.sizes()
        if idx < 0 or idx >= len(sizes):
            return
        total = sum(sizes)
        if total <= 0:
            return
        target_w = min(self._expanded_width, max(220, total // 2)) if expanded else self._collapsed_width
        delta = sizes[idx] - target_w
        neighbor = idx - 1 if idx > 0 else idx + 1
        if 0 <= neighbor < len(sizes):
            sizes[idx] = target_w
            sizes[neighbor] = max(120, sizes[neighbor] + delta)
            splitter.setSizes(sizes)

    def set_tooltips_enabled(self, enabled: bool) -> None:
        """Nastaví alebo skryje slovenské tooltipy ovládacích prvkov sidebaru."""
        self._tooltips_enabled = enabled
        apply_tooltip(self.collapse_btn, "Zbaliť bočný panel so stromom súborov.", enabled)
        apply_tooltip(self.expand_btn, "Rozbaliť bočný panel so stromom súborov.", enabled)
