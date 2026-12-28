from __future__ import annotations
#FP: [V3|repo:C] | Atomický JSON repozitár štruktúrovaného logovania interakcie AI a programu do .codeup/ai_interaction.json.

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import datetime as dt
import logging
from pathlib import Path
from typing import Any, Final, Protocol

from src.domain.constants import AI_INTERACTION_LOG_PATH, AI_INTERACTION_MAX_RECORDS, SCHEMA_VERSION
from src.domain.enums import AiInteractionPhase, AiInteractionStatus
from src.domain.models_patch import AttachedFileMeta
from src.domain.result import Result
from src.repositories.fs_atomic import atomic_write_json, read_json_object

_LOG = logging.getLogger(__name__)
_MAX_TEXT_CHARS: Final[int] = 8000
_MAX_SUMMARY_CHARS: Final[int] = 1000

type InteractionMetadataInput = Mapping[str, Any] | Sequence[tuple[str, Any]] | None


def utc_now_iso() -> str:
    return dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat()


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
        if not isinstance(self.phase, AiInteractionPhase) or not isinstance(self.status, AiInteractionStatus):
            raise TypeError("phase/status musia byť AiInteractionPhase/AiInteractionStatus.")
        if self.round_number < 0 or self.duration_ms < 0:
            raise ValueError("round_number a duration_ms nesmú byť záporné.")

    def to_json_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "timestamp": self.timestamp, "phase": self.phase.value, "run_id": self.run_id,
            "round": self.round_number, "status": self.status.value, "duration_ms": round(self.duration_ms, 2),
            "prompt_text": self.prompt_text[:_MAX_TEXT_CHARS],
            "attached_files": [item.to_json_dict() for item in self.attached_files],
            "response_text": self.response_text[:_MAX_TEXT_CHARS],
            "result_summary": self.result_summary[:_MAX_SUMMARY_CHARS],
            "error_code": self.error_code, "error_message": self.error_message[:_MAX_SUMMARY_CHARS],
        }
        if self.metadata:
            payload["meta"] = dict(self.metadata)
        return payload


class AiInteractionLogRepo(Protocol):
    def append_record(self, record: AiInteractionRecord) -> Result[AiInteractionRecord]: ...


def _normalize_metadata(metadata: InteractionMetadataInput) -> tuple[tuple[str, Any], ...]:
    if not metadata:
        return ()
    items = metadata.items() if isinstance(metadata, Mapping) else metadata
    return tuple((str(key), value) for key, value in items)


def build_interaction_record(
    *,
    phase: AiInteractionPhase,
    timestamp: str | None = None,
    run_id: str = "",
    round_number: int = 0,
    status: AiInteractionStatus = AiInteractionStatus.OK,
    duration_ms: float = 0.0,
    prompt_text: str = "",
    attached_files: Sequence[AttachedFileMeta] = (),
    response_text: str = "",
    result_summary: str = "",
    error_code: str = "",
    error_message: str = "",
    metadata: InteractionMetadataInput = None,
) -> AiInteractionRecord:
    return AiInteractionRecord(
        phase=phase, timestamp=timestamp if timestamp is not None else utc_now_iso(),
        run_id=run_id, round_number=round_number, status=status, duration_ms=round(float(duration_ms), 2),
        prompt_text=prompt_text, attached_files=tuple(attached_files), response_text=response_text,
        result_summary=result_summary, error_code=error_code, error_message=error_message,
        metadata=_normalize_metadata(metadata),
    )


def log_ai_interaction(
    repo: AiInteractionLogRepo | None,
    *,
    phase: AiInteractionPhase,
    timestamp: str | None = None,
    run_id: str = "",
    round_number: int = 0,
    status: AiInteractionStatus = AiInteractionStatus.OK,
    duration_ms: float = 0.0,
    prompt_text: str = "",
    attached_files: Sequence[AttachedFileMeta] = (),
    response_text: str = "",
    result_summary: str = "",
    error_code: str = "",
    error_message: str = "",
    metadata: InteractionMetadataInput = None,
    logger: logging.Logger | None = None,
) -> Result[AiInteractionRecord] | None:
    if repo is None:
        return None
    record = build_interaction_record(
        phase=phase, timestamp=timestamp, run_id=run_id, round_number=round_number, status=status,
        duration_ms=duration_ms, prompt_text=prompt_text, attached_files=attached_files,
        response_text=response_text, result_summary=result_summary, error_code=error_code,
        error_message=error_message, metadata=metadata,
    )
    res = repo.append_record(record)
    if res.is_fail:
        (logger or _LOG).warning("Zápis AI interakcie (%s) zlyhal: %s", phase.value, res.error or res.error_code)
    return res


