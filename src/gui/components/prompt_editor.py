from __future__ import annotations
#FP: [V3|ui:C] | Editor zadania s predpísaným placeholderom, podporou Ctrl+V pre screenshoty a počítadlom tokenov.
#FD: id=ui.prompt_editor | triggers=insertFromMimeData,set_screenshots,remove_screenshot | inputs=QMimeData,Path | outputs=screenshot_pasted,screenshot_removed,textChanged

from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMimeData, Signal
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QLabel, QPlainTextEdit, QVBoxLayout, QWidget

from src.domain.constants import ALLOWED_SCREENSHOT_EXTS
from src.gui.components.screenshot_strip import ScreenshotStrip
from src.gui.theme.stylesheet import apply_tooltip
from src.utils.token_utils import estimate_tokens

DEFAULT_PROMPT_PLACEHOLDER = "Voliteľný prompt – prázdne pole automaticky spustí prioritnú úlohu z WIP..."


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
    """Editor zadania pre minimalistické hlavné okno s napojením na ScreenshotStrip."""

    textChanged = Signal()
    screenshot_pasted = Signal(bytes, str)
    screenshot_removed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tooltips_enabled = True
        self._build_ui()
        self.set_tooltips_enabled(True)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.text_edit = _PasteAwareTextEdit(self)
        self.text_edit.setObjectName("promptTextEdit")
        self.text_edit.setPlaceholderText(DEFAULT_PROMPT_PLACEHOLDER)
        self.text_edit.textChanged.connect(self._on_text_changed)
        self.text_edit.image_pasted.connect(self.screenshot_pasted.emit)
        layout.addWidget(self.text_edit, 1)

        self.screenshot_strip = ScreenshotStrip(self)
        self.screenshot_strip.screenshot_removed.connect(self.screenshot_removed.emit)
        self.screenshot_strip.screenshot_clicked.connect(self.insert_screenshot_reference)
        layout.addWidget(self.screenshot_strip)

        self.stats_label = QLabel("0 znakov | ~0 tokenov", self)
        self.stats_label.setObjectName("mutedLabel")
        self.stats_label.setContentsMargins(14, 3, 14, 4)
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
        return self.screenshot_strip.screenshots()

    def set_screenshots(self, paths: Sequence[Path]) -> None:
        """Aktualizuje lištu miniatúr priložených screenshotov."""
        self.screenshot_strip.set_screenshots(paths)

    def add_screenshot_preview(self, path: Path) -> None:
        """Pridá nový screenshot do náhľadovej lišty."""
        self.screenshot_strip.add_screenshot_preview(path)

    def insert_screenshot_reference(self, filename: str) -> None:
        """Vloží názov screenshotu do promptu v hranatých zátvorkách."""
        clean = filename.strip()
        if not clean:
            return
        cursor = self.text_edit.textCursor()
        pos = cursor.position()
        doc_text = self.text_edit.toPlainText()
        prefix = " " if pos > 0 and not doc_text[pos - 1].isspace() else ""
        cursor.insertText(f"{prefix}[{clean}]")
        self.text_edit.setTextCursor(cursor)
        self.text_edit.setFocus()

    def _on_text_changed(self) -> None:
        text = self.text_edit.toPlainText()
        self.stats_label.setText(f"{len(text)} znakov | ~{estimate_tokens(text)} tokenov")
        self.textChanged.emit()

    def set_tooltips_enabled(self, enabled: bool) -> None:
        """Aktualizuje slovenské tooltipy editora a tlačidiel miniatúr."""
        self._tooltips_enabled = enabled
        apply_tooltip(self.text_edit, "Textové zadanie pre AI. Screenshoty vložíte cez Ctrl+V.", enabled)
        apply_tooltip(self.stats_label, "Aktuálny počet znakov a odhadovaných tokenov zadania.", enabled)
        self.screenshot_strip.set_tooltips_enabled(enabled)
