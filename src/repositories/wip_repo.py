from __future__ import annotations
#FP: [V3|repo:C] | Atomická perzistencia a typová validácia .codeup/wip_state.json a .codeup/wip.txt.

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.domain.constants import SCHEMA_VERSION, WIP_STATE_PATH, WIP_TXT_PATH
from src.domain.enums import DeltaQuestionType, IdeaCategory, WipTaskStatus
from src.domain.models_wip import (
    PendingRepair,
    WipEngineState,
    WipEngineTask,
    WipFileNote,
    WipIdea,
    WipQuestion,
)
from src.domain.result import Result
from src.repositories.fs_atomic import atomic_write_json, atomic_write_text, read_json_object, read_text_safe


def _as_dict(raw: Any, name: str) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError(f"Položka '{name}' musí byť objekt.")
    return raw


def _as_list(raw: Any, name: str) -> list[Any]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError(f"Položka '{name}' musí byť zoznam.")
    return raw


def _as_str(raw: Any, name: str, default: str = "") -> str:
    if raw is None:
        return default
    if not isinstance(raw, str):
        raise ValueError(f"Položka '{name}' musí byť reťazec.")
    return raw


def _as_int(raw: Any, name: str, default: int) -> int:
    if raw is None:
        return default
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ValueError(f"Položka '{name}' musí byť celé číslo.")
    return raw


def _as_bool(raw: Any, name: str, default: bool) -> bool:
    if raw is None:
        return default
    if not isinstance(raw, bool):
        raise ValueError(f"Položka '{name}' musí byť boolean.")
    return raw


def _as_str_tuple(raw: Any, name: str) -> tuple[str, ...]:
    items = _as_list(raw, name)
    if any(not isinstance(item, str) for item in items):
        raise ValueError(f"Všetky prvky '{name}' musia byť reťazce.")
    return tuple(items)


def _ser_task(t: WipEngineTask) -> dict[str, Any]:
    return {
        "id": t.id, "parent": t.parent, "title": t.title, "status": t.status.value,
        "done_criteria": t.done_criteria, "files": list(t.files), "note": t.note, "priority": t.priority,
    }


def _deser_task(raw: Any) -> WipEngineTask:
    d = _as_dict(raw, "engine_task")
    return WipEngineTask(
        id=_as_str(d.get("id"), "id"), parent=_as_str(d.get("parent"), "parent"),
        title=_as_str(d.get("title"), "title"),
        status=WipTaskStatus(_as_str(d.get("status"), "status", WipTaskStatus.PENDING.value)),
        done_criteria=_as_str(d.get("done_criteria"), "done_criteria"),
        files=_as_str_tuple(d.get("files"), "files"),
        note=_as_str(d.get("note"), "note"), priority=_as_int(d.get("priority"), "priority", 1),
    )


def _ser_question(q: WipQuestion) -> dict[str, Any]:
    return {
        "question_id": q.question_id, "prompt": q.prompt, "question_type": q.question_type.value,
        "options": list(q.options), "answer": q.answer, "resolved": q.resolved,
    }


def _deser_question(raw: Any) -> WipQuestion:
    d = _as_dict(raw, "question")
    return WipQuestion(
        question_id=_as_str(d.get("question_id"), "question_id"), prompt=_as_str(d.get("prompt"), "prompt"),
        question_type=DeltaQuestionType(_as_str(d.get("question_type"), "question_type", DeltaQuestionType.SINGLE.value)),
        options=_as_str_tuple(d.get("options"), "options"),
        answer=_as_str(d.get("answer"), "answer"), resolved=_as_bool(d.get("resolved"), "resolved", False),
    )


def _ser_idea(idea: WipIdea) -> dict[str, Any]:
    return {
        "idea_id": idea.idea_id, "title": idea.title, "description": idea.description,
        "category": idea.category.value, "status": idea.status,
    }


def _deser_idea(raw: Any) -> WipIdea:
    d = _as_dict(raw, "idea")
    return WipIdea(
        idea_id=_as_str(d.get("idea_id"), "idea_id"), title=_as_str(d.get("title"), "title"),
        description=_as_str(d.get("description"), "description"),
        category=IdeaCategory(_as_str(d.get("category"), "category", IdeaCategory.INE.value)),
        status=_as_str(d.get("status"), "status", "pending"),
    )


def _ser_repair(r: PendingRepair | None) -> dict[str, Any] | None:
    if r is None:
        return None
    return {
        "error_code": r.error_code, "error_message": r.error_message,
        "affected_files": list(r.affected_files), "error_hash": r.error_hash, "attempt_count": r.attempt_count,
    }


