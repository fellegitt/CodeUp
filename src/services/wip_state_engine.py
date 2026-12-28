from __future__ import annotations
#FP: [V3|svc:C] | Čistý stavový automat pre Test-Gated WIP, návrhy vylepšení, RoundStats a validáciu dotazníka.
#FD: id=svc.wip_state_engine | triggers=request_task_completion,apply_verify_report,apply_improvement_proposals | inputs=WipState,VerifyReport,ImprovementProposal | outputs=WipState,RoundStats
#FD: id=svc.wip_state_engine.ui | triggers=approve_proposal,reject_proposal,toggle_task_priority,clear_completed_tasks,save_questionnaire_answers | inputs=WipState,Questionnaire,QuestionAnswerInput | outputs=Result[WipState]

from collections.abc import Sequence
from dataclasses import replace
import hashlib
from typing import Final

from src.domain.constants import MAX_CONSECUTIVE_NEED_FILES_ROUNDS, WIP_MAX_TOKENS
from src.domain.enums import QuestionType, WipStatus, WipTaskStatus
from src.domain.models_patch import TestResult
from src.domain.models_wip import (
    HIGH_PRIORITY,
    NORMAL_PRIORITY,
    PRIORITY_PREFIX,
    TECH_TASK_PREFIX,
    ImprovementProposal,
    PendingRepair,
    QuestionAnswerInput,
    QuestionItem,
    Questionnaire,
    QuestionnaireSubmission,
    RoundStats,
    VerifyReport,
    WipEngineState,
    WipEngineTask,
    WipFileNote,
    WipIdea,
    WipQuestion,
    WipRoundOutcome,
    WipState,
    WipTask,
    is_high_priority,
)
from src.domain.result import Result
from src.services.command_runner import compact_error_output
from src.services.wip_compiler import compact_wip_engine_state
from src.utils.text_utils import sanitize_text

_AI_ACTION_STATUS: Final[dict[str, WipStatus]] = {
    "todo": WipStatus.TODO,
    "start": WipStatus.IN_PROGRESS,
    "in_progress": WipStatus.IN_PROGRESS,
    "complete": WipStatus.AWAITING_TEST,
    "done": WipStatus.AWAITING_TEST,
    "awaiting_test": WipStatus.AWAITING_TEST,
}





def build_verify_report(results: Sequence[TestResult]) -> VerifyReport:
    """Zostaví kompaktný VerifyReport zo sekvencie výsledkov TestResult."""
    if not results:
        return VerifyReport(
            exit_code=1,
            error_output="Neboli spustené žiadne testy; prázdny zoznam sa nepovažuje za úspech.",
        )
    failing = [res for res in results if not res.passed]
    exit_code = failing[0].exit_code if failing else 0
    commands = " && ".join(res.command for res in results)
    duration = sum(res.duration_sec for res in results)
    failed_tests = tuple(dict.fromkeys(name for res in failing for name in res.failed_tests))
    error_output = ""
    if failing:
        joined = "\n".join(res.stderr or res.stdout for res in failing if res.stderr or res.stdout)
        error_output = compact_error_output(joined, "")
    return VerifyReport(exit_code, commands, error_output, duration, failed_tests)


def add_task(state: WipState, task: WipTask) -> Result[WipState]:
    """Pridá novú úlohu do WIP a vynúti Test-Gated WIP zákaz priameho stavu done."""
    if any(existing.task_id == task.task_id for existing in state.tasks):
        return Result.fail(f"Úloha '{task.task_id}' už vo WIP existuje.", error_code="DUPLICATE_TASK")
    safe_task = replace(task, status=WipStatus.AWAITING_TEST) if task.status == WipStatus.DONE else task
    return Result.ok(replace(state, tasks=(*state.tasks, safe_task)))


def request_task_completion(state: WipState, task_id: str) -> Result[WipState]:
    """Prevedie úlohu na awaiting_test na základe AI požiadavky na uzavretie."""
    return apply_ai_task_action(state, task_id, "complete")


