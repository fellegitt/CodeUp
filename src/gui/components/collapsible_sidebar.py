from __future__ import annotations
#FP: [V3|ui:C] | Zbaliteľný pravý sidebar s icon-only prepínaním a zachovaním šírky v splitteri.
#FD: id=ui.collapsible_sidebar | triggers=toggle,set_expanded | inputs=content_widget,expanded | outputs=toggled

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSplitter, QVBoxLayout, QWidget

from src.gui.theme.icons import get_icon, make_icon_button
from src.gui.theme.stylesheet import apply_tooltip


class CollapsibleSidebar(QWidget):
    """Zbaliteľný bočný panel so zachovaním šírky v QSplitter."""

    toggled = Signal(bool)

    def __init__(
        self, title: str, content_widget: QWidget,
        expanded_width: int = 340, collapsed_width: int = 34, parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._expanded = True
        self._expanded_width, self._collapsed_width = max(220, expanded_width), max(28, collapsed_width)
        self._tooltips_enabled, self._content_widget = True, content_widget
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._expanded_frame = QFrame(self)
        self._expanded_frame.setObjectName("collapsibleSidebar")
        exp = QVBoxLayout(self._expanded_frame)
        exp.setContentsMargins(8, 8, 8, 8)
        exp.setSpacing(6)
        hdr = QHBoxLayout()
        self.title_label = QLabel(title.upper(), self._expanded_frame)
        self.title_label.setObjectName("sidebarTitleLabel")
        self.collapse_btn = make_icon_button(self._expanded_frame, "sidebar_right", obj_name="sidebarToggleBtn", icon_size=15)
        self.collapse_btn.setFixedSize(24, 24)
        self.collapse_btn.clicked.connect(lambda: self.set_expanded(False))
        hdr.addWidget(self.title_label, 1)
        hdr.addWidget(self.collapse_btn)
        exp.addLayout(hdr)
        exp.addWidget(self._content_widget, 1)

        self._collapsed_frame = QFrame(self)
        self._collapsed_frame.setObjectName("collapsedStrip")
        self._collapsed_frame.setFixedWidth(self._collapsed_width)
        col = QVBoxLayout(self._collapsed_frame)
        col.setContentsMargins(3, 8, 3, 8)
        self.expand_btn = make_icon_button(self._collapsed_frame, "sidebar_right", obj_name="sidebarToggleBtn", icon_size=15)
        self.expand_btn.setFixedSize(24, 24)
        self.expand_btn.clicked.connect(lambda: self.set_expanded(True))
        col.addWidget(self.expand_btn, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        col.addStretch(1)
        self._collapsed_frame.setVisible(False)
        root.addWidget(self._expanded_frame, 1)
        root.addWidget(self._collapsed_frame)
        self.set_tooltips_enabled(True)

    def is_expanded(self) -> bool:
        return self._expanded

    def toggle(self) -> None:
        self.set_expanded(not self._expanded)

    def set_expanded(self, expanded: bool) -> None:
        if self._expanded == expanded:
            return
        splitter = self.parent() if isinstance(self.parent(), QSplitter) else None
        if not expanded and splitter is not None:
            idx, sizes = splitter.indexOf(self), splitter.sizes()
            if 0 <= idx < len(sizes) and sizes[idx] > self._collapsed_width + 40:
                self._expanded_width = sizes[idx]
        self._expanded = expanded
        self._expanded_frame.setVisible(expanded)
        self._collapsed_frame.setVisible(not expanded)
        self.setMinimumWidth(0 if expanded else self._collapsed_width)
        self.setMaximumWidth(16777215 if expanded else self._collapsed_width)
        if splitter is not None:
            idx, sizes = splitter.indexOf(self), splitter.sizes()
            total = sum(sizes)
            if 0 <= idx < len(sizes) and total > 0:
                target_w = min(self._expanded_width, max(220, total // 2)) if expanded else self._collapsed_width
                neighbor = idx - 1 if idx > 0 else idx + 1
                if 0 <= neighbor < len(sizes):
                    delta = sizes[idx] - target_w
                    sizes[idx], sizes[neighbor] = target_w, max(120, sizes[neighbor] + delta)
                    splitter.setSizes(sizes)
        self.toggled.emit(expanded)

    def set_accent_color(self, accent_color: str) -> None:
        icon = get_icon("sidebar_right", accent_color=accent_color, size=15)
        self.collapse_btn.setIcon(icon)
        self.expand_btn.setIcon(icon)

    def set_tooltips_enabled(self, enabled: bool) -> None:
        self._tooltips_enabled = enabled
        apply_tooltip(self.collapse_btn, "Zbaliť bočný panel so stromom súborov.", enabled)
        apply_tooltip(self.expand_btn, "Rozbaliť bočný panel so stromom súborov.", enabled)
