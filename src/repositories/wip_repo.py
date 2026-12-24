from __future__ import annotations
#FP: [V3|repo:C] | Atomická perzistencia a typová deserializácia stavu .codeup/wip.json.

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.domain.constants import SCHEMA_VERSION, WIP_TASKS_PATH
from src.domain.enums import ImprovementCategory, QuestionType, WipStatus
from src.domain.models_patch import TestResult
from src.domain.models_wip import (
    ImprovementProposal,
    Questionnaire,
    QuestionItem,
    QuestionOption,
    RoundStats,
    WipTask,
)
from src.domain.result import Result
from src.repositories.fs_atomic import atomic_write_json, read_json_object


@dataclass(frozen=True, slots=True)
class QuestionAnswer:
    """Nemenná odpoveď používateľa na jednu otázku dotazníka."""

    question_id: str
    values: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.question_id.strip():
            raise ValueError("question_id odpovede nesmie byť prázdny.")


@dataclass(frozen=True, slots=True)
class WipState:
    """Kompletný perzistovaný stav súboru .codeup/wip.json."""

    tasks: tuple[WipTask, ...] = ()
    round_stats: tuple[RoundStats, ...] = ()
    improvements: tuple[ImprovementProposal, ...] = ()
    rejected_proposals: tuple[ImprovementProposal, ...] = ()
    questionnaire: Questionnaire | None = None
    answers: tuple[QuestionAnswer, ...] = ()
    last_verify: TestResult | None = None
    schema_version: int = SCHEMA_VERSION


def _as_dict(raw: Any, label: str) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError(f"Položka '{label}' musí byť objekt.")
    return raw


def _as_list(raw: Any, label: str) -> list[Any]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError(f"Položka '{label}' musí byť zoznam.")
    return raw


def _as_str_tuple(raw: Any, label: str) -> tuple[str, ...]:
    items = _as_list(raw, label)
    if not all(isinstance(item, str) for item in items):
        raise ValueError(f"Položka '{label}' musí obsahovať iba reťazce.")
    return tuple(items)


def _as_int(raw: Any, label: str, default: int = 0) -> int:
    value = default if raw is None else raw
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Položka '{label}' musí byť celé číslo.")
    return value


def _as_float(raw: Any, label: str, default: float = 0.0) -> float:
    value = default if raw is None else raw
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"Položka '{label}' musí byť číslo.")
    return float(value)


def _as_bool(raw: Any, label: str, default: bool = False) -> bool:
    value = default if raw is None else raw
    if not isinstance(value, bool):
        raise ValueError(f"Položka '{label}' musí byť bool.")
    return value


def _as_str(raw: Any, label: str, default: str = "") -> str:
    value = default if raw is None else raw
    if not isinstance(value, str):
        raise ValueError(f"Položka '{label}' musí byť reťazec.")
    return value


def _ser_task(t: WipTask) -> dict[str, Any]:
    return {
        "task_id": t.task_id, "title": t.title, "description": t.description,
        "status": t.status.value, "files": list(t.files), "priority": t.priority,
        "depends_on": list(t.depends_on), "last_error": t.last_error,
    }


def _deser_task(raw: Any) -> WipTask:
    d = _as_dict(raw, "task")
    return WipTask(
        task_id=_as_str(d.get("task_id"), "task_id"), title=_as_str(d.get("title"), "title"),
        description=_as_str(d.get("description"), "description"),
        status=WipStatus(_as_str(d.get("status"), "status", WipStatus.TODO.value)),
        files=_as_str_tuple(d.get("files"), "files"), priority=_as_int(d.get("priority"), "priority", 1),
        depends_on=_as_str_tuple(d.get("depends_on"), "depends_on"),
        last_error=_as_str(d.get("last_error"), "last_error"),
    )


def _ser_stats(s: RoundStats) -> dict[str, Any]:
    return {
        "round_number": s.round_number, "prompt_tokens": s.prompt_tokens,
        "response_tokens": s.response_tokens, "attached_files_count": s.attached_files_count,
        "wasted_files": list(s.wasted_files), "duration_sec": s.duration_sec, "succeeded": s.succeeded,
    }


def _deser_stats(raw: Any) -> RoundStats:
    d = _as_dict(raw, "round_stats")
    return RoundStats(
        round_number=_as_int(d.get("round_number"), "round_number", 1),
        prompt_tokens=_as_int(d.get("prompt_tokens"), "prompt_tokens"),
        response_tokens=_as_int(d.get("response_tokens"), "response_tokens"),
        attached_files_count=_as_int(d.get("attached_files_count"), "attached_files_count"),
        wasted_files=_as_str_tuple(d.get("wasted_files"), "wasted_files"),
        duration_sec=_as_float(d.get("duration_sec"), "duration_sec"),
        succeeded=_as_bool(d.get("succeeded"), "succeeded", True),
    )


def _ser_improvement(p: ImprovementProposal) -> dict[str, Any]:
    return {
        "proposal_id": p.proposal_id, "title": p.title, "description": p.description,
        "category": p.category.value, "files": list(p.files), "accepted": p.accepted,
    }


def _deser_improvement(raw: Any) -> ImprovementProposal:
    d = _as_dict(raw, "improvement")
    return ImprovementProposal(
        proposal_id=_as_str(d.get("proposal_id"), "proposal_id"), title=_as_str(d.get("title"), "title"),
        description=_as_str(d.get("description"), "description"),
        category=ImprovementCategory(_as_str(d.get("category"), "category", ImprovementCategory.TECHNICAL.value)),
        files=_as_str_tuple(d.get("files"), "files"), accepted=_as_bool(d.get("accepted"), "accepted"),
    )


