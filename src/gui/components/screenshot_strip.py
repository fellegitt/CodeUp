from __future__ import annotations
#FP: [V3|ui:C] | Náhľadová lišta screenshotov s konverziou na WebP (kvalita 80, max. 1920 px) a miniatúrami s krížikom.
#FD: id=ui.screenshot_strip | triggers=set_screenshots,add_screenshot_preview,remove_screenshot | inputs=bytes,Path | outputs=screenshot_removed,screenshot_error

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
import re
from typing import Final

from PySide6.QtCore import QPoint, QTimer, Qt, Signal
from PySide6.QtGui import QEnterEvent, QImage, QMouseEvent, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QToolButton,
    QWidget,
)

from src.gui.components.screenshot_preview import ScreenshotHoverPreview, ScreenshotPreviewDialog
from src.gui.theme.icons import get_icon
from src.gui.theme.stylesheet import apply_tooltip

SCREENSHOT_DIR_REL: Final[str] = ".codeup/screenshots"
WEBP_QUALITY: Final[int] = 80
MAX_SCREENSHOT_WIDTH: Final[int] = 1920
_SAFE_NAME_RE: Final[re.Pattern[str]] = re.compile(r"[^A-Za-z0-9._-]+")


@dataclass(frozen=True, slots=True)
class ScreenshotSaveResult:
    """Výsledok uloženia screenshotu s konverziou do WebP alebo zachovaním originálu."""

    saved_path: Path
    converted_to_webp: bool
    error_message: str = ""


def _sanitize_filename(name: str) -> str:
    base = Path(name).name.strip() or "screenshot.png"
    cleaned = _SAFE_NAME_RE.sub("_", base).strip("._")
    return cleaned or "screenshot.png"


def _unique_target(target_dir: Path, filename: str) -> Path:
    candidate = target_dir / filename
    if not candidate.exists():
        return candidate
    stem = candidate.stem
    suffix = candidate.suffix
    idx = 1
    while (target_dir / f"{stem}_{idx}{suffix}").exists():
        idx += 1
    return target_dir / f"{stem}_{idx}{suffix}"


def _preserve_original(data: bytes, source_name: str, target_dir: Path) -> Path:
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_name = _sanitize_filename(source_name)
    out_path = _unique_target(target_dir, safe_name)
    out_path.write_bytes(data)
    return out_path


def save_screenshot_webp(
    data: bytes,
    source_name: str,
    target_dir: Path,
    max_width: int = MAX_SCREENSHOT_WIDTH,
    quality: int = WEBP_QUALITY,
) -> ScreenshotSaveResult:
    """Skonvertuje obrázok cez Qt na WebP (max. šírka 1920 px, kvalita 80); pri chybe zachová originál."""
    target_dir.mkdir(parents=True, exist_ok=True)
    image = QImage.fromData(data)
    if image.isNull():
        preserved = _preserve_original(data, source_name, target_dir)
        return ScreenshotSaveResult(
            saved_path=preserved,
            converted_to_webp=False,
            error_message=(
                f"Nepodporovaný formát obrázka '{preserved.name}'. "
                "Pôvodný súbor bol zachovaný bez konverzie."
            ),
        )
    if image.width() > max_width:
        image = image.scaledToWidth(max_width, Qt.TransformationMode.SmoothTransformation)
    stem = Path(_sanitize_filename(source_name)).stem or "screenshot"
    webp_path = _unique_target(target_dir, f"{stem}.webp")
    if image.save(str(webp_path), "WEBP", quality):
        return ScreenshotSaveResult(saved_path=webp_path, converted_to_webp=True)
    if webp_path.exists():
        webp_path.unlink(missing_ok=True)
    preserved = _preserve_original(data, source_name, target_dir)
    return ScreenshotSaveResult(
        saved_path=preserved,
        converted_to_webp=False,
        error_message=(
            f"Konverzia '{preserved.name}' do formátu WebP zlyhala. "
            "Pôvodný obrázok bol zachovaný."
        ),
    )