def apply_ai_task_action(state: WipState, task_id: str, action: str) -> Result[WipState]:
    """Aplikuje akciu AI na úlohu; uzavretie nikdy nenastaví done, vždy awaiting_test."""
    target_status = _AI_ACTION_STATUS.get(action.strip().lower())
    if target_status is None:
        return Result.fail(f"Neznáma AI akcia úlohy: '{action}'.", error_code="UNKNOWN_AI_ACTION")
    found = False
    updated: list[WipTask] = []
    for task in state.tasks:
        if task.task_id != task_id:
            updated.append(task)
            continue
        if task.status == WipStatus.DONE:
            return Result.fail(f"Dokončenú úlohu '{task_id}' nemožno meniť.", error_code="INVALID_TRANSITION")
        found = True
        updated.append(replace(task, status=target_status))
    if not found:
        return Result.fail(f"Úloha '{task_id}' nebola nájdená.", error_code="TASK_NOT_FOUND")
    return Result.ok(replace(state, tasks=tuple(updated)))


def resolve_verify_task_status(
    current: WipTaskStatus,
    passed: bool,
    *,
    close_test_failed_on_pass: bool = False,
) -> WipTaskStatus:
    """Jediný zdroj pravdy pre prechod awaiting_test/test_failed po verifikácii."""
    if passed:
        if current == WipTaskStatus.AWAITING_TEST:
            return WipTaskStatus.DONE
        if close_test_failed_on_pass and current == WipTaskStatus.TEST_FAILED:
            return WipTaskStatus.DONE
        return current
    if current == WipTaskStatus.AWAITING_TEST:
        return WipTaskStatus.TEST_FAILED
    return current


def _extract_failed_files(report: VerifyReport, tasks: Sequence[WipEngineTask]) -> tuple[str, ...]:
    from_report = (
        item.split("::", 1)[0].strip().replace("\\", "/")
        for item in report.failed_tests
        if item.strip()
    )
    from_tasks = (
        path
        for task in tasks
        if task.status == WipTaskStatus.TEST_FAILED
        for path in task.files
    )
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
        replace(
            task,
            status=resolve_verify_task_status(
                task.status,
                report.passed,
                close_test_failed_on_pass=True,
            ),
        )
        for task in state.tasks
    )
    affected = () if report.passed else _extract_failed_files(report, updated_tasks)
    next_repair = _next_pending_repair(
        state.pending_repair,
        tests_configured=True,
        tests_run_count=1,
        test_exit_code=0 if report.passed else (report.exit_code or 1),
        verify_error=report.error_output or "Overovacie testy zlyhali.",
        affected_files=affected,
    )
    compact_err = "" if report.passed else compact_error_output(report.error_output or "Overovacie testy zlyhali.", "")
    return replace(
        state,
        tasks=updated_tasks,
        pending_repair=next_repair,
        last_verify_exit_code=0 if report.passed else (report.exit_code or 1),
        last_verify_command=report.command or state.last_verify_command,
        last_verify_error=compact_err,
    )


def apply_verify_report(state: WipState, report: VerifyReport) -> WipState:
    """Prepne awaiting_test úlohy podľa exit kódu cez resolve_verify_task_status a uloží last_verify.

    Poznámka k migrácii: zachované pre spätnú kompatibilitu legacy WipState;
    noví volajúci majú používať apply_engine_round(WipEngineState) alebo apply_verify_report_to_engine().
    """
    compact_err = "" if report.passed else compact_error_output(report.error_output, "")
    new_tasks = tuple(
        replace(
            task,
            status=WipStatus(resolve_verify_task_status(WipTaskStatus(task.status.value), report.passed).value),
            last_error=compact_err,
        )
        if task.status == WipStatus.AWAITING_TEST
        else task
        for task in state.tasks
    )
    last_verify = TestResult(
        command=report.command or "verify",
        passed=report.passed,
        exit_code=report.exit_code,
        duration_sec=report.duration_sec,
        stdout="",
        stderr=compact_err,
        failed_tests=report.failed_tests,
    )
    return replace(state, tasks=new_tasks, last_verify=last_verify)


def _unique_task_id(existing_ids: set[str], base_id: str) -> str:
    candidate = base_id
    suffix = 2
    while candidate in existing_ids:
        candidate = f"{base_id}-{suffix}"
        suffix += 1
    return candidate


def apply_improvement_proposals(state: WipState, proposals: Sequence[ImprovementProposal]) -> WipState:
    """Uloží všetky návrhy ako čakajúce bez automatického schvaľovania [tech] položiek."""
    pending = list(state.pending_proposals)
    known_ids = {p.proposal_id for p in pending} | {p.proposal_id for p in state.rejected_proposals}
    for proposal in proposals:
        if proposal.proposal_id not in known_ids:
            pending.append(replace(proposal, accepted=False))
            known_ids.add(proposal.proposal_id)
    return replace(state, improvements=tuple(pending))


