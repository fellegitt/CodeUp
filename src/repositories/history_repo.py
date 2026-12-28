from __future__ import annotations
#FP: [V3|repo:C] | Jednotný prísne append-only repozitár .codeup/history.jsonl s error_hash a detekciou opakovaných chýb.

from collections.abc import Sequence
from dataclasses import dataclass, field
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any, Final

from src.domain.result import Result

HISTORY_REL_PATH: Final[str] = ".codeup/history.jsonl"
_MAX_EXCERPT_CHARS: Final[int] = 500
_MAX_SUMMARY_CHARS: Final[int] = 400
_HEX_RE: Final[re.Pattern[str]] = re.compile(r"0x[0-9a-fA-F]+")
_LINE_RE: Final[re.Pattern[str]] = re.compile(r"(line\s+)\d+", re.IGNORECASE)
_TIME_RE: Final[re.Pattern[str]] = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?")
_PATH_RE: Final[re.Pattern[str]] = re.compile(r"[A-Za-z]:\\[^\s'\"]+|/(?:[\w.\-]+/)+[\w.\-]+")
_WS_RE: Final[re.Pattern[str]] = re.compile(r"\s+")


@dataclass(frozen=True, slots=True)
class HistoryRecord:
    """Nemenný auditný záznam jedného riadku v .codeup/history.jsonl."""

    event_type: str
    timestamp: str
    session: str = ""
    round_number: int = 0
    status: str = ""
    summary: str = ""
    files_changed: tuple[str, ...] = ()
    test_exit_code: int | None = None
    error_hash: str = ""
    error_excerpt: str = ""
    metadata: tuple[tuple[str, Any], ...] = ()

    def to_json_dict(self) -> dict[str, Any]:
        """Serializuje záznam do kompaktného JSON objektu bez celých zdrojákov."""
        payload: dict[str, Any] = {
            "event_type": self.event_type,
            "timestamp": self.timestamp,
            "session": self.session,
            "round": self.round_number,
            "status": self.status,
            "summary": self.summary[:_MAX_SUMMARY_CHARS],
            "files_changed": list(self.files_changed),
            "test_exit_code": self.test_exit_code,
            "error_hash": self.error_hash,
            "error_excerpt": self.error_excerpt[:_MAX_EXCERPT_CHARS],
        }
        if self.metadata:
            payload["meta"] = {k: v for k, v in self.metadata}
        return payload


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def normalize_error_text(raw_error: str) -> str:
    """Normalizuje chybový text odstránením ciest, časových pečiatok, hex adries a čísel riadkov."""
    text = raw_error.strip().lower()
    if not text:
        return ""
    text = _TIME_RE.sub("<ts>", text)
    text = _PATH_RE.sub("<path>", text)
    text = _HEX_RE.sub("<hex>", text)
    text = _LINE_RE.sub(r"\1<n>", text)
    text = _WS_RE.sub(" ", text).strip()
    return text


def compute_error_hash(raw_error: str) -> str:
    """Vypočíta deterministický SHA-256 hash normalizovanej chyby."""
    normalized = normalize_error_text(raw_error)
    if not normalized:
        return ""
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def _parse_history_lines(raw_lines: Sequence[str]) -> Result[tuple[HistoryRecord, ...]]:
    records: list[HistoryRecord] = []
    for line_no, line in enumerate(raw_lines, start=1):
        clean = line.strip()
        if not clean:
            continue
        try:
            parsed = json.loads(clean)
        except json.JSONDecodeError as exc:
            return Result.fail(f"Chyba čítania history.jsonl: {exc}", error_code="HISTORY_CORRUPTED")
        if not isinstance(parsed, dict):
            return Result.fail(
                f"Neplatný záznam v history.jsonl na riadku {line_no}.",
                error_code="HISTORY_CORRUPTED",
            )
        records.append(_deserialize_record(parsed))
    return Result.ok(tuple(records))


def _deserialize_record(raw: dict[str, Any]) -> HistoryRecord:
    files_raw = raw.get("files_changed", [])
    files = tuple(str(item) for item in files_raw) if isinstance(files_raw, list) else ()
    meta_raw = raw.get("meta", {})
    meta = tuple(meta_raw.items()) if isinstance(meta_raw, dict) else ()
    exit_raw = raw.get("test_exit_code")
    exit_code = exit_raw if isinstance(exit_raw, int) and not isinstance(exit_raw, bool) else None
    round_raw = raw.get("round", 0)
    round_no = round_raw if isinstance(round_raw, int) and not isinstance(round_raw, bool) else 0
    return HistoryRecord(
        event_type=str(raw.get("event_type", "")),
        timestamp=str(raw.get("timestamp", "")),
        session=str(raw.get("session", "")),
        round_number=round_no,
        status=str(raw.get("status", "")),
        summary=str(raw.get("summary", "")),
        files_changed=files,
        test_exit_code=exit_code,
        error_hash=str(raw.get("error_hash", "")),
        error_excerpt=str(raw.get("error_excerpt", "")),
        metadata=meta,
    )