def _deser_repair(raw: Any) -> PendingRepair | None:
    if raw is None:
        return None
    d = _as_dict(raw, "pending_repair")
    return PendingRepair(
        error_code=_as_str(d.get("error_code"), "error_code"),
        error_message=_as_str(d.get("error_message"), "error_message"),
        affected_files=_as_str_tuple(d.get("affected_files"), "affected_files"),
        error_hash=_as_str(d.get("error_hash"), "error_hash"),
        attempt_count=_as_int(d.get("attempt_count"), "attempt_count", 1),
    )


def serialize_wip_engine_state(state: WipEngineState) -> dict[str, Any]:
    return {
        "schema_version": state.schema_version,
        "active_session": state.active_session,
        "current_round": state.current_round,
        "applied_rounds": list(state.applied_rounds),
        "stagnation_rounds": state.stagnation_rounds,
        "consecutive_need_files_rounds": state.consecutive_need_files_rounds,
        "pending_need_files": list(state.pending_need_files),
        "tasks": [_ser_task(t) for t in state.tasks],
        "file_notes": [{"path": n.path, "note": n.note} for n in state.file_notes],
        "lessons": list(state.lessons),
        "questions": [_ser_question(q) for q in state.questions],
        "ideas": [_ser_idea(i) for i in state.ideas],
        "last_summary": state.last_summary,
        "last_verify_exit_code": state.last_verify_exit_code,
        "last_verify_command": state.last_verify_command,
        "last_verify_error": state.last_verify_error,
        "pending_repair": _ser_repair(state.pending_repair),
    }


def deserialize_wip_engine_state(raw: dict[str, Any]) -> WipEngineState:
    exit_raw = raw.get("last_verify_exit_code")
    if exit_raw is not None and (isinstance(exit_raw, bool) or not isinstance(exit_raw, int)):
        raise ValueError("Položka 'last_verify_exit_code' musí byť celé číslo alebo None.")
    notes = tuple(
        WipFileNote(path=_as_str(_as_dict(i, "file_note").get("path"), "path"), note=_as_str(_as_dict(i, "file_note").get("note"), "note"))
        for i in _as_list(raw.get("file_notes"), "file_notes")
    )
    return WipEngineState(
        active_session=_as_str(raw.get("active_session"), "active_session"),
        current_round=_as_int(raw.get("current_round"), "current_round", 1),
        applied_rounds=_as_str_tuple(raw.get("applied_rounds"), "applied_rounds"),
        stagnation_rounds=_as_int(raw.get("stagnation_rounds"), "stagnation_rounds", 0),
        consecutive_need_files_rounds=_as_int(raw.get("consecutive_need_files_rounds"), "consecutive_need_files_rounds", 0),
        pending_need_files=_as_str_tuple(raw.get("pending_need_files"), "pending_need_files"),
        tasks=tuple(_deser_task(t) for t in _as_list(raw.get("tasks"), "tasks")),
        file_notes=notes,
        lessons=_as_str_tuple(raw.get("lessons"), "lessons"),
        questions=tuple(_deser_question(q) for q in _as_list(raw.get("questions"), "questions")),
        ideas=tuple(_deser_idea(i) for i in _as_list(raw.get("ideas"), "ideas")),
        last_summary=_as_str(raw.get("last_summary"), "last_summary"),
        last_verify_exit_code=exit_raw,
        last_verify_command=_as_str(raw.get("last_verify_command"), "last_verify_command"),
        last_verify_error=_as_str(raw.get("last_verify_error"), "last_verify_error"),
        pending_repair=_deser_repair(raw.get("pending_repair")),
        schema_version=_as_int(raw.get("schema_version"), "schema_version", SCHEMA_VERSION),
    )


@dataclass(frozen=True, slots=True)
class WipStateRepository:
    project_root: Path
    state_rel_path: str = field(default=WIP_STATE_PATH)
    txt_rel_path: str = field(default=WIP_TXT_PATH)

    @property
    def state_path(self) -> Path:
        return self.project_root / self.state_rel_path

    @property
    def txt_path(self) -> Path:
        return self.project_root / self.txt_rel_path

    def load_state(self) -> Result[WipEngineState]:
        raw_res = read_json_object(self.state_path)
        if raw_res.is_fail:
            return Result.fail(raw_res.error or "Chyba čítania wip_state.json", raw_res.error_code or "IO_ERROR")
        try:
            return Result.ok(deserialize_wip_engine_state(raw_res.unwrap()))
        except ValueError as exc:
            return Result.fail(f"Neplatný obsah wip_state.json: {exc}", error_code="WIP_STATE_ERROR")

    def save_state(self, state: WipEngineState) -> Result[Path]:
        return atomic_write_json(self.state_path, serialize_wip_engine_state(state))

    def load_wip_txt(self) -> Result[str]:
        return read_text_safe(self.txt_path)

    def save_wip_txt(self, content: str) -> Result[Path]:
        return atomic_write_text(self.txt_path, content)
