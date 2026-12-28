from __future__ import annotations
#FP: [V3|ui:C] | Náhľadové okno screenshotu pri prejdení myšou a samostatný dialóg so zoomom.
#FD: id=ui.screenshot_preview | triggers=show_for,exec,zoom_in,zoom_out,reset_zoom | inputs=Path,QPoint | outputs=QDialog,QFrame

from pathlib import Path
from typing import Final

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QGuiApplication, QPixmap, QWheelEvent
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from src.gui.theme.icons import make_icon_button
from src.gui.theme.stylesheet import apply_dark_title_bar, apply_tooltip

HOVER_MAX_WIDTH: Final[int] = 480
HOVER_MAX_HEIGHT: Final[int] = 320
MIN_ZOOM: Final[float] = 0.25
MAX_ZOOM: Final[float] = 4.0
ZOOM_STEP: Final[float] = 0.25


class ScreenshotHoverPreview(QFrame):
    """Stredne veľké plávajúce náhľadové okno pri prejdení myšou nad miniatúrou."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("screenshotThumbCard")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 6)
        layout.setSpacing(4)
        self._image_label = QLabel(self)
        self._image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._name_label = QLabel(self)
        self._name_label.setObjectName("mutedLabel")
        self._name_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._image_label)
        layout.addWidget(self._name_label)

    def show_for(self, shot_path: Path, anchor_global: QPoint) -> None:
        pix = QPixmap(str(shot_path))
        if pix.isNull():
            return
        scaled = pix.scaled(
            HOVER_MAX_WIDTH,
            HOVER_MAX_HEIGHT,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._image_label.setPixmap(scaled)
        self._name_label.setText(shot_path.name)
        self.adjustSize()
        pos = QPoint(anchor_global.x(), anchor_global.y() - self.height() - 10)
        screen = QGuiApplication.screenAt(anchor_global) or QGuiApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            pos.setX(max(geo.left() + 4, min(pos.x(), geo.right() - self.width() - 4)))
            if pos.y() < geo.top() + 4:
                pos.setY(min(anchor_global.y() + 28, geo.bottom() - self.height() - 4))
        self.move(pos)
        self.show()


class ScreenshotPreviewDialog(QDialog):
    """Samostatné dialógové okno s náhľadom screenshotu a podporou zoomu."""

    def __init__(self, shot_path: Path, show_tooltips: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._shot_path = shot_path
        self._pixmap = QPixmap(str(shot_path))
        self._zoom = 1.0
        self.setWindowTitle(f"Náhľad screenshotu — {shot_path.name}")
        self.resize(900, 620)
        apply_dark_title_bar(self)
        self._build_ui(show_tooltips)
        self._apply_zoom()

    def _build_ui(self, show_tooltips: bool) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        bar = QHBoxLayout()
        self.name_label = QLabel(self._shot_path.name, self)
        self.name_label.setObjectName("mutedLabel")
        self.zoom_out_btn = make_icon_button(self, "arrow_down")
        self.zoom_out_btn.clicked.connect(self.zoom_out)
        self.zoom_label = QLabel("100%", self)
        self.zoom_label.setObjectName("tokenBadge")
        self.zoom_in_btn = make_icon_button(self, "arrow_up")
        self.zoom_in_btn.clicked.connect(self.zoom_in)
        self.reset_zoom_btn = make_icon_button(self, "refresh")
        self.reset_zoom_btn.clicked.connect(self.reset_zoom)
        self.close_btn = make_icon_button(self, "close")
        self.close_btn.clicked.connect(self.accept)

        apply_tooltip(self.zoom_out_btn, "Zmenšiť (Ctrl + koliesko).", show_tooltips)
        apply_tooltip(self.zoom_in_btn, "Zväčšiť (Ctrl + koliesko).", show_tooltips)
        apply_tooltip(self.reset_zoom_btn, "Obnoviť zoom na 100%.", show_tooltips)
        apply_tooltip(self.close_btn, "Zavrieť náhľad.", show_tooltips)

        bar.addWidget(self.name_label, 1)
        for w in (self.zoom_out_btn, self.zoom_label, self.zoom_in_btn, self.reset_zoom_btn, self.close_btn):
            bar.addWidget(w)
        root.addLayout(bar)

        self.scroll_area = QScrollArea(self)
        self.scroll_area.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll_area.setWidgetResizable(False)
        self.image_label = QLabel(self.scroll_area)
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll_area.setWidget(self.image_label)
        root.addWidget(self.scroll_area, 1)

    def zoom_factor(self) -> float:
        return self._zoom

    def zoom_in(self) -> None:
        self._zoom = min(MAX_ZOOM, round(self._zoom + ZOOM_STEP, 2))
        self._apply_zoom()

    def zoom_out(self) -> None:
        self._zoom = max(MIN_ZOOM, round(self._zoom - ZOOM_STEP, 2))
        self._apply_zoom()

    def reset_zoom(self) -> None:
        self._zoom = 1.0
        self._apply_zoom()

    def _apply_zoom(self) -> None:
        self.zoom_label.setText(f"{int(round(self._zoom * 100))}%")
        if self._pixmap.isNull():
            self.image_label.setText("Obrázok sa nepodarilo načítať.")
            self.image_label.adjustSize()
            return
        target_w = max(1, int(self._pixmap.width() * self._zoom))
        target_h = max(1, int(self._pixmap.height() * self._zoom))
        scaled = self._pixmap.scaled(
            target_w,
            target_h,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.image_label.setPixmap(scaled)
        self.image_label.resize(scaled.size())

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta > 0:
            self.zoom_in()
            event.accept()
            return
        if delta < 0:
            self.zoom_out()
            event.accept()
            return
        super().wheelEvent(event)