def _nonneg_int(val: Any) -> int:
    return val if isinstance(val, int) and not isinstance(val, bool) and val >= 0 else 0


def _deser_attached(raw: object) -> AttachedFileMeta | None:
    if not isinstance(raw, dict) or not str(raw.get("rel_path", "")).strip():
        return None
    return AttachedFileMeta(
        rel_path=str(raw["rel_path"]).strip(), size_bytes=_nonneg_int(raw.get("size_bytes", 0)),
        estimated_tokens=_nonneg_int(raw.get("estimated_tokens", 0)),
        is_binary=bool(raw.get("is_binary", False)), included=bool(raw.get("included", True)),
    )


def _deser_record(raw: object) -> Result[AiInteractionRecord]:
    if not isinstance(raw, dict):
        return Result.fail("Záznam v ai_interaction.json musí byť objekt.", "INTERACTION_LOG_CORRUPTED")
    try:
        phase, status = AiInteractionPhase(str(raw.get("phase", ""))), AiInteractionStatus(str(raw.get("status", "")))
        files_raw = raw.get("attached_files", [])
        attached = tuple(m for m in (_deser_attached(x) for x in (files_raw if isinstance(files_raw, list) else ())) if m is not None)
        dur = raw.get("duration_ms", 0.0)
        dur_ms = float(dur) if isinstance(dur, (int, float)) and not isinstance(dur, bool) and dur >= 0 else 0.0
        meta = tuple(raw["meta"].items()) if isinstance(raw.get("meta"), dict) else ()
        return Result.ok(AiInteractionRecord(
            phase=phase, timestamp=str(raw.get("timestamp", "")), run_id=str(raw.get("run_id", "")),
            round_number=_nonneg_int(raw.get("round", 0)), status=status, duration_ms=dur_ms,
            prompt_text=str(raw.get("prompt_text", "")), attached_files=attached,
            response_text=str(raw.get("response_text", "")), result_summary=str(raw.get("result_summary", "")),
            error_code=str(raw.get("error_code", "")), error_message=str(raw.get("error_message", "")),
            metadata=meta,
        ))
    except (TypeError, ValueError) as exc:
        return Result.fail(f"Poškodený záznam v ai_interaction.json: {exc}", "INTERACTION_LOG_CORRUPTED")


@dataclass(frozen=True, slots=True)
class AiInteractionRepository:
    project_root: Path
    log_rel_path: str = field(default=AI_INTERACTION_LOG_PATH)
    max_records: int = field(default=AI_INTERACTION_MAX_RECORDS)

    def __post_init__(self) -> None:
        if self.max_records < 1:
            raise ValueError("max_records musí byť aspoň 1.")

    @property
    def log_path(self) -> Path:
        return self.project_root / self.log_rel_path

    def read_records(self) -> Result[tuple[AiInteractionRecord, ...]]:
        if not self.log_path.is_file():
            return Result.ok(())
        raw_res = read_json_object(self.log_path)
        if raw_res.is_fail:
            return Result.fail(raw_res.error or "Chyba čítania ai_interaction.json.", "INTERACTION_LOG_CORRUPTED")
        raw = raw_res.unwrap()
        if not isinstance(raw.get("records"), list):
            return Result.fail("Neplatná štruktúra ai_interaction.json.", "INTERACTION_LOG_CORRUPTED")
        records: list[AiInteractionRecord] = []
        for item in raw["records"]:
            rec_res = _deser_record(item)
            if rec_res.is_fail:
                return Result.fail(rec_res.error or "Neplatný záznam.", "INTERACTION_LOG_CORRUPTED")
            records.append(rec_res.unwrap())
        return Result.ok(tuple(records))

    def append_record(self, record: AiInteractionRecord) -> Result[AiInteractionRecord]:
        existing = self.read_records()
        if existing.is_fail:
            return Result.fail(existing.error or "Chyba čítania.", existing.error_code or "INTERACTION_LOG_CORRUPTED")
        combined = [*existing.unwrap(), record][-self.max_records:]
        write_res = atomic_write_json(self.log_path, {"schema_version": SCHEMA_VERSION, "records": [r.to_json_dict() for r in combined]})
        if write_res.is_fail:
            return Result.fail(write_res.error or "Zápis zlyhal.", "INTERACTION_LOG_IO_ERROR")
        return Result.ok(record)

    def clear(self) -> Result[None]:
        res = atomic_write_json(self.log_path, {"schema_version": SCHEMA_VERSION, "records": []})
        return Result.ok(None) if res.is_ok else Result.fail(res.error or "Vymazanie zlyhalo.", "INTERACTION_LOG_IO_ERROR")
