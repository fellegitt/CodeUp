from __future__ import annotations
#FP: [V3|repo:C] | Atomické logovanie, načítanie a mazanie runtime chýb v .codeup/errors.json cez fs_atomic.

from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import logging
from pathlib import Path
from typing import Any, Final

from src.domain.constants import CODEUP_DIR, ERRORS_LOG_PATH, SCHEMA_VERSION
from src.domain.result import Result
from src.repositories.fs_atomic import atomic_write_json, read_json_object, read_text_safe

_LOG = logging.getLogger(__name__)
MAX_ERROR_LOG_ENTRIES: Final[int] = 50
FAULTHANDLER_LOG_REL_PATH: Final[str] = f"{CODEUP_DIR}/faulthandler.log"
_BENIGN_FAULTHANDLER_CODES: Final[tuple[str, ...]] = ("0x8001010d",)


@dataclass(frozen=True, slots=True)
class ErrorLogEntry:
    """Typovaný záznam o zachytenej runtime alebo fatálnej chybe."""

    error_hash: str
    source: str
    error_type: str
    message: str
    traceback: str = ""
    timestamp: str = ""
    count: int = 1


def compute_runtime_error_hash(source: str, error_type: str, message: str) -> str:
    """Vypočíta krátky deterministický SHA-256 hash chyby (16 hex znakov)."""
    payload = f"{source.strip()}|{error_type.strip()}|{message.strip()}".encode()
    return hashlib.sha256(payload).hexdigest()[:16]


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _serialize_entry(entry: ErrorLogEntry) -> dict[str, Any]:
    return {
        "error_hash": entry.error_hash,
        "source": entry.source,
        "error_type": entry.error_type,
        "message": entry.message,
        "traceback": entry.traceback,
        "timestamp": entry.timestamp,
        "count": entry.count,
    }


def _deserialize_entry(raw: object) -> ErrorLogEntry | None:
    if not isinstance(raw, dict):
        return None
    err_hash = str(raw.get("error_hash") or "").strip()
    source = str(raw.get("source") or "").strip()
    err_type = str(raw.get("error_type") or "").strip()
    message = str(raw.get("message") or "").strip()
    if not err_hash or not source or not err_type:
        return None
    raw_count = raw.get("count", 1)
    count = raw_count if isinstance(raw_count, int) and not isinstance(raw_count, bool) and raw_count > 0 else 1
    return ErrorLogEntry(
        error_hash=err_hash,
        source=source,
        error_type=err_type,
        message=message,
        traceback=str(raw.get("traceback") or ""),
        timestamp=str(raw.get("timestamp") or ""),
        count=count,
    )