def approve_proposal(state: WipState, proposal_id: str) -> Result[WipState]:
    """Schváli čakajúci návrh vylepšenia na 1 klik a pridá ho ako aktívnu WIP úlohu."""
    target = next((p for p in state.pending_proposals if p.proposal_id == proposal_id), None)
    if target is None:
        return Result.fail(f"Návrh '{proposal_id}' nebol nájdený.", error_code="PROPOSAL_NOT_FOUND")
    remaining = tuple(p for p in state.improvements if p.proposal_id != proposal_id)
    task_id = _unique_task_id({t.task_id for t in state.tasks}, f"imp-{target.proposal_id}")
    new_task = WipTask(task_id, target.title, target.description, WipStatus.TODO, target.files, NORMAL_PRIORITY)
    return Result.ok(replace(state, tasks=(*state.tasks, new_task), improvements=remaining))


def reject_proposal(state: WipState, proposal_id: str) -> Result[WipState]:
    """Zamietne čakajúci návrh vylepšenia na 1 klik a presunie ho do zamietnutých."""
    target = next((p for p in state.pending_proposals if p.proposal_id == proposal_id), None)
    if target is None:
        return Result.fail(f"Návrh '{proposal_id}' nebol nájdený.", error_code="PROPOSAL_NOT_FOUND")
    remaining = tuple(p for p in state.improvements if p.proposal_id != proposal_id)
    rejected = (*state.rejected_proposals, replace(target, accepted=False))
    return Result.ok(replace(state, improvements=remaining, rejected_proposals=rejected))


def toggle_task_priority(state: WipState, task_id: str) -> Result[WipState]:
    """Prepne prioritu úlohy medzi normálnou a vysokou s príznakom [!]."""
    found = False
    updated: list[WipTask] = []
    for task in state.tasks:
        if task.task_id != task_id:
            updated.append(task)
            continue
        found = True
        if is_high_priority(task):
            clean = task.title[len(PRIORITY_PREFIX):].strip() if task.title.startswith(PRIORITY_PREFIX) else task.title
            updated.append(replace(task, title=clean or task.title, priority=NORMAL_PRIORITY))
        else:
            updated.append(replace(task, title=f"{PRIORITY_PREFIX} {task.title}", priority=HIGH_PRIORITY))
    if not found:
        return Result.fail(f"Úloha '{task_id}' nebola nájdená.", error_code="TASK_NOT_FOUND")
    return Result.ok(replace(state, tasks=tuple(updated)))


def delete_task(state: WipState, task_id: str) -> Result[WipState]:
    """Odstráni WIP úlohu podľa jej task_id."""
    remaining = tuple(task for task in state.tasks if task.task_id != task_id)
    if len(remaining) == len(state.tasks):
        return Result.fail(f"Úloha '{task_id}' nebola nájdená.", error_code="TASK_NOT_FOUND")
    return Result.ok(replace(state, tasks=remaining))


def clear_completed_tasks(state: WipState) -> WipState:
    """Odstráni z WIP všetky dokončené úlohy so stavom done."""
    return replace(state, tasks=tuple(task for task in state.tasks if task.status != WipStatus.DONE))


def advance_round(state: WipState) -> WipState:
    """Zvýši číslo aktívneho kola o 1 bez mutácie vstupného stavu."""
    return replace(state, round_number=state.round_number + 1)


def compute_round_stats(
    previous_state: WipState,
    current_state: WipState,
    round_number: int | None = None,
    *,
    duration_sec: float = 0.0,
    succeeded: bool = True,
) -> RoundStats:
    """Čisto vypočíta RoundStats porovnaním predchádzajúceho a aktuálneho WIP stavu."""
    prev_map = {task.task_id: task for task in previous_state.tasks}
    done = sum(1 for t in current_state.tasks if t.status == WipStatus.DONE and (t.task_id not in prev_map or prev_map[t.task_id].status != WipStatus.DONE))
    failed = sum(1 for t in current_state.tasks if t.status == WipStatus.TEST_FAILED and (t.task_id not in prev_map or prev_map[t.task_id].status != WipStatus.TEST_FAILED))
    added = [t for t in current_state.tasks if t.task_id not in prev_map]
    auto_tech = sum(1 for t in added if t.title.startswith(TECH_TASK_PREFIX))
    active = sum(1 for t in current_state.tasks if t.status != WipStatus.DONE)
    return RoundStats(
        round_number=round_number if round_number is not None else current_state.round_number,
        duration_sec=duration_sec,
        succeeded=succeeded,
        done_count=done,
        failed_count=failed,
        added_count=len(added),
        auto_tech_count=auto_tech,
        active_count=active,
    )