def _ser_questionnaire(q: Questionnaire | None) -> dict[str, Any] | None:
    if q is None:
        return None
    return {
        "questionnaire_id": q.questionnaire_id, "title": q.title,
        "questions": [
            {
                "question_id": item.question_id, "prompt": item.prompt,
                "question_type": item.question_type.value, "required": item.required,
                "options": [{"option_id": o.option_id, "label": o.label, "description": o.description} for o in item.options],
            }
            for item in q.questions
        ],
    }


def _deser_option(raw: Any) -> QuestionOption:
    od = _as_dict(raw, "option")
    return QuestionOption(
        option_id=_as_str(od.get("option_id"), "option_id"),
        label=_as_str(od.get("label"), "label"),
        description=_as_str(od.get("description"), "description"),
    )


def _deser_questionnaire(raw: Any) -> Questionnaire | None:
    if raw is None:
        return None
    d = _as_dict(raw, "questionnaire")
    questions: list[QuestionItem] = []
    for raw_q in _as_list(d.get("questions"), "questions"):
        qd = _as_dict(raw_q, "question")
        options = tuple(_deser_option(o) for o in _as_list(qd.get("options"), "options"))
        questions.append(QuestionItem(
            question_id=_as_str(qd.get("question_id"), "question_id"), prompt=_as_str(qd.get("prompt"), "prompt"),
            question_type=QuestionType(_as_str(qd.get("question_type"), "question_type", QuestionType.SINGLE_CHOICE.value)),
            options=options, required=_as_bool(qd.get("required"), "required", True),
        ))
    return Questionnaire(
        questionnaire_id=_as_str(d.get("questionnaire_id"), "questionnaire_id"),
        title=_as_str(d.get("title"), "title"), questions=tuple(questions),
    )


def _ser_verify(v: TestResult | None) -> dict[str, Any] | None:
    if v is None:
        return None
    return {
        "command": v.command, "passed": v.passed, "exit_code": v.exit_code,
        "duration_sec": v.duration_sec, "stdout": v.stdout,
        "stderr": v.stderr, "failed_tests": list(v.failed_tests),
    }


def _deser_verify(raw: Any) -> TestResult | None:
    if raw is None:
        return None
    d = _as_dict(raw, "last_verify")
    return TestResult(
        command=_as_str(d.get("command"), "command"), passed=_as_bool(d.get("passed"), "passed"),
        exit_code=_as_int(d.get("exit_code"), "exit_code"), duration_sec=_as_float(d.get("duration_sec"), "duration_sec"),
        stdout=_as_str(d.get("stdout"), "stdout"), stderr=_as_str(d.get("stderr"), "stderr"),
        failed_tests=_as_str_tuple(d.get("failed_tests"), "failed_tests"),
    )


def _serialize_state(state: WipState) -> dict[str, Any]:
    return {
        "schema_version": state.schema_version,
        "tasks": [_ser_task(t) for t in state.tasks],
        "round_stats": [_ser_stats(s) for s in state.round_stats],
        "improvements": [_ser_improvement(p) for p in state.improvements],
        "rejected_proposals": [_ser_improvement(p) for p in state.rejected_proposals],
        "questionnaire": _ser_questionnaire(state.questionnaire),
        "answers": [{"question_id": a.question_id, "values": list(a.values)} for a in state.answers],
        "last_verify": _ser_verify(state.last_verify),
    }


def _deserialize_state(raw: dict[str, Any]) -> WipState:
    answers = tuple(
        QuestionAnswer(
            question_id=_as_str(_as_dict(a, "answer").get("question_id"), "question_id"),
            values=_as_str_tuple(_as_dict(a, "answer").get("values"), "values"),
        )
        for a in _as_list(raw.get("answers"), "answers")
    )
    return WipState(
        tasks=tuple(_deser_task(t) for t in _as_list(raw.get("tasks"), "tasks")),
        round_stats=tuple(_deser_stats(s) for s in _as_list(raw.get("round_stats"), "round_stats")),
        improvements=tuple(_deser_improvement(p) for p in _as_list(raw.get("improvements"), "improvements")),
        rejected_proposals=tuple(_deser_improvement(p) for p in _as_list(raw.get("rejected_proposals"), "rejected_proposals")),
        questionnaire=_deser_questionnaire(raw.get("questionnaire")),
        answers=answers, last_verify=_deser_verify(raw.get("last_verify")),
        schema_version=_as_int(raw.get("schema_version"), "schema_version", SCHEMA_VERSION),
    )


@dataclass(frozen=True, slots=True)
class WipRepository:
    """Repozitár pre atomické ukladanie a načítanie .codeup/wip.json."""

    project_root: Path
    wip_rel_path: str = field(default=WIP_TASKS_PATH)

    @property
    def wip_path(self) -> Path:
        """Úplná cesta k súboru wip.json."""
        return self.project_root / self.wip_rel_path

    def load(self) -> Result[WipState]:
        """Načíta a deserializuje stav wip.json do typovaného WipState."""
        raw_res = read_json_object(self.wip_path)
        if raw_res.is_fail:
            return Result.fail(raw_res.error or "Chyba čítania wip.json", error_code=raw_res.error_code or "IO_ERROR")
        try:
            return Result.ok(_deserialize_state(raw_res.unwrap()))
        except ValueError as exc:
            return Result.fail(f"Neplatný obsah wip.json: {exc}", error_code="WIP_ERROR")

    def save(self, state: WipState) -> Result[Path]:
        """Atomicky uloží typovaný WipState do .codeup/wip.json."""
        return atomic_write_json(self.wip_path, _serialize_state(state))
