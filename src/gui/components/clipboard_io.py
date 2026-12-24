from __future__ import annotations
#FP: [V3|ui:C] | Natívne kopírovanie súborov aj čistého textu promptu do schránky a bezpečné čítanie AI odpovede.
#FD: id=ui.clipboard | triggers=copy_prompt_files_to_clipboard,copy_prompt_text_to_clipboard,read_ai_response_from_clipboard | inputs=paths,text,QClipboard | outputs=Result[int],Result[str]

import logging
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QMimeData, QUrl
from PySide6.QtGui import QClipboard
from PySide6.QtWidgets import QApplication

from src.domain.result import Result

_LOG = logging.getLogger(__name__)


def _resolve_clipboard(clipboard: QClipboard | None) -> QClipboard | None:
    if clipboard is not None:
        return clipboard
    return QApplication.clipboard()


def copy_prompt_files_to_clipboard(
    paths: Sequence[Path],
    clipboard: QClipboard | None = None,
    extra_files: Sequence[Path] = (),
) -> Result[int]:
    """Vloží zoznam prompt súborov a priložených screenshotov do schránky ako URL odkazy."""
    if not paths:
        return Result.fail("Nie sú k dispozícii žiadne súbory promptu na skopírovanie.", "NO_FILES")
    urls: list[QUrl] = []
    for path in (*paths, *extra_files):
        resolved = Path(path).resolve()
        if not resolved.is_file():
            return Result.fail(f"Súbor na skopírovanie neexistuje: {resolved}", "FILE_NOT_FOUND")
        urls.append(QUrl.fromLocalFile(str(resolved)))
    target_clipboard = _resolve_clipboard(clipboard)
    if target_clipboard is None:
        return Result.fail("Systémová schránka nie je dostupná.", "CLIPBOARD_UNAVAILABLE")
    mime = QMimeData()
    mime.setUrls(urls)
    target_clipboard.setMimeData(mime)
    _LOG.info("Skopírovaných %d súborov promptu do schránky.", len(urls))
    return Result.ok(len(urls))


def copy_prompt_text_to_clipboard(
    text: str,
    clipboard: QClipboard | None = None,
) -> Result[int]:
    """Vloží čistý text promptu do systémovej schránky ako fallback pre webové chaty."""
    if not text.strip():
        return Result.fail("Text promptu je prázdny.", "EMPTY_PROMPT")
    target_clipboard = _resolve_clipboard(clipboard)
    if target_clipboard is None:
        return Result.fail("Systémová schránka nie je dostupná.", "CLIPBOARD_UNAVAILABLE")
    target_clipboard.setText(text)
    _LOG.info("Skopírovaný text promptu do schránky (%d znakov).", len(text))
    return Result.ok(len(text))


def read_ai_response_from_clipboard(clipboard: QClipboard | None = None) -> Result[str]:
    """Bezpečne načíta text AI odpovede zo systémovej schránky."""
    target_clipboard = _resolve_clipboard(clipboard)
    if target_clipboard is None:
        return Result.fail("Systémová schránka nie je dostupná.", "CLIPBOARD_UNAVAILABLE")
    raw_text = target_clipboard.text() or ""
    if not raw_text.strip():
        return Result.fail("Schránka neobsahuje žiadny text AI odpovede.", "EMPTY_CLIPBOARD")
    return Result.ok(raw_text)