class ErrorLogRepository:
    """Správa štruktúrovaného logu runtime chýb v .codeup/errors.json."""

    def __init__(self, project_root: Path, log_rel_path: str = ERRORS_LOG_PATH) -> None:
        self._project_root = Path(project_root)
        self._log_rel_path = log_rel_path

    @property
    def log_path(self) -> Path:
        """Absolútna cesta k súboru errors.json."""
        return self._project_root / self._log_rel_path

    @property
    def crash_dump_path(self) -> Path:
        """Absolútna cesta k súboru pre faulthandler výpis."""
        return self._project_root / FAULTHANDLER_LOG_REL_PATH

    def load_entries(self) -> Result[tuple[ErrorLogEntry, ...]]:
        """Načíta nevyriešené záznamy z errors.json; pri chýbajúcom súbore vráti prázdnu n-ticu."""
        if not self.log_path.is_file():
            return Result.ok(())
        raw_res = read_json_object(self.log_path)
        if raw_res.is_fail:
            return Result.fail(raw_res.error or "Chyba čítania errors.json.", raw_res.error_code or "IO_ERROR")
        raw_items = raw_res.unwrap().get("errors", [])
        if not isinstance(raw_items, list):
            return Result.fail("Pole 'errors' v errors.json musí byť zoznam.", "JSON_ERROR")
        entries = [entry for item in raw_items if (entry := _deserialize_entry(item)) is not None]
        return Result.ok(tuple(entries))

    def _save_entries(self, entries: Collection[ErrorLogEntry]) -> Result[Path]:
        capped = list(entries)[-MAX_ERROR_LOG_ENTRIES:]
        payload = {
            "schema_version": SCHEMA_VERSION,
            "errors": [_serialize_entry(item) for item in capped],
        }
        return atomic_write_json(self.log_path, payload)

    def record_error(
        self,
        source: str,
        error_type: str,
        message: str,
        traceback_text: str = "",
    ) -> Result[ErrorLogEntry]:
        """Atomicky zapíše alebo agreguje runtime chybu do errors.json podľa error_hash."""
        # FUNCTION-EXCEPTION: dedup_error_logging
        clean_source = source.strip() or "runtime"
        clean_type = error_type.strip() or "Error"
        clean_msg = message.strip()
        err_hash = compute_runtime_error_hash(clean_source, clean_type, clean_msg)
        loaded_res = self.load_entries()
        existing = list(loaded_res.unwrap()) if loaded_res.is_ok else []
        now = _now_iso()
        updated: list[ErrorLogEntry] = []
        matched: ErrorLogEntry | None = None
        for item in existing:
            if item.error_hash == err_hash:
                matched = ErrorLogEntry(
                    error_hash=err_hash,
                    source=clean_source,
                    error_type=clean_type,
                    message=clean_msg,
                    traceback=traceback_text or item.traceback,
                    timestamp=now,
                    count=item.count + 1,
                )
                continue
            updated.append(item)
        entry = matched or ErrorLogEntry(
            error_hash=err_hash,
            source=clean_source,
            error_type=clean_type,
            message=clean_msg,
            traceback=traceback_text,
            timestamp=now,
            count=1,
        )
        updated.append(entry)
        save_res = self._save_entries(updated)
        if save_res.is_fail:
            return Result.fail(save_res.error or "Zápis errors.json zlyhal.", save_res.error_code or "IO_ERROR")
        return Result.ok(entry)

    def remove_by_hashes(self, hashes: Collection[str]) -> Result[int]:
        """Odstráni vyriešené záznamy podľa množiny error_hash a vráti počet zmazaných."""
        targets = {h.strip() for h in hashes if h.strip()}
        if not targets or not self.log_path.is_file():
            return Result.ok(0)
        loaded_res = self.load_entries()
        if loaded_res.is_fail:
            return Result.fail(loaded_res.error or "Chyba čítania errors.json.", loaded_res.error_code or "IO_ERROR")
        entries = loaded_res.unwrap()
        kept = [item for item in entries if item.error_hash not in targets]
        removed = len(entries) - len(kept)
        if removed == 0:
            return Result.ok(0)
        save_res = self._save_entries(kept)
        if save_res.is_fail:
            return Result.fail(save_res.error or "Zápis errors.json zlyhal.", save_res.error_code or "IO_ERROR")
        return Result.ok(removed)

    def snapshot_hashes(self) -> tuple[str, ...]:
        """Vráti aktuálnu snímku error_hash z errors.json; pri chybe vráti prázdnu n-ticu."""
        loaded_res = self.load_entries()
        if loaded_res.is_fail:
            return ()
        return tuple(entry.error_hash for entry in loaded_res.unwrap())

    def clear_resolved_hashes(self, hashes: Collection[str]) -> tuple[str, ...]:
        """Odstráni vyriešené chyby podľa snímky hashov a vráti n-ticu skutočne zmazaných hashov."""
        targets = {h.strip() for h in hashes if h.strip()}
        if not targets or not self.log_path.is_file():
            return ()
        loaded_res = self.load_entries()
        if loaded_res.is_fail:
            return ()
        entries = loaded_res.unwrap()
        removed = tuple(item.error_hash for item in entries if item.error_hash in targets)
        if not removed:
            return ()
        kept = [item for item in entries if item.error_hash not in targets]
        save_res = self._save_entries(kept)
        if save_res.is_fail:
            return ()
        return removed

    def clear(self) -> Result[bool]:
        """Vyprázdni zoznam chýb v errors.json."""
        if not self.log_path.is_file():
            return Result.ok(False)
        save_res = self._save_entries(())
        if save_res.is_fail:
            return Result.fail(save_res.error or "Vyčistenie errors.json zlyhalo.", save_res.error_code or "IO_ERROR")
        return Result.ok(True)

    def ingest_faulthandler_dump(self) -> Result[ErrorLogEntry | None]:
        """Ak existuje neprázdny faulthandler.log po predchádzajúcom páde, presunie ho do errors.json."""
        dump_path = self.crash_dump_path
        if not dump_path.is_file():
            return Result.ok(None)
        read_res = read_text_safe(dump_path)
        if read_res.is_fail:
            return Result.fail(read_res.error or "Chyba čítania faulthandler.log.", read_res.error_code or "IO_ERROR")
        text = read_res.unwrap().strip()
        if not text:
            return Result.ok(None)
        if any(code in text.lower() for code in _BENIGN_FAULTHANDLER_CODES):
            try:
                dump_path.unlink(missing_ok=True)
            except OSError as exc:
                _LOG.debug("Nepodarilo sa odstrániť neškodný faulthandler.log: %s", exc)
            _LOG.debug("Ignorovaný nefatálny Windows COM SEH výpis (0x8001010d).")
            return Result.ok(None)
        first_line = text.splitlines()[0][:160]
        rec_res = self.record_error("faulthandler", "FatalCrash", first_line, traceback_text=text)
        if rec_res.is_fail:
            return Result.fail(rec_res.error or "Zápis crash dumpu zlyhal.", rec_res.error_code or "IO_ERROR")
        try:
            dump_path.unlink(missing_ok=True)
        except OSError as exc:
            _LOG.debug("Nepodarilo sa odstrániť faulthandler.log: %s", exc)
        return Result.ok(rec_res.unwrap())
