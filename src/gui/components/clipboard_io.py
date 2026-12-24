from __future__ import annotations
#FP: [V3|ui:C] | Natívne kopírovanie súborov aj čistého textu promptu do schránky a bezpečné čítanie AI odpovede.
#FD: id=ui.clipboard | triggers=copy_prompt_files_to_clipboard,copy_prompt_text_to_clipboard,read_ai_response_from_clipboard | inputs=paths,text,QClipboard | outputs=Result[int],Result[str]

import json
import logging
import re
import webbrowser
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QMimeData, QObject, QTimer, QUrl, Signal
from PySide6.QtGui import QClipboard
from PySide6.QtWidgets import QApplication

from src.domain.result import Result

_LOG = logging.getLogger(__name__)
SCAN_INTERVAL_MS = 1000
_CONTRACT_KEYS = ("codev_task_status", "edits", "wip_updates", "response_type")
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)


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


def _extract_json_dict(raw_text: str) -> dict[str, object] | None:
    text = raw_text.strip()
    if "#!!#" in text:
        tail = text.split("#!!#")[-1].strip()
        tail = re.sub(r"```\s*(?:</details>)?.*$", "", tail, flags=re.DOTALL).strip()
        try:
            parsed = json.loads(tail)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    for match in _JSON_FENCE_RE.finditer(text):
        try:
            parsed = json.loads(match.group(1))
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            continue
    return None


def is_contract_payload(raw_text: str) -> bool:
    """Overí, či text v schránke obsahuje JSON alebo patch kód podľa kontraktu."""
    text = raw_text.strip()
    if not text:
        return False
    parsed = _extract_json_dict(text)
    if parsed is not None and any(k in parsed for k in _CONTRACT_KEYS):
        return True
    return "#!!#" in text and "#-#" in text


def extract_contract_summary(raw_text: str) -> str:
    """Vráti stručný popis zachytenej odpovede pre dialóg potvrdenia pokračovania."""
    parsed = _extract_json_dict(raw_text)
    if parsed is None:
        return "Zachytený patch kód podľa kontraktu."
    task_id = str(parsed.get("ID") or "").strip()
    status = str(parsed.get("codev_task_status") or "").strip()
    cont = str(parsed.get("continuation_prompt") or parsed.get("plan_title") or "").strip()
    parts = [p for p in (task_id, status, cont) if p]
    return " | ".join(parts) if parts else "Zachytená JSON odpoveď podľa kontraktu."


def open_ai_in_browser(url: str) -> Result[str]:
    """Otvorí zvolenú AI službu v predvolenom webovom prehliadači."""
    clean = url.strip()
    lowered = clean.lower()
    if not (lowered.startswith("https://") or lowered.startswith("http://")):
        return Result.fail("URL adresa AI služby musí začínať na http:// alebo https://.", "INVALID_URL")
    if not webbrowser.open(clean):
        return Result.fail(f"Nepodarilo sa otvoriť prehliadač pre {clean}.", "BROWSER_ERROR")
    return Result.ok(clean)


class ClipboardScanner(QObject):
    """1-sekundový skener schránky detegujúci prichádzajúci kód/JSON podľa kontraktu."""

    contract_detected = Signal(str)

    def __init__(
        self,
        clipboard: QClipboard | None = None,
        interval_ms: int = SCAN_INTERVAL_MS,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._clipboard = clipboard
        self._last_seen_text = ""
        self._timer = QTimer(self)
        self._timer.setInterval(max(200, interval_ms))
        self._timer.timeout.connect(self.scan_once)

    def is_active(self) -> bool:
        """Vráti True, ak beží pravidelné skenovanie schránky."""
        return self._timer.isActive()

    def start(self) -> None:
        """Spustí 1-sekundové skenovanie schránky."""
        if not self._timer.isActive():
            self._timer.start()

    def stop(self) -> None:
        """Zastaví skenovanie schránky."""
        self._timer.stop()

    def mark_processed(self, text: str) -> None:
        """Poznačí text ako už spracovaný, aby sa neopakovala detekcia."""
        self._last_seen_text = text

    def scan_once(self) -> bool:
        """Jednorazovo skontroluje schránku a pri zhode s kontraktom vyšle signál."""
        target = _resolve_clipboard(self._clipboard)
        if target is None:
            return False
        raw_text = target.text() or ""
        if not raw_text.strip() or raw_text == self._last_seen_text:
            return False
        if not is_contract_payload(raw_text):
            return False
        self._last_seen_text = raw_text
        self.contract_detected.emit(raw_text)
        return True
