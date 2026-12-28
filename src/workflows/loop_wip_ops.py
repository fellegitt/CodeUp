from __future__ import annotations
#FP: [V3|wf:C] | Čisté pomocné operácie pre správu WIP úloh a rozhodnutí TurnReviewDialog v LoopWorkflow.

from collections.abc import Sequence
from dataclasses import replace

from src.domain.enums import WipTaskStatus
from src.domain.models_wip import (
    HIGH_PRIORITY,
    NORMAL_PRIORITY,
    ReviewIdeaDecision,
    ReviewQuestionAnswer,
    WipEngineState,
    WipEngineTask,
    WipFileNote,
    WipIdea,
    WipQuestion,
)
from src.domain.result import Result
from src.services.wip_state_engine import manually_close_awaiting_test


def add_task_to_state(state: WipEngineState, title: str, done_criteria: str = "", note: str = "", priority: bool = False) -> Result[WipEngineState]:
    clean = title.strip()
    if not clean:
        return Result.fail("Názov WIP úlohy nesmie byť prázdny.", error_code="INVALID_TITLE")
    existing = {t.id for t in state.tasks}
    idx = len(state.tasks) + 1
    while f"T{idx}" in existing:
        idx += 1
    task = WipEngineTask(
        id=f"T{idx}", title=clean, status=WipTaskStatus.PENDING,
        done_criteria=done_criteria.strip(), note=note.strip(),
        priority=HIGH_PRIORITY if priority else NORMAL_PRIORITY,
    )
    return Result.ok(replace(state, tasks=(*state.tasks, task)))


def update_task_in_state(
    state: WipEngineState, task_id: str, title: str, done_criteria: str = "", note: str = "", priority: bool = False,
) -> Result[WipEngineState]:
    clean = title.strip()
    if not clean:
        return Result.fail("Názov WIP úlohy nesmie byť prázdny.", error_code="INVALID_TITLE")
    if not any(t.id == task_id for t in state.tasks):
        return Result.fail(f"Úloha '{task_id}' nebola nájdená.", error_code="TASK_NOT_FOUND")
    updated = tuple(
        replace(
            t, title=clean, done_criteria=done_criteria.strip(), note=note.strip(),
            priority=HIGH_PRIORITY if priority else NORMAL_PRIORITY,
        ) if t.id == task_id else t
        for t in state.tasks
    )
    return Result.ok(replace(state, tasks=updated))


def toggle_task_priority_in_state(state: WipEngineState, task_id: str) -> Result[WipEngineState]:
    if not any(t.id == task_id for t in state.tasks):
        return Result.fail(f"Úloha '{task_id}' nebola nájdená.", error_code="TASK_NOT_FOUND")
    updated = tuple(
        replace(t, priority=NORMAL_PRIORITY if t.priority > NORMAL_PRIORITY else HIGH_PRIORITY) if t.id == task_id else t
        for t in state.tasks
    )
    return Result.ok(replace(state, tasks=updated))


def delete_task_from_state(state: WipEngineState, task_id: str) -> Result[WipEngineState]:
    remaining = tuple(t for t in state.tasks if t.id != task_id)
    if len(remaining) == len(state.tasks):
        return Result.fail(f"Úloha '{task_id}' nebola nájdená.", error_code="TASK_NOT_FOUND")
    return Result.ok(replace(state, tasks=remaining))


def clear_done_tasks_from_state(state: WipEngineState) -> Result[WipEngineState]:
    """Odstráni z WIP všetky úplne dokončené úlohy (stav done)."""
    remaining = tuple(t for t in state.tasks if t.status != WipTaskStatus.DONE)
    return Result.ok(replace(state, tasks=remaining))


