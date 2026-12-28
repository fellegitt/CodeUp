from __future__ import annotations
#FP: [V3|repo:C] | Atomická perzistencia a typová deserializácia stavu .codeup/wip.json.

from dataclasses import dataclass, field
import os
from pathlib import Path
import tempfile
from typing import Any

from src.domain.constants import SCHEMA_VERSION, WIP_STATE_PATH, WIP_TASKS_PATH, WIP_TXT_PATH
from src.domain.enums import (
    DeltaQuestionType,
    IdeaCategory,
    ImprovementCategory,
    QuestionType,
    WipStatus,
    WipTaskStatus,
)
from src.domain.models_patch import TestResult
from src.domain.models_wip import (
    ImprovementProposal,
    PendingRepair,
    QuestionAnswerInput,
    QuestionItem,
    Questionnaire,
    QuestionnaireSubmission,
    QuestionOption,
    RoundStats,
    StoredQuestionAnswer,
    WipEngineState,
    WipEngineTask,
    WipFileNote,
    WipIdea,
    WipQuestion,
    WipState,
    WipTask,
)
from src.domain.result import Result
from src.repositories.fs_atomic import atomic_write_json, read_json_object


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
    val = default if raw is None else raw
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f"Položka '{label}' musí byť celé číslo.")
    return val


def _as_float(raw: Any, label: str, default: float = 0.0) -> float:
    val = default if raw is None else raw
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"Položka '{label}' musí byť číslo.")
    return float(val)


def _as_bool(raw: Any, label: str, default: bool = False) -> bool:
    val = default if raw is None else raw
    if not isinstance(val, bool):
        raise ValueError(f"Položka '{label}' musí byť bool.")
    return val


def _as_str(raw: Any, label: str, default: str = "") -> str:
    val = default if raw is None else raw
    if not isinstance(val, str):
        raise ValueError(f"Položka '{label}' musí byť reťazec.")
    return val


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
        depends_on=_as_str_tuple(d.get("depends_on"), "depends_on"), last_error=_as_str(d.get("last_error"), "last_error"),
    )


def _ser_stats(s: RoundStats) -> dict[str, Any]:
    return {
        "round_number": s.round_number,
        "prompt_tokens": s.prompt_tokens,
        "response_tokens": s.response_tokens,
        "attached_files_count": s.attached_files_count,
        "wasted_files": list(s.wasted_files),
        "duration_sec": s.duration_sec,
        "succeeded": s.succeeded,
        "done_count": s.done_count,
        "failed_count": s.failed_count,
        "added_count": s.added_count,
        "auto_tech_count": s.auto_tech_count,
        "active_count": s.active_count,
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
        done_count=_as_int(d.get("done_count"), "done_count"),
        failed_count=_as_int(d.get("failed_count"), "failed_count"),
        added_count=_as_int(d.get("added_count"), "added_count"),
        auto_tech_count=_as_int(d.get("auto_tech_count"), "auto_tech_count"),
        active_count=_as_int(d.get("active_count"), "active_count"),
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
                "question_id": item.question_id, "prompt": item.prompt, "question_type": item.question_type.value,
                "required": item.required,
                "options": [{"option_id": o.option_id, "label": o.label, "description": o.description} for o in item.options],
            }
            for item in q.questions
        ],
    }


