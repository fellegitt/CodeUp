from __future__ import annotations
#FP: [V3|svc:C] | Čistý stavový automat pre Test-Gated WIP, návrhy vylepšení, RoundStats a validáciu dotazníka.
#FD: id=svc.wip_state_engine | triggers=request_task_completion,apply_verify_report,apply_improvement_proposals | inputs=WipState,VerifyReport,ImprovementProposal | outputs=WipState,WipRoundStats
#FD: id=svc.wip_state_engine.ui | triggers=approve_proposal,reject_proposal,toggle_task_priority,clear_completed_tasks,save_questionnaire_answers | inputs=WipState,Questionnaire,QuestionAnswerInput | outputs=Result[WipState]

from collections.abc import Sequence
from dataclasses import replace
from typing import Final

from src.domain.enums import ImprovementCategory, QuestionType, WipStatus
from src.domain.models_patch import TestResult
from src.domain.models_wip import (
    HIGH_PRIORITY,
    NORMAL_PRIORITY,
    PRIORITY_PREFIX,
    TECH_TASK_PREFIX,
    ImprovementProposal,
    QuestionAnswerInput,
    QuestionItem,
    Questionnaire,
    QuestionnaireSubmission,
    VerifyReport,
    WipRoundStats,
    WipState,
    WipTask,
    is_high_priority,
)
from src.domain.result import Result
from src.services.command_runner import compact_error_output
from src.utils.text_utils import sanitize_text

_AI_ACTION_STATUS: Final[dict[str, WipStatus]] = {
    "todo": WipStatus.TODO,
    "start": WipStatus.IN_PROGRESS,
    "in_progress": WipStatus.IN_PROGRESS,
    "complete": WipStatus.AWAITING_TEST,
    "done": WipStatus.AWAITING_TEST,
    "awaiting_test": WipStatus.AWAITING_TEST,
}


@dataclass(frozen=True, slots=True)
class WipState:
    """Nemenný stav celého WIP frontu, návrhov vylepšení a odpovedí dotazníka."""

    tasks: tuple[WipTask, ...] = ()
    pending_proposals: tuple[ImprovementProposal, ...] = ()
    rejected_proposals: tuple[ImprovementProposal, ...] = ()
    last_verify: VerifyReport | None = None
    round_number: int = 1
    questionnaire_submissions: tuple[QuestionnaireSubmission, ...] = ()

    def __post_init__(self) -> None:
        if self.round_number < 1:
            raise ValueError("round_number musí byť aspoň 1.")
        task_ids = [task.task_id for task in self.tasks]
        if len(task_ids) != len(set(task_ids)):
            raise ValueError("WipState nesmie obsahovať duplicitné task_id.")


def build_verify_report(results: Sequence[TestResult]) -> VerifyReport:
    """Zostaví kompaktný VerifyReport zo sekvencie výsledkov TestResult."""
    if not results:
        return VerifyReport(exit_code=0)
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


def apply_verify_report(state: WipState, report: VerifyReport) -> WipState:
    """Prepne awaiting_test úlohy podľa exit kódu na done alebo test_failed a uloží last_verify."""
    compact_err = "" if report.passed else compact_error_output(report.error_output, "")
    target_status = WipStatus.DONE if report.passed else WipStatus.TEST_FAILED
    new_tasks = tuple(
        replace(task, status=target_status, last_error=compact_err)
        if task.status == WipStatus.AWAITING_TEST else task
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


def _make_tech_task(proposal: ImprovementProposal, task_id: str) -> WipTask:
    title = proposal.title if proposal.title.startswith(TECH_TASK_PREFIX) else f"{TECH_TASK_PREFIX} {proposal.title}"
    return WipTask(task_id, title, proposal.description, WipStatus.TODO, proposal.files, NORMAL_PRIORITY)


def apply_improvement_proposals(state: WipState, proposals: Sequence[ImprovementProposal]) -> WipState:
    """Automaticky schváli technical návrhy ako [tech] úlohy a ostatné uloží do čakajúcich návrhov."""
    tasks = list(state.tasks)
    task_ids = {task.task_id for task in tasks}
    pending = list(state.pending_proposals)
    known_ids = {p.proposal_id for p in pending} | {p.proposal_id for p in state.rejected_proposals}
    for proposal in proposals:
        if proposal.category == ImprovementCategory.TECHNICAL:
            task_id = f"tech-{proposal.proposal_id}"
            if task_id not in task_ids:
                tasks.append(_make_tech_task(proposal, task_id))
                task_ids.add(task_id)
        elif proposal.proposal_id not in known_ids:
            pending.append(replace(proposal, accepted=False))
            known_ids.add(proposal.proposal_id)
    return replace(state, tasks=tuple(tasks), improvements=tuple(pending))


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
    previous_state: WipState, current_state: WipState, round_number: int | None = None
) -> WipRoundStats:
    """Čisto vypočíta WipRoundStats porovnaním predchádzajúceho a aktuálneho WIP stavu."""
    prev_map = {task.task_id: task for task in previous_state.tasks}
    done = sum(1 for t in current_state.tasks if t.status == WipStatus.DONE and (t.task_id not in prev_map or prev_map[t.task_id].status != WipStatus.DONE))
    failed = sum(1 for t in current_state.tasks if t.status == WipStatus.TEST_FAILED and (t.task_id not in prev_map or prev_map[t.task_id].status != WipStatus.TEST_FAILED))
    added = [t for t in current_state.tasks if t.task_id not in prev_map]
    auto_tech = sum(1 for t in added if t.title.startswith(TECH_TASK_PREFIX))
    active = sum(1 for t in current_state.tasks if t.status != WipStatus.DONE)
    return WipRoundStats(round_number if round_number is not None else current_state.round_number, done, failed, len(added), auto_tech, active)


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
