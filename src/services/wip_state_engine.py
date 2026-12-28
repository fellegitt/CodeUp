from __future__ import annotations
#FP: [V3|svc:C] | Čistý stavový automat pre Test-Gated WIP engine (WipEngineState), verifikáciu a stagnáciu.
#FD: id=svc.wip_state_engine | triggers=apply_engine_round,apply_verify_report_to_engine,manually_close_awaiting_test | inputs=WipEngineState,VerifyReport | outputs=Result[WipRoundOutcome],WipEngineState

from collections.abc import Sequence
from dataclasses import replace

from src.domain.constants import MAX_CONSECUTIVE_NEED_FILES_ROUNDS, WIP_MAX_TOKENS
from src.domain.enums import WipTaskStatus
from src.domain.models_patch import TestResult
from src.domain.models_wip import (
    NORMAL_PRIORITY,
    PendingRepair,
    VerifyReport,
    WipEngineState,
    WipEngineTask,
    WipFileNote,
    WipIdea,
    WipQuestion,
    WipRoundOutcome,
)
from src.domain.result import Result
from src.services.command_runner import compact_error_output
from src.services.repair_planner import plan_pending_repair
from src.services.wip_compiler import compact_wip_engine_state
from src.utils.text_utils import sanitize_text


def build_verify_report(results: Sequence[TestResult]) -> VerifyReport:
    """Zostaví kompaktný VerifyReport zo sekvencie výsledkov TestResult."""
    if not results:
        return VerifyReport(exit_code=1, error_output="Neboli spustené žiadne testy; prázdny zoznam sa nepovažuje za úspech.")
    failing = [res for res in results if not res.passed]
    exit_code = failing[0].exit_code if failing else 0
    commands = " && ".join(res.command for res in results)
    duration = sum(res.duration_sec for res in results)
    failed_tests = tuple(dict.fromkeys(name for res in failing for name in res.failed_tests))
    joined = "\n".join(res.stderr or res.stdout for res in failing if res.stderr or res.stdout)
    return VerifyReport(exit_code, commands, compact_error_output(joined, "") if failing else "", duration, failed_tests)


def resolve_verify_task_status(
    current: WipTaskStatus,
    passed: bool,
    *,
    close_test_failed_on_pass: bool = False,
) -> WipTaskStatus:
    """Jediný zdroj pravdy pre prechod awaiting_test/test_failed po verifikácii."""
    if passed:
        if current == WipTaskStatus.AWAITING_TEST or (close_test_failed_on_pass and current == WipTaskStatus.TEST_FAILED):
            return WipTaskStatus.DONE
        return current
    return WipTaskStatus.TEST_FAILED if current == WipTaskStatus.AWAITING_TEST else current


def _extract_failed_files(report: VerifyReport, tasks: Sequence[WipEngineTask]) -> tuple[str, ...]:
    from_report = (item.split("::", 1)[0].strip().replace("\\", "/") for item in report.failed_tests if item.strip())
    from_tasks = (p for t in tasks if t.status == WipTaskStatus.TEST_FAILED for p in t.files)
    return tuple(dict.fromkeys((*from_report, *from_tasks)))


def apply_verify_report_to_engine(
    state: WipEngineState,
    report: VerifyReport,
    *,
    tests_configured: bool = True,
) -> WipEngineState:
    """Aplikuje VerifyReport na WipEngineState cez jednotné pravidlá pre awaiting_test/TEST_FAILED a pending_repair."""
    if not tests_configured:
        return state
    updated_tasks = tuple(
        replace(t, status=resolve_verify_task_status(t.status, report.passed, close_test_failed_on_pass=True))
        for t in state.tasks
    )
    affected = () if report.passed else _extract_failed_files(report, updated_tasks)
    next_repair = _next_pending_repair(
        state.pending_repair, True, 1, 0 if report.passed else (report.exit_code or 1),
        report.error_output or "Overovacie testy zlyhali.", affected,
    )
    compact_err = "" if report.passed else compact_error_output(report.error_output or "Overovacie testy zlyhali.", "")
    return replace(
        state, tasks=updated_tasks, pending_repair=next_repair,
        last_verify_exit_code=0 if report.passed else (report.exit_code or 1),
        last_verify_command=report.command or state.last_verify_command, last_verify_error=compact_err,
    )


def make_round_key(session: str, round_number: int) -> str:
    return f"{session.strip()}:{round_number}"


