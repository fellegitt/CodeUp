from __future__ import annotations
#FP: [V3|svc:C] | Kompiluje .codeup/wip.txt (EN hlavičky, SK obsah, STAGNATION_LOCK) a vykonáva deterministickú kompakciu nad 30k tokenov.
#FD: id=svc.wip_compiler | triggers=compile_wip_txt,compact_wip_engine_state | inputs=WipEngineState,max_tokens | outputs=str,WipCompactionRecord

from dataclasses import replace

from src.domain.constants import STAGNATION_LOCK_MARKER, WIP_MAX_TOKENS
from src.domain.enums import WipTaskStatus
from src.domain.models_wip import (
    PendingRepair,
    WipCompactionRecord,
    WipEngineState,
    WipEngineTask,
    WipFileNote,
)
from src.utils.token_utils import estimate_tokens, truncate_head_tail


def _sort_open_tasks(tasks: tuple[WipEngineTask, ...]) -> list[WipEngineTask]:
    return sorted(
        (task for task in tasks if task.status != WipTaskStatus.DONE),
        key=lambda task: (-task.priority, task.id),
    )


def _format_task_line(task: WipEngineTask) -> str:
    parent_info = f" parent={task.parent}" if task.parent else ""
    files_info = f" files={','.join(task.files)}" if task.files else ""
    criteria_info = f" | kritérium: {task.done_criteria}" if task.done_criteria else ""
    note_info = f" | poznámka: {task.note}" if task.note else ""
    return (
        f"- [{task.status.value}] {task.id} (P{task.priority}{parent_info}): "
        f"{task.title}{criteria_info}{files_info}{note_info}"
    )


def _format_session_section(state: WipEngineState) -> list[str]:
    verify_status = (
        "bez behu testov"
        if state.last_verify_exit_code is None
        else f"exit_code={state.last_verify_exit_code}"
    )
    lines = [
        "## SESSION",
        f"- active_session: {state.active_session or 'none'}",
        f"- current_round: {state.current_round}",
        f"- applied_rounds: {len(state.applied_rounds)}",
        f"- stagnation_rounds: {state.stagnation_rounds}",
        f"- consecutive_need_files_rounds: {state.consecutive_need_files_rounds}",
        f"- last_verify: {verify_status}",
    ]
    if state.last_verify_command:
        lines.append(f"- last_verify_command: {state.last_verify_command}")
    repair_err = state.pending_repair.error_message.strip() if state.pending_repair is not None else ""
    if state.last_verify_error and state.last_verify_error.strip() != repair_err:
        lines.append(f"- last_verify_error: {state.last_verify_error}")
    elif state.last_verify_error and state.pending_repair is not None:
        lines.append("- last_verify_error: see ## PRIORITY_REPAIR")
    if state.last_summary:
        lines.append(f"- last_summary: {state.last_summary}")
    return lines


def _format_stagnation_banner(state: WipEngineState) -> list[str]:
    open_tasks = _sort_open_tasks(state.tasks)
    top_task = f"{open_tasks[0].id} ({open_tasks[0].title})" if open_tasks else "žiadna otvorená úloha"
    return [
        f"## {STAGNATION_LOCK_MARKER}",
        f"POZOR: Zistená stagnácia ({state.stagnation_rounds} kolá so zmenami bez postupu).",
        f"Povinná akcia: dokončiť alebo rozdeliť prioritnú úlohu č. 1: {top_task}.",
        "Zákaz nesúvisiacej práce a refaktoringu mimo prioritnej úlohy.",
        "",
    ]


def _format_questions_section(state: WipEngineState) -> list[str]:
    lines = ["## QUESTIONS"]
    if not state.questions:
        lines.append("- Žiadne otázky.")
        return lines
    for question in state.questions:
        marker = "vyriešená" if question.resolved else "otvorená"
        opts = f" | možnosti: {', '.join(question.options)}" if question.options else ""
        ans = f" | odpoveď: {question.answer}" if question.answer else ""
        lines.append(f"- [{marker}] {question.question_id} ({question.question_type.value}): {question.prompt}{opts}{ans}")
    return lines


def _format_ideas_section(state: WipEngineState) -> list[str]:
    lines = ["## IDEAS"]
    if not state.ideas:
        lines.append("- Žiadne nápady.")
        return lines
    for idea in state.ideas:
        lines.append(f"- [{idea.category.value}|{idea.status}] {idea.idea_id}: {idea.title} — {idea.description}")
    return lines


def _format_priority_repair_banner(repair: PendingRepair) -> list[str]:
    files = ", ".join(repair.affected_files) if repair.affected_files else "nezistené"
    message = truncate_head_tail(repair.error_message.strip(), max_chars=2000)
    return [
        "## PRIORITY_REPAIR",
        "POZOR: Aktívna prioritná oprava s absolútnou prednosťou pred všetkými ostatnými WIP úlohami.",
        "Povinná akcia: vyrieš túto opravu PRED akoukoľvek inou úlohou z ## OPEN_TASKS.",
        f"- error_code: {repair.error_code}",
        f"- error_hash: {repair.error_hash}",
        f"- attempt_count: {repair.attempt_count}",
        f"- affected_files: {files}",
        f"- error_message: {message}",
        "",
    ]


