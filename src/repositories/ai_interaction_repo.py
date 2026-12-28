from __future__ import annotations
#FP: [V3|repo:C] | Atomický JSON repozitár štruktúrovaného logovania interakcie AI a programu do .codeup/ai_interaction.json.

from collections.abc import Sequence
from dataclasses import dataclass, field
import datetime as dt
from enum import StrEnum
import json
import os
from pathlib import Path
import tempfile
from typing import Any, Final

from src.domain.constants import AI_INTERACTION_LOG_PATH, AI_INTERACTION_MAX_RECORDS, SCHEMA_VERSION
from src.domain.result import Result

_MAX_TEXT_CHARS: Final[int] = 8000
_MAX_SUMMARY_CHARS: Final[int] = 1000


class AiInteractionPhase(StrEnum):
    """Fázy životného cyklu interakcie medzi AI a aplikáciou CodeUp."""

    PROMPT_BUILD = "prompt_build"
    PROMPT_SEND_CLIPBOARD = "prompt_send_clipboard"
    PROMPT_SEND_BROWSER = "prompt_send_browser"
    RESPONSE_RECEIVE = "response_receive"
    BLOCK_PARSE = "block_parse"
    PATCH_PLAN = "patch_plan"
    PATCH_APPLY = "patch_apply"
    VERIFICATION = "verification"
    ERROR = "error"


class AiInteractionStatus(StrEnum):
    """Výsledný stav zaznamenanej fázy interakcie."""

    OK = "ok"
    FAILED = "failed"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"


def utc_now_iso() -> str:
    """Vráti aktuálnu UTC časovú pečiatku v ISO-8601 formáte."""
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


@dataclass(frozen=True, slots=True)
class AttachedFileMeta:
    """Metadáta priloženého súboru bez uloženia jeho obsahu."""

    rel_path: str
    size_bytes: int = 0
    estimated_tokens: int = 0
    is_binary: bool = False
    included: bool = True

    def __post_init__(self) -> None:
        if not self.rel_path.strip():
            raise ValueError("rel_path v AttachedFileMeta nesmie byť prázdny.")
        if self.size_bytes < 0 or self.estimated_tokens < 0:
            raise ValueError("size_bytes a estimated_tokens nesmú byť záporné.")

    def to_json_dict(self) -> dict[str, Any]:
        """Serializuje metadáta priloženého súboru do JSON objektu."""
        return {
            "rel_path": self.rel_path,
            "size_bytes": self.size_bytes,
            "estimated_tokens": self.estimated_tokens,
            "is_binary": self.is_binary,
            "included": self.included,
        }


@dataclass(frozen=True, slots=True)
class AiInteractionRecord:
    """Nemenný záznam jedného kroku interakcie AI a programu CodeUp."""

    phase: AiInteractionPhase
    timestamp: str
    run_id: str = ""
    round_number: int = 0
    status: AiInteractionStatus = AiInteractionStatus.OK
    duration_ms: float = 0.0
    prompt_text: str = ""
    attached_files: tuple[AttachedFileMeta, ...] = ()
    response_text: str = ""
    result_summary: str = ""
    error_code: str = ""
    error_message: str = ""
    metadata: tuple[tuple[str, Any], ...] = ()

    def __post_init__(self) -> None:
        if not self.timestamp.strip():
            raise ValueError("timestamp v AiInteractionRecord nesmie byť prázdny.")
        if not isinstance(self.phase, AiInteractionPhase):
            raise TypeError("phase musí byť AiInteractionPhase.")
        if not isinstance(self.status, AiInteractionStatus):
            raise TypeError("status musí byť AiInteractionStatus.")
        if self.round_number < 0:
            raise ValueError("round_number nesmie byť záporné.")
        if self.duration_ms < 0:
            raise ValueError("duration_ms nesmie byť záporné.")

    def to_json_dict(self) -> dict[str, Any]:
        """Serializuje záznam interakcie do JSON slovníka bez obsahu priložených súborov."""
        payload: dict[str, Any] = {
            "timestamp": self.timestamp,
            "phase": self.phase.value,
            "run_id": self.run_id,
            "round": self.round_number,
            "status": self.status.value,
            "duration_ms": round(self.duration_ms, 2),
            "prompt_text": self.prompt_text[:_MAX_TEXT_CHARS],
            "attached_files": [item.to_json_dict() for item in self.attached_files],
            "response_text": self.response_text[:_MAX_TEXT_CHARS],
            "result_summary": self.result_summary[:_MAX_SUMMARY_CHARS],
            "error_code": self.error_code,
            "error_message": self.error_message[:_MAX_SUMMARY_CHARS],
        }
        if self.metadata:
            payload["meta"] = {k: v for k, v in self.metadata}
        return payload


def _deserialize_attached_file(raw: object) -> AttachedFileMeta | None:
    if not isinstance(raw, dict):
        return None
    rel_path = str(raw.get("rel_path", "")).strip()
    if not rel_path:
        return None
    size_raw = raw.get("size_bytes", 0)
    tokens_raw = raw.get("estimated_tokens", 0)
    size_bytes = size_raw if isinstance(size_raw, int) and not isinstance(size_raw, bool) and size_raw >= 0 else 0
    tokens = tokens_raw if isinstance(tokens_raw, int) and not isinstance(tokens_raw, bool) and tokens_raw >= 0 else 0
    return AttachedFileMeta(
        rel_path=rel_path,
        size_bytes=size_bytes,
        estimated_tokens=tokens,
        is_binary=bool(raw.get("is_binary", False)),
        included=bool(raw.get("included", True)),
    )