class _ScreenshotThumbLabel(QLabel):
    """Miniatúra s hover náhľadom, single-click vložením do promptu a double-click zoom dialógom."""

    clicked = Signal(str)
    double_clicked = Signal(Path)
    hovered = Signal(Path, QPoint)
    hover_left = Signal()

    def __init__(self, shot_path: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._shot_path = shot_path
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.timeout.connect(lambda: self.clicked.emit(self._shot_path.name))

    def enterEvent(self, event: QEnterEvent) -> None:
        self.hovered.emit(self._shot_path, self.mapToGlobal(QPoint(0, 0)))
        super().enterEvent(event)

    def leaveEvent(self, event: object) -> None:
        self.hover_left.emit()
        super().leaveEvent(event)  # type: ignore[arg-type]

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            interval = QApplication.doubleClickInterval() if QApplication.instance() is not None else 250
            self._click_timer.start(interval)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._click_timer.stop()
            self.hover_left.emit()
            self.double_clicked.emit(self._shot_path)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class ScreenshotStrip(QFrame):
    """Kompaktná lišta miniatúr screenshotov s krížikom na odstránenie."""

    screenshot_removed = Signal(str)
    screenshot_clicked = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("screenshotStrip")
        self._tooltips_enabled = True
        self._screenshots: list[Path] = []
        self._remove_buttons: list[QToolButton] = []
        self._thumb_widgets: list[tuple[QWidget, str]] = []
        self._hover_preview = ScreenshotHoverPreview(self)
        self._strip_layout = QHBoxLayout(self)
        self._strip_layout.setContentsMargins(6, 4, 6, 4)
        self._strip_layout.setSpacing(6)
        self._strip_layout.addStretch(1)
        self.setVisible(False)

    def screenshots(self) -> tuple[Path, ...]:
        """Vráti aktuálny zoznam priložených screenshotov."""
        return tuple(self._screenshots)

    def set_screenshots(self, paths: Sequence[Path]) -> None:
        """Aktualizuje zoznam zobrazených miniatúr screenshotov."""
        self._screenshots = [Path(p) for p in paths if Path(p).is_file()]
        self._rebuild_thumbnails()

    def add_screenshot_preview(self, path: Path) -> None:
        """Pridá novú miniatúru bez duplicít."""
        resolved = Path(path)
        if resolved.is_file() and resolved not in self._screenshots:
            self._screenshots.append(resolved)
            self._rebuild_thumbnails()

    def clear_screenshots(self) -> None:
        """Vyčistí všetky zobrazené miniatúry."""
        self._screenshots.clear()
        self._rebuild_thumbnails()

    def set_tooltips_enabled(self, enabled: bool) -> None:
        """Zapne alebo skryje slovenské tooltipy náhľadov a tlačidiel odstránenia."""
        self._tooltips_enabled = enabled
        for widget, shot_name in self._thumb_widgets:
            apply_tooltip(widget, shot_name, enabled)
        for btn in self._remove_buttons:
            shot_name = str(btn.property("shot_name") or "")
            tip = f"Odstrániť priložený screenshot {shot_name}." if shot_name else "Odstrániť screenshot."
            apply_tooltip(btn, tip, enabled)

    def _rebuild_thumbnails(self) -> None:
        self._hover_preview.hide()
        self._remove_buttons.clear()
        self._thumb_widgets.clear()
        while self._strip_layout.count():
            item = self._strip_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        for shot_path in self._screenshots:
            self._strip_layout.addWidget(self._make_thumb_card(shot_path))
        self._strip_layout.addStretch(1)
        self.setVisible(bool(self._screenshots))

    def _make_thumb_card(self, shot_path: Path) -> QFrame:
        card = QFrame(self)
        card.setObjectName("screenshotThumbCard")
        row = QHBoxLayout(card)
        row.setContentsMargins(4, 3, 4, 3)
        row.setSpacing(4)

        thumb = _ScreenshotThumbLabel(shot_path, card)
        pix = QPixmap(str(shot_path))
        if not pix.isNull():
            scaled = pix.scaled(
                120,
                80,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            thumb.setPixmap(scaled)
        else:
            thumb.setText("[IMG]")
        thumb.hovered.connect(self._hover_preview.show_for)
        thumb.hover_left.connect(self._hover_preview.hide)
        thumb.clicked.connect(self.screenshot_clicked.emit)
        thumb.double_clicked.connect(self._open_preview_dialog)
        apply_tooltip(card, shot_path.name, self._tooltips_enabled)
        apply_tooltip(thumb, shot_path.name, self._tooltips_enabled)
        self._thumb_widgets.append((card, shot_path.name))
        self._thumb_widgets.append((thumb, shot_path.name))

        rm_btn = QToolButton(card)
        rm_btn.setObjectName("thumbRemoveBtn")
        rm_btn.setIcon(get_icon("close", size=14))
        rm_btn.setAutoRaise(True)
        rm_btn.setFixedSize(20, 20)
        rm_btn.setProperty("shot_name", shot_path.name)
        rm_btn.clicked.connect(lambda _=False, name=shot_path.name: self.screenshot_removed.emit(name))
        apply_tooltip(rm_btn, f"Odstrániť priložený screenshot {shot_path.name}.", self._tooltips_enabled)
        self._remove_buttons.append(rm_btn)

        row.addWidget(thumb)
        row.addWidget(rm_btn, 0, Qt.AlignmentFlag.AlignTop)
        return card

    def _open_preview_dialog(self, shot_path: Path) -> None:
        self._hover_preview.hide()
        ScreenshotPreviewDialog(shot_path, show_tooltips=self._tooltips_enabled, parent=self).exec()