def _validate_choice_answer(question: QuestionItem, answer: QuestionAnswerInput) -> Result[QuestionAnswerInput]:
    selected = tuple(dict.fromkeys(answer.selected_option_ids))
    if question.question_type == QuestionType.SINGLE_CHOICE and len(selected) > 1:
        return Result.fail(f"Otázka '{question.question_id}' povoľuje najviac jednu možnosť.", "SINGLE_CHOICE_MULTIPLE_SELECTED")
    if question.required and not selected:
        return Result.fail(f"Chýba povinná odpoveď na otázku '{question.question_id}'.", "MISSING_REQUIRED_ANSWER")
    valid_ids = {opt.option_id for opt in question.options}
    if any(opt_id not in valid_ids for opt_id in selected):
        return Result.fail(f"Neplatná možnosť pre otázku '{question.question_id}'.", "INVALID_OPTION")
    return Result.ok(replace(answer, selected_option_ids=selected, comment=sanitize_text(answer.comment)))


def _validate_yes_no_answer(question: QuestionItem, answer: QuestionAnswerInput) -> Result[QuestionAnswerInput]:
    if answer.selected_option_ids:
        return Result.fail(f"Otázka '{question.question_id}' typu áno/nie neprijíma ID možností.", "INVALID_OPTION")
    if question.required and answer.yes_no_value is None:
        return Result.fail(f"Chýba povinná odpoveď áno/nie pre '{question.question_id}'.", "MISSING_REQUIRED_ANSWER")
    return Result.ok(replace(answer, comment=sanitize_text(answer.comment)))


def validate_questionnaire_answers(
    questionnaire: Questionnaire, answers: Sequence[QuestionAnswerInput], global_comment: str = ""
) -> Result[QuestionnaireSubmission]:
    """Zvaliduje odpovede dotazníka vrátane povinnosti, možností a komentárov."""
    answer_map: dict[str, QuestionAnswerInput] = {}
    for ans in answers:
        if ans.question_id in answer_map:
            return Result.fail(f"Duplicitná odpoveď na otázku '{ans.question_id}'.", "DUPLICATE_ANSWER")
        answer_map[ans.question_id] = ans
    known_ids = {q.question_id for q in questionnaire.questions}
    for q_id in answer_map:
        if q_id not in known_ids:
            return Result.fail(f"Neznáma otázka dotazníka: '{q_id}'.", "UNKNOWN_QUESTION")
    normalized: list[QuestionAnswerInput] = []
    for question in questionnaire.questions:
        ans = answer_map.get(question.question_id)
        if ans is None:
            if question.required:
                return Result.fail(f"Chýba povinná odpoveď na otázku '{question.question_id}'.", "MISSING_REQUIRED_ANSWER")
            continue
        res = _validate_yes_no_answer(question, ans) if question.question_type == QuestionType.YES_NO else _validate_choice_answer(question, ans)
        if res.is_fail:
            return Result.fail(res.error or "Neplatná odpoveď.", res.error_code or "INVALID_ANSWER")
        normalized.append(res.unwrap())
    return Result.ok(QuestionnaireSubmission(questionnaire.questionnaire_id, tuple(normalized), sanitize_text(global_comment)))


def save_questionnaire_answers(
    state: WipState, questionnaire: Questionnaire, answers: Sequence[QuestionAnswerInput], global_comment: str = ""
) -> Result[WipState]:
    """Zvaliduje a uloží odpovede dotazníka s komentármi do nového WipState."""
    sub_res = validate_questionnaire_answers(questionnaire, answers, global_comment)
    if sub_res.is_fail:
        return Result.fail(sub_res.error or "Neplatný dotazník.", sub_res.error_code or "INVALID_QUESTIONNAIRE")
    submission = sub_res.unwrap()
    filtered = tuple(s for s in state.questionnaire_submissions if s.questionnaire_id != submission.questionnaire_id)
    return Result.ok(replace(state, questionnaire_submissions=(*filtered, submission)))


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
    if proposed_status == WipTaskStatus.DONE:
        if not tests_configured or tests_run_count < 1:
            return WipTaskStatus.AWAITING_TEST
        if exit_code != 0:
            return WipTaskStatus.TEST_FAILED
        return WipTaskStatus.DONE
    return proposed_status