def _deser_questionnaire(raw: Any) -> Questionnaire | None:
    if raw is None:
        return None
    d = _as_dict(raw, "questionnaire")
    questions: list[QuestionItem] = []
    for raw_q in _as_list(d.get("questions"), "questions"):
        qd = _as_dict(raw_q, "question")
        opts = tuple(
            QuestionOption(
                option_id=_as_str(_as_dict(o, "option").get("option_id"), "option_id"),
                label=_as_str(_as_dict(o, "option").get("label"), "label"),
                description=_as_str(_as_dict(o, "option").get("description"), "description"),
            )
            for o in _as_list(qd.get("options"), "options")
        )
        questions.append(QuestionItem(
            question_id=_as_str(qd.get("question_id"), "question_id"), prompt=_as_str(qd.get("prompt"), "prompt"),
            question_type=QuestionType(_as_str(qd.get("question_type"), "question_type", QuestionType.SINGLE_CHOICE.value)),
            options=opts, required=_as_bool(qd.get("required"), "required", True),
        ))
    return Questionnaire(
        questionnaire_id=_as_str(d.get("questionnaire_id"), "questionnaire_id"),
        title=_as_str(d.get("title"), "title"), questions=tuple(questions),
    )


def _ser_verify(v: TestResult | None) -> dict[str, Any] | None:
    if v is None:
        return None
    return {
        "command": v.command, "passed": v.passed, "exit_code": v.exit_code, "duration_sec": v.duration_sec,
        "stdout": v.stdout, "stderr": v.stderr, "failed_tests": list(v.failed_tests),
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


def _ser_submission(s: QuestionnaireSubmission) -> dict[str, Any]:
    return {
        "questionnaire_id": s.questionnaire_id,
        "global_comment": s.global_comment,
        "answers": [
            {
                "question_id": a.question_id,
                "selected_option_ids": list(a.selected_option_ids),
                "yes_no_value": a.yes_no_value,
                "comment": a.comment,
            }
            for a in s.answers
        ],
    }


def _deser_submission(raw: Any) -> QuestionnaireSubmission:
    d = _as_dict(raw, "questionnaire_submission")
    ans_list: list[QuestionAnswerInput] = []
    for item in _as_list(d.get("answers"), "answers"):
        ad = _as_dict(item, "answer_input")
        yn = ad.get("yes_no_value")
        if yn is not None and not isinstance(yn, bool):
            raise ValueError("Položka 'yes_no_value' musí byť bool alebo None.")
        ans_list.append(
            QuestionAnswerInput(
                question_id=_as_str(ad.get("question_id"), "question_id"),
                selected_option_ids=_as_str_tuple(ad.get("selected_option_ids"), "selected_option_ids"),
                yes_no_value=yn,
                comment=_as_str(ad.get("comment"), "comment"),
            )
        )
    return QuestionnaireSubmission(
        questionnaire_id=_as_str(d.get("questionnaire_id"), "questionnaire_id"),
        answers=tuple(ans_list),
        global_comment=_as_str(d.get("global_comment"), "global_comment"),
    )


def serialize_wip_state(state: WipState) -> dict[str, Any]:
    """Serializuje zjednotený WipState do JSON-kompatibilného slovníka."""
    return {
        "schema_version": state.schema_version,
        "round_number": state.round_number,
        "tasks": [_ser_task(t) for t in state.tasks],
        "round_stats": [_ser_stats(s) for s in state.round_stats],
        "improvements": [_ser_improvement(p) for p in state.improvements],
        "rejected_proposals": [_ser_improvement(p) for p in state.rejected_proposals],
        "questionnaire": _ser_questionnaire(state.questionnaire),
        "answers": [{"question_id": a.question_id, "values": list(a.values)} for a in state.answers],
        "questionnaire_submissions": [_ser_submission(s) for s in state.questionnaire_submissions],
        "last_verify": _ser_verify(state.last_verify),
    }


def deserialize_wip_state(raw: dict[str, Any]) -> WipState:
    """Deserializuje JSON objekt do zjednoteného WipState."""
    answers = tuple(
        StoredQuestionAnswer(
            question_id=_as_str(_as_dict(a, "answer").get("question_id"), "question_id"),
            values=_as_str_tuple(_as_dict(a, "answer").get("values"), "values"),
        )
        for a in _as_list(raw.get("answers"), "answers")
    )
    subs = tuple(
        _deser_submission(s)
        for s in _as_list(raw.get("questionnaire_submissions"), "questionnaire_submissions")
    )
    return WipState(
        tasks=tuple(_deser_task(t) for t in _as_list(raw.get("tasks"), "tasks")),
        round_stats=tuple(_deser_stats(s) for s in _as_list(raw.get("round_stats"), "round_stats")),
        improvements=tuple(_deser_improvement(p) for p in _as_list(raw.get("improvements"), "improvements")),
        rejected_proposals=tuple(_deser_improvement(p) for p in _as_list(raw.get("rejected_proposals"), "rejected_proposals")),
        questionnaire=_deser_questionnaire(raw.get("questionnaire")),
        answers=answers,
        last_verify=_deser_verify(raw.get("last_verify")),
        round_number=_as_int(raw.get("round_number"), "round_number", 1),
        questionnaire_submissions=subs,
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
            return Result.fail(raw_res.error or "Chyba čítania wip.json", raw_res.error_code or "IO_ERROR")
        try:
            return Result.ok(deserialize_wip_state(raw_res.unwrap()))
        except ValueError as exc:
            return Result.fail(f"Neplatný obsah wip.json: {exc}", error_code="WIP_ERROR")

    def save(self, state: WipState) -> Result[Path]:
        """Atomicky uloží typovaný WipState do .codeup/wip.json."""
        return atomic_write_json(self.wip_path, serialize_wip_state(state))


def _ser_engine_task(task: WipEngineTask) -> dict[str, Any]:
    return {
        "id": task.id,
        "parent": task.parent,
        "title": task.title,
        "status": task.status.value,
        "done_criteria": task.done_criteria,
        "files": list(task.files),
        "note": task.note,
        "priority": task.priority,
    }


def _deser_engine_task(raw: Any) -> WipEngineTask:
    d = _as_dict(raw, "engine_task")
    return WipEngineTask(
        id=_as_str(d.get("id"), "id"),
        parent=_as_str(d.get("parent"), "parent"),
        title=_as_str(d.get("title"), "title"),
        status=WipTaskStatus(_as_str(d.get("status"), "status", WipTaskStatus.PENDING.value)),
        done_criteria=_as_str(d.get("done_criteria"), "done_criteria"),
        files=_as_str_tuple(d.get("files"), "files"),
        note=_as_str(d.get("note"), "note"),
        priority=_as_int(d.get("priority"), "priority", 1),
    )


def _ser_question(question: WipQuestion) -> dict[str, Any]:
    return {
        "question_id": question.question_id,
        "prompt": question.prompt,
        "question_type": question.question_type.value,
        "options": list(question.options),
        "answer": question.answer,
        "resolved": question.resolved,
    }


def _deser_question(raw: Any) -> WipQuestion:
    d = _as_dict(raw, "question")
    return WipQuestion(
        question_id=_as_str(d.get("question_id"), "question_id"),
        prompt=_as_str(d.get("prompt"), "prompt"),
        question_type=DeltaQuestionType(_as_str(d.get("question_type"), "question_type", DeltaQuestionType.SINGLE.value)),
        options=_as_str_tuple(d.get("options"), "options"),
        answer=_as_str(d.get("answer"), "answer"),
        resolved=_as_bool(d.get("resolved"), "resolved", False),
    )


def _ser_idea(idea: WipIdea) -> dict[str, Any]:
    return {
        "idea_id": idea.idea_id,
        "title": idea.title,
        "description": idea.description,
        "category": idea.category.value,
        "status": idea.status,
    }


def _deser_idea(raw: Any) -> WipIdea:
    d = _as_dict(raw, "idea")
    return WipIdea(
        idea_id=_as_str(d.get("idea_id"), "idea_id"),
        title=_as_str(d.get("title"), "title"),
        description=_as_str(d.get("description"), "description"),
        category=IdeaCategory(_as_str(d.get("category"), "category", IdeaCategory.INE.value)),
        status=_as_str(d.get("status"), "status", "pending"),
    )


def _ser_pending_repair(repair: PendingRepair | None) -> dict[str, Any] | None:
    if repair is None:
        return None
    return {
        "error_code": repair.error_code,
        "error_message": repair.error_message,
        "affected_files": list(repair.affected_files),
        "error_hash": repair.error_hash,
        "attempt_count": repair.attempt_count,
    }


def _deser_pending_repair(raw: Any) -> PendingRepair | None:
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
        "tasks": [_ser_engine_task(task) for task in state.tasks],
        "file_notes": [{"path": note.path, "note": note.note} for note in state.file_notes],
        "lessons": list(state.lessons),
        "questions": [_ser_question(question) for question in state.questions],
        "ideas": [_ser_idea(idea) for idea in state.ideas],
        "last_summary": state.last_summary,
        "last_verify_exit_code": state.last_verify_exit_code,
        "last_verify_command": state.last_verify_command,
        "last_verify_error": state.last_verify_error,
        "pending_repair": _ser_pending_repair(state.pending_repair),
    }


def deserialize_wip_engine_state(raw: dict[str, Any]) -> WipEngineState:
    exit_code_raw = raw.get("last_verify_exit_code")
    if exit_code_raw is not None and (isinstance(exit_code_raw, bool) or not isinstance(exit_code_raw, int)):
        raise ValueError("Položka 'last_verify_exit_code' musí byť celé číslo alebo None.")
    file_notes = tuple(
        WipFileNote(
            path=_as_str(_as_dict(item, "file_note").get("path"), "path"),
            note=_as_str(_as_dict(item, "file_note").get("note"), "note"),
        )
        for item in _as_list(raw.get("file_notes"), "file_notes")
    )
    return WipEngineState(
        active_session=_as_str(raw.get("active_session"), "active_session"),
        current_round=_as_int(raw.get("current_round"), "current_round", 1),
        applied_rounds=_as_str_tuple(raw.get("applied_rounds"), "applied_rounds"),
        stagnation_rounds=_as_int(raw.get("stagnation_rounds"), "stagnation_rounds", 0),
        consecutive_need_files_rounds=_as_int(
            raw.get("consecutive_need_files_rounds"), "consecutive_need_files_rounds", 0
        ),
        tasks=tuple(_deser_engine_task(task) for task in _as_list(raw.get("tasks"), "tasks")),
        file_notes=file_notes,
        lessons=_as_str_tuple(raw.get("lessons"), "lessons"),
        questions=tuple(_deser_question(q) for q in _as_list(raw.get("questions"), "questions")),
        ideas=tuple(_deser_idea(idea) for idea in _as_list(raw.get("ideas"), "ideas")),
        last_summary=_as_str(raw.get("last_summary"), "last_summary"),
        last_verify_exit_code=exit_code_raw,
        last_verify_command=_as_str(raw.get("last_verify_command"), "last_verify_command"),
        last_verify_error=_as_str(raw.get("last_verify_error"), "last_verify_error"),
        pending_repair=_deser_pending_repair(raw.get("pending_repair")),
        schema_version=_as_int(raw.get("schema_version"), "schema_version", SCHEMA_VERSION),
    )


def _atomic_write_utf8_text(path: Path, content: str) -> Result[Path]:
    tmp_path: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
        tmp_path = Path(tmp_name)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        return Result.ok(path)
    except OSError as exc:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        return Result.fail(f"Nepodarilo sa atomicky zapísať {path.name}: {exc}", error_code="IO_ERROR")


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
        try:
            return Result.ok(self.txt_path.read_text(encoding="utf-8"))
        except OSError as exc:
            return Result.fail(f"Nepodarilo sa načítať wip.txt: {exc}", error_code="IO_ERROR")

    def save_wip_txt(self, content: str) -> Result[Path]:
        return _atomic_write_utf8_text(self.txt_path, content)
