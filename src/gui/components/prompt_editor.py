from __future__ import annotations
#FP: [V3|ui:C] | Editor zadania s podporou Ctrl+V pre screenshoty zo schránky, lištou miniatúr a počítadlom tokenov.
#FD: id=ui.prompt_editor | triggers=insertFromMimeData,set_screenshots,remove_screenshot | inputs=QMimeData,Path | outputs=screenshot_pasted,screenshot_removed,textChanged

from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMimeData, Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.domain.constants import ALLOWED_SCREENSHOT_EXTS
from src.gui.theme.icons import get_icon
from src.gui.theme.stylesheet import apply_tooltip
from src.utils.token_utils import estimate_tokens


class _PasteAwareTextEdit(QPlainTextEdit):
    """Vnútorný editor zachytávajúci vloženie obrázkov a obrázkových URL cez Ctrl+V."""

    image_pasted = Signal(bytes, str)

    def canInsertFromMimeData(self, source: QMimeData) -> bool:
        if source.hasImage() or self._extract_image_urls(source):
            return True
        return super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source: QMimeData) -> None:
        if source.hasImage():
            img = source.imageData()
            if isinstance(img, QImage) and not img.isNull():
                data = self._encode_png(img)
                if data:
                    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                    self.image_pasted.emit(data, f"screenshot_{stamp}_{uuid4().hex[:4]}.png")
                    return
        img_urls = self._extract_image_urls(source)
        if img_urls:
            for path in img_urls:
                self.image_pasted.emit(path.read_bytes(), path.name)
            return
        super().insertFromMimeData(source)

    @staticmethod
    def _encode_png(image: QImage) -> bytes:
        arr = QByteArray()
        buf = QBuffer(arr)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buf, "PNG")
        buf.close()
        return bytes(arr)

    @staticmethod
    def _extract_image_urls(source: QMimeData) -> list[Path]:
        if not source.hasUrls():
            return []
        result: list[Path] = []
        for url in source.urls():
            if not url.isLocalFile():
                continue
            path = Path(url.toLocalFile())
            if path.is_file() and path.suffix.lower() in ALLOWED_SCREENSHOT_EXTS:
                result.append(path)
        return result


class PromptEditor(QWidget):
    """Editor zadania s náhľadovou lištou screenshotov a živým počítadlom znakov/tokenov."""

    textChanged = Signal()
    screenshot_pasted = Signal(bytes, str)
    screenshot_removed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tooltips_enabled = True
        self._screenshots: list[Path] = []
        self._remove_buttons: list[QToolButton] = []
        self._build_ui()
        self.set_tooltips_enabled(True)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.text_edit = _PasteAwareTextEdit(self)
        self.text_edit.setPlaceholderText("Popíšte úlohu alebo vložte screenshot cez Ctrl+V...")
        self.text_edit.textChanged.connect(self._on_text_changed)
        self.text_edit.image_pasted.connect(self.screenshot_pasted.emit)
        layout.addWidget(self.text_edit, 1)

        self.screenshot_strip = QFrame(self)
        self.screenshot_strip.setObjectName("screenshotStrip")
        self._strip_layout = QHBoxLayout(self.screenshot_strip)
        self._strip_layout.setContentsMargins(6, 4, 6, 4)
        self._strip_layout.setSpacing(6)
        self._strip_layout.addStretch(1)
        self.screenshot_strip.setVisible(False)
        layout.addWidget(self.screenshot_strip)

        self.stats_label = QLabel("0 znakov | ~0 tokenov", self)
        self.stats_label.setObjectName("mutedLabel")
        layout.addWidget(self.stats_label)

    def toPlainText(self) -> str:
        """Vráti aktuálny text zadania."""
        return self.text_edit.toPlainText()

    def setPlainText(self, text: str) -> None:
        """Nastaví text zadania."""
        self.text_edit.setPlainText(text)

    def clear(self) -> None:
        """Vymaže text zadania."""
        self.text_edit.clear()

    def handle_mime_data(self, source: QMimeData) -> None:
        """Spracuje vložené MIME dáta (text, obrázok alebo URL obrázka)."""
        self.text_edit.insertFromMimeData(source)

    def screenshots(self) -> tuple[Path, ...]:
        """Vráti zoznam aktuálne priložených screenshotov."""
        return tuple(self._screenshots)

    def set_screenshots(self, paths: Sequence[Path]) -> None:
        """Aktualizuje kompaktnú lištu miniatúr priložených screenshotov."""
        self._screenshots = [Path(p) for p in paths if Path(p).is_file()]
        self._rebuild_thumbnails()

    def add_screenshot_preview(self, path: Path) -> None:
        """Pridá nový screenshot do náhľadovej lišty bez duplicít."""
        resolved = Path(path)
        if resolved.is_file() and resolved not in self._screenshots:
            self._screenshots.append(resolved)
            self._rebuild_thumbnails()

    def _rebuild_thumbnails(self) -> None:
        self._remove_buttons.clear()
        while self._strip_layout.count():
            item = self._strip_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        for shot_path in self._screenshots:
            self._strip_layout.addWidget(self._make_thumb_card(shot_path))
        self._strip_layout.addStretch(1)
        self.screenshot_strip.setVisible(bool(self._screenshots))

    def _make_thumb_card(self, shot_path: Path) -> QFrame:
        card = QFrame(self.screenshot_strip)
        card.setObjectName("screenshotThumbCard")
        row = QHBoxLayout(card)
        row.setContentsMargins(4, 3, 4, 3)
        row.setSpacing(4)

        thumb = QLabel(card)
        pix = QPixmap(str(shot_path))
        if not pix.isNull():
            thumb.setPixmap(pix.scaled(42, 28, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        else:
            thumb.setText("[IMG]")
        name_lbl = QLabel(shot_path.name, card)
        name_lbl.setObjectName("mutedLabel")
        rm_btn = QToolButton(card)
        rm_btn.setObjectName("thumbRemoveBtn")
        rm_btn.setIcon(get_icon("close", size=14))
        rm_btn.setAutoRaise(True)
        rm_btn.setFixedSize(20, 20)
        rm_btn.clicked.connect(lambda _=False, name=shot_path.name: self.screenshot_removed.emit(name))
        apply_tooltip(rm_btn, f"Odstrániť priložený screenshot {shot_path.name}.", self._tooltips_enabled)
        self._remove_buttons.append(rm_btn)

        row.addWidget(thumb)
        row.addWidget(name_lbl)
        row.addWidget(rm_btn)
        return card

    def _on_text_changed(self) -> None:
        text = self.text_edit.toPlainText()
        self.stats_label.setText(f"{len(text)} znakov | ~{estimate_tokens(text)} tokenov")
        self.textChanged.emit()

    def set_tooltips_enabled(self, enabled: bool) -> None:
        """Aktualizuje slovenské tooltipy editora a tlačidiel miniatúr."""
        self._tooltips_enabled = enabled
        apply_tooltip(self.text_edit, "Textové zadanie pre AI. Obrázky zo schránky vložíte cez Ctrl+V.", enabled)
        apply_tooltip(self.stats_label, "Aktuálny počet znakov a odhadovaných tokenov zadania.", enabled)
        for btn in self._remove_buttons:
            apply_tooltip(btn, "Odstrániť priložený screenshot.", enabled)