def is_round_applied(state: WipEngineState, session: str, round_number: int) -> bool:
    return make_round_key(session, round_number) in state.applied_rounds


def evaluate_test_gated_status(
    proposed_status: WipTaskStatus,
    current_status: WipTaskStatus | None,
    tests_configured: bool,
    tests_run_count: int,
    exit_code: int | None,
) -> WipTaskStatus:
    if current_status == WipTaskStatus.DONE:
        return WipTaskStatus.DONE
    if proposed_status != WipTaskStatus.DONE:
        return proposed_status
    if not tests_configured or tests_run_count < 1:
        return WipTaskStatus.AWAITING_TEST
    return WipTaskStatus.DONE if exit_code == 0 else WipTaskStatus.TEST_FAILED


def manually_close_awaiting_test(state: WipEngineState, task_id: str) -> Result[WipEngineState]:
    target = next((task for task in state.tasks if task.id == task_id), None)
    if target is None:
        return Result.fail(f"Úloha '{task_id}' nebola nájdená.", error_code="TASK_NOT_FOUND")
    if target.status != WipTaskStatus.AWAITING_TEST:
        return Result.fail(
            f"Ručne možno uzavrieť iba úlohu v stave awaiting_test (aktuálny: {target.status.value}).",
            error_code="INVALID_TRANSITION",
        )
    updated = tuple(replace(t, status=WipTaskStatus.DONE) if t.id == task_id else t for t in state.tasks)
    return Result.ok(replace(state, tasks=updated))


def _merge_single_task(
    item: WipEngineTask, prev: WipEngineTask | None, tests_cfg: bool, tests_run: int, exit_code: int | None
) -> WipEngineTask:
    final_status = evaluate_test_gated_status(item.status, prev.status if prev else None, tests_cfg, tests_run, exit_code)
    if prev is None:
        return replace(item, status=final_status)
    return replace(
        item, status=final_status,
        priority=prev.priority if (item.priority == NORMAL_PRIORITY and prev.priority != NORMAL_PRIORITY) else item.priority,
        done_criteria=prev.done_criteria if (not item.done_criteria.strip() and prev.done_criteria) else item.done_criteria,
        files=prev.files if (not item.files and prev.files) else item.files,
    )