@dataclass(frozen=True, slots=True)
class HistoryRepository:
    """Append-only repozitár histórie kôl, kompakcií WIP a rollbackov."""

    project_root: Path
    history_rel_path: str = field(default=HISTORY_REL_PATH)

    @property
    def history_path(self) -> Path:
        """Úplná cesta k súboru .codeup/history.jsonl."""
        return self.project_root / self.history_rel_path

    def append_record(self, record: HistoryRecord) -> Result[HistoryRecord]:
        """Prísne pripojí jeden JSON riadok na koniec súboru history.jsonl."""
        line = json.dumps(record.to_json_dict(), ensure_ascii=False, separators=(",", ":")) + "\n"
        try:
            self.history_path.parent.mkdir(parents=True, exist_ok=True)
            with self.history_path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(line)
                handle.flush()
                os.fsync(handle.fileno())
            return Result.ok(record)
        except OSError as exc:
            return Result.fail(f"Zápis do history.jsonl zlyhal: {exc}", error_code="HISTORY_IO_ERROR")

    def append_round_audit(
        self,
        *,
        session: str,
        round_number: int,
        status: str,
        summary: str,
        files_changed: Sequence[str] = (),
        test_exit_code: int | None = None,
        error_text: str = "",
        validation_level: str = "A",
        stagnation_rounds: int = 0,
    ) -> Result[HistoryRecord]:
        """Pripojí auditný záznam round_audit bez ukladania celých zdrojákov ani promptov."""
        err_hash = compute_error_hash(error_text) if error_text.strip() else ""
        excerpt = normalize_error_text(error_text)[:_MAX_EXCERPT_CHARS] if error_text.strip() else ""
        record = HistoryRecord(
            event_type="round_audit",
            timestamp=_utc_now_iso(),
            session=session,
            round_number=round_number,
            status=status,
            summary=summary,
            files_changed=tuple(files_changed),
            test_exit_code=test_exit_code,
            error_hash=err_hash,
            error_excerpt=excerpt,
            metadata=(("validation_level", validation_level), ("stagnation_rounds", stagnation_rounds)),
        )
        return self.append_record(record)

    def append_wip_compaction(
        self,
        *,
        session: str,
        round_number: int,
        tokens_before: int,
        tokens_after: int,
        archived_done_tasks: int,
        archived_task_ids: Sequence[str] = (),
    ) -> Result[HistoryRecord]:
        """Pripojí záznam wip_compaction o deterministickom zhusťovaní wip.txt."""
        record = HistoryRecord(
            event_type="wip_compaction",
            timestamp=_utc_now_iso(),
            session=session,
            round_number=round_number,
            status="compacted",
            summary=f"Kompakcia WIP: {tokens_before} -> {tokens_after} tokenov.",
            metadata=(
                ("tokens_before", tokens_before),
                ("tokens_after", tokens_after),
                ("archived_done_tasks", archived_done_tasks),
                ("archived_task_ids", list(archived_task_ids)),
            ),
        )
        return self.append_record(record)

    def append_rollback(
        self,
        *,
        session: str,
        round_number: int,
        iter_name: str,
        restored_files: Sequence[str],
        reason: str = "manual_rollback",
    ) -> Result[HistoryRecord]:
        """Pripojí záznam rollback bez vymazania existujúcej histórie."""
        record = HistoryRecord(
            event_type="rollback",
            timestamp=_utc_now_iso(),
            session=session,
            round_number=round_number,
            status="rolled_back",
            summary=f"Rollback iterácie {iter_name} ({reason}).",
            files_changed=tuple(restored_files),
            metadata=(("iter_name", iter_name), ("reason", reason)),
        )
        return self.append_record(record)

    def read_records(self) -> Result[tuple[HistoryRecord, ...]]:
        """Načíta všetky záznamy z .codeup/history.jsonl v poradí zápisu."""
        if not self.history_path.exists():
            return Result.ok(())
        try:
            raw_lines = self.history_path.read_text(encoding="utf-8").splitlines()
        except OSError as exc:
            return Result.fail(f"Chyba čítania history.jsonl: {exc}", error_code="HISTORY_CORRUPTED")
        return _parse_history_lines(raw_lines)

    def detect_repeated_error(self) -> Result[tuple[bool, str | None, tuple[HistoryRecord, ...]]]:
        """Zistí, či posledné 2 zlyhania v history.jsonl majú zhodný normalizovaný error_hash."""
        rec_res = self.read_records()
        if rec_res.is_fail:
            return Result.fail(rec_res.error or "Chyba čítania histórie.", rec_res.error_code or "HISTORY_CORRUPTED")
        failures = [rec for rec in rec_res.unwrap() if rec.error_hash]
        if len(failures) < 2:
            return Result.ok((False, None, tuple(failures)))
        last_two = (failures[-2], failures[-1])
        is_repeated = last_two[0].error_hash == last_two[1].error_hash
        return Result.ok((is_repeated, last_two[1].error_hash if is_repeated else None, last_two))