def ensure_active_wip_task(
    state: WipEngineState,
    user_prompt: str,
    selected_files: Sequence[str],
    max_title_len: int = 90,
) -> WipEngineState:
    """Pridá alebo aktualizuje aktívnu WIP úlohu (in_progress) hneď pri spustení promptu."""
    first_line = next((line.strip() for line in user_prompt.splitlines() if line.strip()), "")
    if not first_line:
        return state
    title = first_line if len(first_line) <= max_title_len else first_line[: max_title_len - 1].rstrip() + "…"
    norm_files = tuple(dict.fromkeys(p.strip().replace("\\", "/") for p in selected_files if p.strip()))
    round_note = f"Spustené kolo {max(1, state.current_round)}"
    existing = next((t for t in state.tasks if t.status != WipTaskStatus.DONE and t.title.strip().lower() == title.lower()), None)
    if existing is not None:
        merged_files = tuple(dict.fromkeys((*existing.files, *norm_files)))
        updated_tasks = tuple(
            replace(t, status=WipTaskStatus.IN_PROGRESS, files=merged_files, note=round_note) if t.id == existing.id else t
            for t in state.tasks
        )
        return replace(state, tasks=updated_tasks)
    seen_ids = {t.id for t in state.tasks}
    idx = len(state.tasks) + 1
    while f"T{idx}" in seen_ids:
        idx += 1
    new_task = WipEngineTask(
        id=f"T{idx}", title=title, status=WipTaskStatus.IN_PROGRESS,
        priority=HIGH_PRIORITY, done_criteria="Úspešná aplikácia zmien a prechod testov.",
        files=norm_files, note=round_note,
    )
    return replace(state, tasks=(*state.tasks, new_task))


def close_awaiting_task_in_state(state: WipEngineState, task_id: str) -> Result[WipEngineState]:
    return manually_close_awaiting_test(state, task_id)


def apply_turn_review_to_state(
    state: WipEngineState,
    answers: Sequence[ReviewQuestionAnswer],
    idea_decisions: Sequence[ReviewIdeaDecision],
) -> WipEngineState:
    ans_map = {a.question_id: (a.values, a.comment.strip()) for a in answers}
    updated_qs: list[WipQuestion] = []
    for q in state.questions:
        if q.question_id not in ans_map:
            updated_qs.append(q)
            continue
        vals, cmt = ans_map[q.question_id]
        text = " | ".join(p for p in (", ".join(vals) if vals else "", cmt) if p)
        updated_qs.append(replace(q, answer=text, resolved=True) if text else q)
    dec_map = {d.idea_id: (d.action, d.reason.strip()) for d in idea_decisions}
    updated_ideas, extra_tasks, seen_ids = [], list(state.tasks), {t.id for t in state.tasks}
    for idea in state.ideas:
        if idea.idea_id not in dec_map:
            updated_ideas.append(idea)
            continue
        act, reason = dec_map[idea.idea_id]
        if act == "reject":
            desc = f"{idea.description} (Zamietnuté: {reason})" if reason else idea.description
            updated_ideas.append(replace(idea, status="rejected", description=desc))
        elif act in ("approve", "priority"):
            updated_ideas.append(replace(idea, status="approved"))
            tid, suffix = f"idea-{idea.idea_id}", 2
            while tid in seen_ids:
                tid, suffix = f"idea-{idea.idea_id}-{suffix}", suffix + 1
            seen_ids.add(tid)
            extra_tasks.append(WipEngineTask(
                id=tid, title=idea.title, status=WipTaskStatus.PENDING,
                done_criteria=reason or idea.description,
                priority=HIGH_PRIORITY if act == "priority" else NORMAL_PRIORITY,
            ))
        else:
            updated_ideas.append(idea)
    return replace(state, tasks=tuple(extra_tasks), questions=tuple(updated_qs), ideas=tuple(updated_ideas))


def extract_delta_wip_items(delta: object) -> tuple[tuple[WipFileNote, ...], tuple[WipQuestion, ...], tuple[WipIdea, ...]]:
    notes = tuple(WipFileNote(path=n.path, note=n.note) for n in delta.file_notes)  # type: ignore[attr-defined]
    qs = tuple(WipQuestion(q.id, q.question, q.question_type, q.options) for q in delta.questions)  # type: ignore[attr-defined]
    ideas = tuple(WipIdea(f"idea-{delta.round}-{i}", it.title, it.description, it.category) for i, it in enumerate(delta.ideas, 1))  # type: ignore[attr-defined]
    return notes, qs, ideas