def _merge_tasks(
    existing: tuple[WipEngineTask, ...], updates: Sequence[WipEngineTask],
    tests_cfg: bool, tests_run: int, exit_code: int | None,
) -> tuple[tuple[WipEngineTask, ...], tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    task_map = {t.id: t for t in existing}
    existing_ids = set(task_map)
    closed, split_parents, repaired = [], [], []
    for item in updates:
        prev = task_map.get(item.id)
        prev_st = prev.status if prev is not None else None
        merged = _merge_single_task(item, prev, tests_cfg, tests_run, exit_code)
        task_map[item.id] = merged
        if merged.status == WipTaskStatus.DONE and prev_st != WipTaskStatus.DONE:
            closed.append(item.id)
            if prev_st == WipTaskStatus.TEST_FAILED:
                repaired.append(item.id)
        if prev is None and item.parent and item.parent in existing_ids:
            split_parents.append(item.parent)
    return tuple(task_map.values()), tuple(dict.fromkeys(closed)), tuple(dict.fromkeys(split_parents)), tuple(dict.fromkeys(repaired))


def _merge_ideas(existing: tuple[WipIdea, ...], updates: Sequence[WipIdea]) -> tuple[WipIdea, ...]:
    idea_map = {item.idea_id: item for item in existing}
    added = 0
    for idea in updates:
        if idea.idea_id in idea_map:
            idea_map[idea.idea_id] = idea
        elif added < 2:
            idea_map[idea.idea_id] = idea
            added += 1
    return tuple(idea_map.values())


def _next_pending_repair(
    current: PendingRepair | None, tests_cfg: bool, tests_run: int,
    exit_code: int | None, verify_error: str, affected_files: tuple[str, ...],
) -> PendingRepair | None:
    if not tests_cfg or tests_run < 1 or exit_code is None or exit_code == 0:
        return None
    msg = compact_error_output(verify_error, "") if verify_error else "Verifikačné testy zlyhali."
    return plan_pending_repair("TEST_FAILED", msg, affected_files=affected_files, previous_repair=current)


def _resolve_verify_fields(
    state: WipEngineState, tests_cfg: bool, tests_run: int, exit_code: int | None, verify_error: str
) -> tuple[str, int | None]:
    if not (tests_cfg and tests_run >= 1 and exit_code is not None):
        return "", (state.last_verify_exit_code if exit_code is None else None)
    if exit_code == 0:
        return "", 0
    return (compact_error_output(verify_error, "") if verify_error else state.last_verify_error), exit_code


def apply_engine_round(
    state: WipEngineState,
    session: str,
    round_number: int,
    task_updates: Sequence[WipEngineTask] = (),
    file_notes: Sequence[WipFileNote] = (),
    lessons: Sequence[str] = (),
    questions: Sequence[WipQuestion] = (),
    ideas: Sequence[WipIdea] = (),
    need_files: Sequence[str] = (),
    has_code_changes: bool = False,
    tests_configured: bool = False,
    tests_run_count: int = 0,
    test_exit_code: int | None = None,
    verify_command: str = "",
    verify_error: str = "",
    summary: str = "",
    max_tokens: int = WIP_MAX_TOKENS,
) -> Result[WipRoundOutcome]:
    # FUNCTION-EXCEPTION: wip_round_transition
    clean_session = session.strip()
    if not clean_session:
        return Result.fail("Identifikátor session nesmie byť prázdny.", error_code="INVALID_SESSION")
    if round_number < 1:
        return Result.fail("Číslo kola musí byť aspoň 1.", error_code="INVALID_ROUND")
    round_key = make_round_key(clean_session, round_number)
    if round_key in state.applied_rounds:
        return Result.fail(f"Kolo '{round_key}' už bolo aplikované (blokované proti duplicite).", error_code="DUPLICATE_ROUND")
    clean_need = tuple(dict.fromkeys(p.strip() for p in need_files if p.strip()))
    is_need_only = bool(clean_need) and not has_code_changes and not task_updates
    next_need_cnt = state.consecutive_need_files_rounds + 1 if is_need_only else 0
    if next_need_cnt > MAX_CONSECUTIVE_NEED_FILES_ROUNDS:
        return Result.fail(f"Prekročený limit {MAX_CONSECUTIVE_NEED_FILES_ROUNDS} po sebe idúcich need_files kôl.", error_code="NEED_FILES_LIMIT_EXCEEDED")
    tasks, closed_ids, split_ids, repaired_ids = _merge_tasks(state.tasks, task_updates, tests_configured, tests_run_count, test_exit_code)
    compact_err, next_exit = _resolve_verify_fields(state, tests_configured, tests_run_count, test_exit_code, verify_error)
    affected = tuple(dict.fromkeys(p for t in tasks if t.status == WipTaskStatus.TEST_FAILED for p in t.files))
    stagnation = state.stagnation_rounds if is_need_only else (0 if (closed_ids or split_ids or repaired_ids) else (state.stagnation_rounds + 1 if has_code_changes else state.stagnation_rounds))
    note_map = {n.path: n for n in (*state.file_notes, *file_notes)}
    q_map = {q.question_id: q for q in (*state.questions, *questions)}
    updated = WipEngineState(
        active_session=clean_session, current_round=max(state.current_round, round_number),
        applied_rounds=(*state.applied_rounds, round_key), stagnation_rounds=stagnation,
        consecutive_need_files_rounds=next_need_cnt, pending_need_files=clean_need,
        tasks=tasks, file_notes=tuple(note_map.values()),
        lessons=tuple(dict.fromkeys((*state.lessons, *(i.strip() for i in lessons if i.strip())))),
        questions=tuple(q_map.values()), ideas=_merge_ideas(state.ideas, ideas),
        last_summary=sanitize_text(summary) if summary else state.last_summary,
        last_verify_exit_code=next_exit, last_verify_command=verify_command or state.last_verify_command,
        last_verify_error=compact_err,
        pending_repair=_next_pending_repair(state.pending_repair, tests_configured, tests_run_count, test_exit_code, verify_error, affected),
        schema_version=state.schema_version,
    )
    compacted, comp_rec = compact_wip_engine_state(updated, max_tokens=max_tokens)
    return Result.ok(WipRoundOutcome(
        state=compacted, closed_task_ids=closed_ids, split_parent_ids=split_ids,
        repaired_test_failed_ids=repaired_ids, stagnation_locked=compacted.is_stagnation_locked,
        compaction_record=comp_rec,
    ))