def manually_close_awaiting_test(state: WipEngineState, task_id: str) -> Result[WipEngineState]:
    target = next((task for task in state.tasks if task.id == task_id), None)
    if target is None:
        return Result.fail(f"Úloha '{task_id}' nebola nájdená.", error_code="TASK_NOT_FOUND")
    if target.status != WipTaskStatus.AWAITING_TEST:
        return Result.fail(
            f"Ručne možno uzavrieť iba úlohu v stave awaiting_test (aktuálny: {target.status.value}).",
            error_code="INVALID_TRANSITION",
        )
    updated = tuple(
        replace(task, status=WipTaskStatus.DONE) if task.id == task_id else task
        for task in state.tasks
    )
    return Result.ok(replace(state, tasks=updated))


def _merge_engine_tasks(
    existing: tuple[WipEngineTask, ...],
    updates: Sequence[WipEngineTask],
    tests_configured: bool,
    tests_run_count: int,
    test_exit_code: int | None,
) -> tuple[tuple[WipEngineTask, ...], tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    task_map = {task.id: task for task in existing}
    existing_ids = set(task_map)
    closed_ids: list[str] = []
    split_parent_ids: list[str] = []
    repaired_ids: list[str] = []
    for item in updates:
        prev = task_map.get(item.id)
        prev_status = prev.status if prev is not None else None
        final_status = evaluate_test_gated_status(
            item.status, prev_status, tests_configured, tests_run_count, test_exit_code
        )
        merged_priority = item.priority
        merged_done_criteria = item.done_criteria
        merged_files = item.files
        if prev is not None:
            if item.priority == NORMAL_PRIORITY and prev.priority != NORMAL_PRIORITY:
                merged_priority = prev.priority
            if not item.done_criteria.strip() and prev.done_criteria:
                merged_done_criteria = prev.done_criteria
            if not item.files and prev.files:
                merged_files = prev.files
        task_map[item.id] = replace(
            item,
            status=final_status,
            priority=merged_priority,
            done_criteria=merged_done_criteria,
            files=merged_files,
        )
        if final_status == WipTaskStatus.DONE and prev_status != WipTaskStatus.DONE:
            closed_ids.append(item.id)
            if prev_status == WipTaskStatus.TEST_FAILED:
                repaired_ids.append(item.id)
        if prev is None and item.parent and item.parent in existing_ids:
            split_parent_ids.append(item.parent)
    return (
        tuple(task_map.values()),
        tuple(dict.fromkeys(closed_ids)),
        tuple(dict.fromkeys(split_parent_ids)),
        tuple(dict.fromkeys(repaired_ids)),
    )


def _merge_file_notes(
    existing: tuple[WipFileNote, ...],
    updates: Sequence[WipFileNote],
) -> tuple[WipFileNote, ...]:
    note_map = {item.path: item for item in existing}
    for note in updates:
        note_map[note.path] = note
    return tuple(note_map.values())


def _merge_questions(
    existing: tuple[WipQuestion, ...],
    updates: Sequence[WipQuestion],
) -> tuple[WipQuestion, ...]:
    question_map = {item.question_id: item for item in existing}
    for question in updates:
        question_map[question.question_id] = question
    return tuple(question_map.values())


def _merge_ideas(
    existing: tuple[WipIdea, ...],
    updates: Sequence[WipIdea],
) -> tuple[WipIdea, ...]:
    idea_map = {item.idea_id: item for item in existing}
    added = 0
    for idea in updates:
        if idea.idea_id in idea_map:
            idea_map[idea.idea_id] = idea
        elif added < 2:
            idea_map[idea.idea_id] = idea
            added += 1
    return tuple(idea_map.values())


def _next_stagnation_rounds(
    current: int,
    is_need_files_only: bool,
    has_code_changes: bool,
    made_progress: bool,
) -> int:
    if is_need_files_only:
        return current
    if made_progress:
        return 0
    if has_code_changes:
        return current + 1
    return current


def _next_pending_repair(
    current: PendingRepair | None,
    tests_configured: bool,
    tests_run_count: int,
    test_exit_code: int | None,
    verify_error: str,
    affected_files: tuple[str, ...],
) -> PendingRepair | None:
    if not tests_configured or tests_run_count < 1 or test_exit_code is None:
        return None
    if test_exit_code == 0:
        return None
    message = compact_error_output(verify_error, "") if verify_error else "Verifikačné testy zlyhali."
    error_hash = hashlib.sha256(message.encode("utf-8")).hexdigest()[:12]
    attempt = current.attempt_count + 1 if current is not None and current.error_hash == error_hash else 1
    return PendingRepair(
        error_code="TEST_FAILED",
        error_message=message,
        affected_files=affected_files,
        error_hash=error_hash,
        attempt_count=attempt,
    )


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
    clean_session = session.strip()
    if not clean_session:
        return Result.fail("Identifikátor session nesmie byť prázdny.", error_code="INVALID_SESSION")
    if round_number < 1:
        return Result.fail("Číslo kola musí byť aspoň 1.", error_code="INVALID_ROUND")
    round_key = make_round_key(clean_session, round_number)
    if round_key in state.applied_rounds:
        return Result.fail(
            f"Kolo '{round_key}' už bolo aplikované (blokované proti duplicite).",
            error_code="DUPLICATE_ROUND",
        )
    is_need_files_only = bool(need_files) and not has_code_changes and not task_updates
    next_need_files = state.consecutive_need_files_rounds + 1 if is_need_files_only else 0
    if next_need_files > MAX_CONSECUTIVE_NEED_FILES_ROUNDS:
        return Result.fail(
            f"Prekročený limit {MAX_CONSECUTIVE_NEED_FILES_ROUNDS} po sebe idúcich need_files kôl.",
            error_code="NEED_FILES_LIMIT_EXCEEDED",
        )
    tasks, closed_ids, split_ids, repaired_ids = _merge_engine_tasks(
        state.tasks, task_updates, tests_configured, tests_run_count, test_exit_code
    )
    made_progress = bool(closed_ids or split_ids or repaired_ids)
    next_stagnation = _next_stagnation_rounds(
        state.stagnation_rounds, is_need_files_only, has_code_changes, made_progress
    )
    merged_lessons = tuple(dict.fromkeys((*state.lessons, *(item.strip() for item in lessons if item.strip()))))
    has_real_verify = tests_configured and tests_run_count >= 1 and test_exit_code is not None
    if not has_real_verify:
        compact_err = ""
        next_exit_code = state.last_verify_exit_code if test_exit_code is None else None
    elif test_exit_code == 0:
        compact_err = ""
        next_exit_code = 0
    else:
        compact_err = compact_error_output(verify_error, "") if verify_error else state.last_verify_error
        next_exit_code = test_exit_code
    affected_files = tuple(
        dict.fromkeys(
            path
            for task in tasks
            if task.status == WipTaskStatus.TEST_FAILED
            for path in task.files
        )
    )
    next_repair = _next_pending_repair(
        state.pending_repair,
        tests_configured,
        tests_run_count,
        test_exit_code,
        verify_error,
        affected_files,
    )
    updated_state = WipEngineState(
        active_session=clean_session,
        current_round=max(state.current_round, round_number),
        applied_rounds=(*state.applied_rounds, round_key),
        stagnation_rounds=next_stagnation,
        consecutive_need_files_rounds=next_need_files,
        tasks=tasks,
        file_notes=_merge_file_notes(state.file_notes, file_notes),
        lessons=merged_lessons,
        questions=_merge_questions(state.questions, questions),
        ideas=_merge_ideas(state.ideas, ideas),
        last_summary=sanitize_text(summary) if summary else state.last_summary,
        last_verify_exit_code=next_exit_code,
        last_verify_command=verify_command or state.last_verify_command,
        last_verify_error=compact_err,
        pending_repair=next_repair,
        schema_version=state.schema_version,
    )
    compacted_state, compaction_record = compact_wip_engine_state(updated_state, max_tokens=max_tokens)
    outcome = WipRoundOutcome(
        state=compacted_state,
        closed_task_ids=closed_ids,
        split_parent_ids=split_ids,
        repaired_test_failed_ids=repaired_ids,
        stagnation_locked=compacted_state.is_stagnation_locked,
        compaction_record=compaction_record,
    )
    return Result.ok(outcome)