def compile_wip_txt(state: WipEngineState) -> str:
    lines: list[str] = []
    if state.pending_repair is not None:
        lines.extend(_format_priority_repair_banner(state.pending_repair))
    if state.is_stagnation_locked:
        lines.extend(_format_stagnation_banner(state))
    lines.extend(_format_session_section(state))
    lines.append("")

    open_tasks = _sort_open_tasks(state.tasks)
    lines.append("## OPEN_TASKS")
    lines.extend([_format_task_line(task) for task in open_tasks] or ["- Žiadne otvorené úlohy."])

    done_tasks = [task for task in state.tasks if task.status == WipTaskStatus.DONE]
    if done_tasks:
        lines.extend(["", "## COMPLETED_TASKS"])
        lines.extend(f"- [done] {task.id}: {task.title}" for task in done_tasks)
    if state.file_notes:
        lines.extend(["", "## FILE_NOTES"])
        lines.extend(f"- {note.path}: {note.note}" for note in state.file_notes)
    if state.lessons:
        lines.extend(["", "## LESSONS"])
        lines.extend(f"- {lesson}" for lesson in state.lessons)
    if state.questions:
        lines.append("")
        lines.extend(_format_questions_section(state))
    if state.ideas:
        lines.append("")
        lines.extend(_format_ideas_section(state))
    return "\n".join(lines).strip() + "\n"


def _filter_open_file_notes(
    notes: tuple[WipFileNote, ...],
    open_files: set[str],
    keep_extra: int,
) -> tuple[WipFileNote, ...]:
    required = [note for note in notes if note.path in open_files]
    optional = [note for note in notes if note.path not in open_files]
    kept_optional = optional[-keep_extra:] if keep_extra > 0 else []
    return tuple(required + kept_optional)


def _compact_step_notes(
    state: WipEngineState,
    open_files: set[str],
) -> tuple[WipEngineState, int]:
    kept = _filter_open_file_notes(state.file_notes, open_files, keep_extra=5)
    removed = len(state.file_notes) - len(kept)
    if removed <= 0:
        return state, 0
    return replace(state, file_notes=kept), removed


def _trim_lessons(state: WipEngineState, keep_count: int) -> tuple[WipEngineState, int]:
    deduped = tuple(dict.fromkeys(item.strip() for item in state.lessons if item.strip()))
    kept = deduped[-keep_count:] if keep_count > 0 else ()
    removed = len(state.lessons) - len(kept)
    return replace(state, lessons=kept), max(0, removed)


def compact_wip_engine_state(
    state: WipEngineState,
    max_tokens: int = WIP_MAX_TOKENS,
) -> tuple[WipEngineState, WipCompactionRecord | None]:
    # FUNCTION-EXCEPTION: deterministic_compaction
    if max_tokens < 1:
        raise ValueError("max_tokens musí byť kladné číslo.")
    tokens_before = estimate_tokens(compile_wip_txt(state))
    if tokens_before <= max_tokens:
        return state, None

    current = state
    done_tasks = [task for task in current.tasks if task.status == WipTaskStatus.DONE]
    open_tasks = [task for task in current.tasks if task.status != WipTaskStatus.DONE]
    open_files = {path for task in open_tasks for path in task.files}

    archived_task_ids = tuple(task.id for task in done_tasks)
    current = replace(current, tasks=tuple(open_tasks))

    archived_ideas = 0
    if estimate_tokens(compile_wip_txt(current)) > max_tokens:
        pending_ideas = tuple(idea for idea in current.ideas if idea.status == "pending")
        archived_ideas = len(current.ideas) - len(pending_ideas)
        current = replace(current, ideas=pending_ideas)

    archived_notes = 0
    if estimate_tokens(compile_wip_txt(current)) > max_tokens:
        current, archived_notes = _compact_step_notes(current, open_files)

    archived_lessons = 0
    if estimate_tokens(compile_wip_txt(current)) > max_tokens:
        current, archived_lessons = _trim_lessons(current, keep_count=20)

    if estimate_tokens(compile_wip_txt(current)) > max_tokens:
        compact_err = truncate_head_tail(current.last_verify_error, max_chars=800)
        compact_summary = truncate_head_tail(current.last_summary, max_chars=600)
        extra_notes = max(0, len(current.file_notes) - len([n for n in current.file_notes if n.path in open_files]))
        if extra_notes > 0:
            trimmed = _filter_open_file_notes(current.file_notes, open_files, keep_extra=0)
            archived_notes += len(current.file_notes) - len(trimmed)
            current = replace(current, file_notes=trimmed)
        current = replace(current, last_verify_error=compact_err, last_summary=compact_summary)

    tokens_after = estimate_tokens(compile_wip_txt(current))
    record = WipCompactionRecord(
        event_type="wip_compaction",
        session=current.active_session,
        round_number=current.current_round,
        tokens_before=tokens_before,
        tokens_after=tokens_after,
        archived_done_tasks=len(archived_task_ids),
        archived_file_notes=archived_notes,
        archived_lessons=archived_lessons,
        archived_ideas=archived_ideas,
        archived_task_ids=archived_task_ids,
    )
    return current, record
