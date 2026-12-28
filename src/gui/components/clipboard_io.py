from __future__ import annotations
#FP: [V3|ui:C] | Natívne kopírovanie súborov aj čistého textu promptu do schránky a bezpečné čítanie AI odpovede.
#FD: id=ui.clipboard | triggers=copy_prompt_files_to_clipboard,copy_prompt_text_to_clipboard,read_ai_response_from_clipboard | inputs=paths,text,QClipboard | outputs=Result[int],Result[str]

import hashlib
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
DEBOUNCE_MS = 150
MAX_CLIPBOARD_BYTES = 2 * 1024 * 1024
_CONTRACT_KEYS = ("codev_task_status", "edits", "wip_updates", "response_type")
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)
_BACKTICK_FENCE_RE = re.compile(r"^`{3,}[^`]*$")


def compute_payload_sha256(text: str) -> str:
    """Vypočíta SHA-256 hash textového obsahu pre detekciu vlastného odchádzajúceho balíka."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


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


def clean_clipboard_response_text(raw_text: str) -> str:
    """Odstráni osamelé a okolité Markdown fence riadky (napr. ``` alebo ```python) mimo blokov."""
    if "```" not in raw_text:
        return raw_text
    lines = raw_text.splitlines()
    cleaned: list[str] = []
    in_body_block = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#@@ WRITE") or stripped.startswith("#@@ REPLACE"):
            in_body_block = True
            cleaned.append(line)
            continue
        if in_body_block and stripped.startswith("#@@ END"):
            in_body_block = False
            cleaned.append(line)
            continue
        if not in_body_block and _BACKTICK_FENCE_RE.match(stripped):
            continue
        cleaned.append(line)
    result = "\n".join(cleaned)
    if raw_text.endswith("\n") and result:
        result += "\n"
    return result


def read_ai_response_from_clipboard(clipboard: QClipboard | None = None) -> Result[str]:
    """Bezpečne načíta a vyčistí text AI odpovede zo systémovej schránky."""
    target_clipboard = _resolve_clipboard(clipboard)
    if target_clipboard is None:
        return Result.fail("Systémová schránka nie je dostupná.", "CLIPBOARD_UNAVAILABLE")
    raw_text = target_clipboard.text() or ""
    cleaned = clean_clipboard_response_text(raw_text)
    if not cleaned.strip():
        return Result.fail("Schránka neobsahuje žiadny text AI odpovede.", "EMPTY_CLIPBOARD")
    return Result.ok(cleaned)


def _try_parse_json_dict(raw: str) -> dict[str, object] | None:
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        _LOG.debug("Neplatný JSON blok v schránke: %s", exc)
        return None
    return parsed if isinstance(parsed, dict) else None


def _extract_json_dict(raw_text: str) -> dict[str, object] | None:
    text = raw_text.strip()
    if "#!!#" in text:
        tail = text.split("#!!#")[-1].strip()
        tail = re.sub(r"(?:`{3,}|~{4,})\s*(?:</details>)?.*$", "", tail, flags=re.DOTALL).strip()
        if (parsed := _try_parse_json_dict(tail)) is not None:
            return parsed
    if text.startswith("{"):
        if (parsed := _try_parse_json_dict(text)) is not None:
            return parsed
    for match in _JSON_FENCE_RE.finditer(text):
        if (parsed := _try_parse_json_dict(match.group(1))) is not None:
            return parsed
    return None


def is_contract_payload(raw_text: str) -> bool:
    """Overí, či text v schránke obsahuje blokový protokol, JSON alebo patch kód podľa kontraktu."""
    text = raw_text.strip()
    if not text:
        return False
    if "#@@ HEADER" in text and "#!!#" in text:
        return True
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
    if not parts:
        session = str(parsed.get("session") or "").strip()
        raw_round = parsed.get("round")
        round_label = f"kolo {raw_round}" if raw_round is not None and str(raw_round).strip() else ""
        summary = str(parsed.get("summary") or "").strip()
        parts = [p for p in (session, round_label, summary) if p]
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
    """Event-driven skener schránky cez QClipboard.dataChanged so 150 ms debounce."""

    contract_detected = Signal(str)

    def __init__(
        self,
        clipboard: QClipboard | None = None,
        debounce_ms: int = DEBOUNCE_MS,
        max_bytes: int = MAX_CLIPBOARD_BYTES,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._clipboard = clipboard
        self._debounce_ms = max(0, debounce_ms)
        self._max_bytes = max(1, max_bytes)
        self._active = False
        self._connected_clipboard: QClipboard | None = None
        self._debounce_seq = 0
        self._last_seen_text = ""
        self._outgoing_hashes: set[str] = set()

    def is_active(self) -> bool:
        """Vráti True, ak je event-driven sledovanie schránky aktívne."""
        return self._active

    def start(self) -> None:
        """Pripojí sa na QClipboard.dataChanged bez pravidelného pollingu."""
        if self._active:
            return
        self._active = True
        target = _resolve_clipboard(self._clipboard)
        if target is not None and self._connected_clipboard is not target:
            target.dataChanged.connect(self._on_data_changed)
            self._connected_clipboard = target

    def stop(self) -> None:
        """Odpojí QClipboard.dataChanged a zruší čakajúci debounce."""
        self._active = False
        self._debounce_seq += 1
        if self._connected_clipboard is not None:
            try:
                self._connected_clipboard.dataChanged.disconnect(self._on_data_changed)
            except RuntimeError:
                _LOG.debug("Signál dataChanged už bol odpojený.")
            self._connected_clipboard = None

    def register_outgoing_hash(self, sha256_hex: str) -> None:
        """Zaregistruje SHA-256 odchádzajúceho balíka ešte pred zápisom do schránky."""
        clean = sha256_hex.strip().lower()
        if clean:
            self._outgoing_hashes.add(clean)

    def register_outgoing_text(self, text: str) -> str:
        """Vypočíta a zaregistruje SHA-256 odchádzajúceho textu."""
        digest = compute_payload_sha256(text)
        self._outgoing_hashes.add(digest)
        return digest

    def mark_processed(self, text: str) -> None:
        """Poznačí text ako už spracovaný, aby sa neopakovala detekcia."""
        self._last_seen_text = text
        self.register_outgoing_text(text)

    def _on_data_changed(self) -> None:
        if not self._active:
            return
        self._debounce_seq += 1
        seq = self._debounce_seq
        QTimer.singleShot(self._debounce_ms, lambda: self._on_debounced(seq))

    def _on_debounced(self, seq: int) -> None:
        if not self._active or seq != self._debounce_seq:
            return
        self.scan_once()

    def scan_once(self) -> bool:
        """Jednorazovo skontroluje textový obsah schránky (max. 2 MB) a pri zhode vyšle signál."""
        target = _resolve_clipboard(self._clipboard)
        if target is None:
            return False
        mime = target.mimeData()
        if mime is not None and not mime.hasText():
            return False
        raw_text = target.text() or ""
        if not raw_text.strip():
            return False
        if len(raw_text.encode("utf-8")) > self._max_bytes:
            return False
        if compute_payload_sha256(raw_text) in self._outgoing_hashes:
            return False
        if raw_text == self._last_seen_text:
            return False
        if not is_contract_payload(raw_text):
            return False
        self._last_seen_text = raw_text
        self.contract_detected.emit(raw_text)
        return True