def _deserialize_record(raw: object) -> Result[AiInteractionRecord]:
    if not isinstance(raw, dict):
        return Result.fail("Záznam v ai_interaction.json musí byť objekt.", "INTERACTION_LOG_CORRUPTED")
    try:
        phase = AiInteractionPhase(str(raw.get("phase", "")))
        status = AiInteractionStatus(str(raw.get("status", "")))
    except ValueError as exc:
        return Result.fail(f"Neplatná fáza alebo stav v ai_interaction.json: {exc}", "INTERACTION_LOG_CORRUPTED")
    files_raw = raw.get("attached_files", [])
    attached = tuple(
        item for item in (_deserialize_attached_file(x) for x in (files_raw if isinstance(files_raw, list) else ()))
        if item is not None
    )
    meta_raw = raw.get("meta", {})
    meta = tuple(meta_raw.items()) if isinstance(meta_raw, dict) else ()
    round_raw = raw.get("round", 0)
    round_no = round_raw if isinstance(round_raw, int) and not isinstance(round_raw, bool) and round_raw >= 0 else 0
    dur_raw = raw.get("duration_ms", 0.0)
    dur_ms = float(dur_raw) if isinstance(dur_raw, (int, float)) and not isinstance(dur_raw, bool) and dur_raw >= 0 else 0.0
    try:
        record = AiInteractionRecord(
            phase=phase,
            timestamp=str(raw.get("timestamp", "")),
            run_id=str(raw.get("run_id", "")),
            round_number=round_no,
            status=status,
            duration_ms=dur_ms,
            prompt_text=str(raw.get("prompt_text", "")),
            attached_files=attached,
            response_text=str(raw.get("response_text", "")),
            result_summary=str(raw.get("result_summary", "")),
            error_code=str(raw.get("error_code", "")),
            error_message=str(raw.get("error_message", "")),
            metadata=meta,
        )
    except (TypeError, ValueError) as exc:
        return Result.fail(f"Poškodený záznam v ai_interaction.json: {exc}", "INTERACTION_LOG_CORRUPTED")
    return Result.ok(record)


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    tmp_path: Path | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
        tmp_path = Path(tmp_name)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


@dataclass(frozen=True, slots=True)
class AiInteractionRepository:
    """Atomický JSON repozitár interakcií medzi AI a aplikáciou CodeUp."""

    project_root: Path
    log_rel_path: str = field(default=AI_INTERACTION_LOG_PATH)
    max_records: int = field(default=AI_INTERACTION_MAX_RECORDS)

    def __post_init__(self) -> None:
        if self.max_records < 1:
            raise ValueError("max_records musí byť aspoň 1.")

    @property
    def log_path(self) -> Path:
        """Úplná cesta k súboru .codeup/ai_interaction.json."""
        return self.project_root / self.log_rel_path

    def read_records(self) -> Result[tuple[AiInteractionRecord, ...]]:
        """Načíta všetky záznamy z .codeup/ai_interaction.json."""
        if not self.log_path.is_file():
            return Result.ok(())
        try:
            raw = json.loads(self.log_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return Result.fail(f"Chyba čítania ai_interaction.json: {exc}", "INTERACTION_LOG_CORRUPTED")
        if not isinstance(raw, dict) or not isinstance(raw.get("records"), list):
            return Result.fail("Neplatná štruktúra ai_interaction.json.", "INTERACTION_LOG_CORRUPTED")
        records: list[AiInteractionRecord] = []
        for item in raw["records"]:
            rec_res = _deserialize_record(item)
            if rec_res.is_fail:
                return Result.fail(rec_res.error or "Neplatný záznam.", rec_res.error_code or "INTERACTION_LOG_CORRUPTED")
            records.append(rec_res.unwrap())
        return Result.ok(tuple(records))

    def append_record(self, record: AiInteractionRecord) -> Result[AiInteractionRecord]:
        """Atomicky pridá záznam do .codeup/ai_interaction.json so zachovaním limitu."""
        existing_res = self.read_records()
        if existing_res.is_fail:
            return Result.fail(
                existing_res.error or "Chyba čítania ai_interaction.json.",
                existing_res.error_code or "INTERACTION_LOG_CORRUPTED",
            )
        combined = [*existing_res.unwrap(), record][-self.max_records:]
        payload: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "records": [item.to_json_dict() for item in combined],
        }
        try:
            _atomic_write_json(self.log_path, payload)
        except OSError as exc:
            return Result.fail(f"Zápis do ai_interaction.json zlyhal: {exc}", "INTERACTION_LOG_IO_ERROR")
        return Result.ok(record)

    def clear(self) -> Result[None]:
        """Vyprázdni záznamy v .codeup/ai_interaction.json."""
        payload: dict[str, Any] = {"schema_version": SCHEMA_VERSION, "records": []}
        try:
            _atomic_write_json(self.log_path, payload)
        except OSError as exc:
            return Result.fail(f"Vymazanie ai_interaction.json zlyhalo: {exc}", "INTERACTION_LOG_IO_ERROR")
        return Result.ok(None)
