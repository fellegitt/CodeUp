from __future__ import annotations
#FP: [V3|svc:C] | Čistý stavový automat pre Test-Gated WIP, návrhy vylepšení, RoundStats a validáciu dotazníka.
#FD: id=svc.wip_state_engine | triggers=request_task_completion,apply_verify_report,apply_improvement_proposals | inputs=WipState,VerifyReport,ImprovementProposal | outputs=WipState,RoundStats
#FD: id=svc.wip_state_engine.ui | triggers=approve_proposal,reject_proposal,toggle_task_priority,clear_completed_tasks,save_questionnaire_answers | inputs=WipState,Questionnaire,QuestionAnswer | outputs=Result[WipState]

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Final

from src.domain.enums import ImprovementCategory, QuestionType, WipStatus
from src.domain.models_patch import TestResult
from src.domain.models_wip import ImprovementProposal, QuestionItem, Questionnaire, WipTask
from src.domain.result import Result
from src.services.command_runner import compact_error_output
from src.utils.text_utils import sanitize_text

TECH_TASK_PREFIX: Final[str] = "[tech]"
PRIORITY_PREFIX: Final[str] = "[!]"
NORMAL_PRIORITY: Final[int] = 1
HIGH_PRIORITY: Final[int] = 2

_AI_ACTION_STATUS: Final[dict[str, WipStatus]] = {
    "todo": WipStatus.TODO,
    "start": WipStatus.IN_PROGRESS,
    "in_progress": WipStatus.IN_PROGRESS,
    "complete": WipStatus.AWAITING_TEST,
    "done": WipStatus.AWAITING_TEST,
    "awaiting_test": WipStatus.AWAITING_TEST,
}


@dataclass(frozen=True, slots=True)
class VerifyReport:
    """Správa o výsledku overovacích testov pre Test-Gated WIP."""

    exit_code: int
    command: str = ""
    error_output: str = ""
    duration_sec: float = 0.0
    failed_tests: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.duration_sec < 0.0:
            raise ValueError("duration_sec nesmie byť záporný.")

    @property
    def passed(self) -> bool:
        """Vráti True, ak testy skončili úspešne s exit kódom 0."""
        return self.exit_code == 0


@dataclass(frozen=True, slots=True)
class QuestionAnswer:
    """Odpoveď používateľa na jednu otázku dotazníka vrátane komentára."""

    question_id: str
    selected_option_ids: tuple[str, ...] = ()
    yes_no_value: bool | None = None
    comment: str = ""

    def __post_init__(self) -> None:
        if not self.question_id.strip():
            raise ValueError("question_id nesmie byť prázdny.")


@dataclass(frozen=True, slots=True)
class QuestionnaireSubmission:
    """Validované odpovede dotazníka s komentármi k otázkam a globálnym komentárom."""

    questionnaire_id: str
    answers: tuple[QuestionAnswer, ...] = ()
    global_comment: str = ""

    def __post_init__(self) -> None:
        if not self.questionnaire_id.strip():
            raise ValueError("questionnaire_id nesmie byť prázdny.")


@dataclass(frozen=True, slots=True)
class RoundStats:
    """Štatistiky jedného kola spracovania WIP stavu."""

    round_number: int
    done_count: int = 0
    failed_count: int = 0
    added_count: int = 0
    auto_tech_count: int = 0
    active_count: int = 0

    def __post_init__(self) -> None:
        if self.round_number < 1:
            raise ValueError("round_number musí byť aspoň 1.")
        counts = (self.done_count, self.failed_count, self.added_count, self.auto_tech_count, self.active_count)
        if any(count < 0 for count in counts):
            raise ValueError("Počítadlá RoundStats nesmú byť záporné.")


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


def is_high_priority(task: WipTask) -> bool:
    """Vráti True, ak má úloha zvýšenú prioritu [!]."""
    return task.priority > NORMAL_PRIORITY or task.title.startswith(PRIORITY_PREFIX)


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
        joined_err = "\n".join(res.stderr or res.stdout for res in failing if res.stderr or res.stdout)
        error_output = compact_error_output(joined_err, "")
    return VerifyReport(
        exit_code=exit_code,
        command=commands,
        error_output=error_output,
        duration_sec=duration,
        failed_tests=failed_tests,
    )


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
    if report.passed:
        compact_report = replace(report, error_output="")
        new_tasks = tuple(
            replace(task, status=WipStatus.DONE, last_error="")
            if task.status == WipStatus.AWAITING_TEST
            else task
            for task in state.tasks
        )
        return replace(state, tasks=new_tasks, last_verify=compact_report)

    compact_err = compact_error_output(report.error_output, "")
    compact_report = replace(report, error_output=compact_err)
    new_tasks = tuple(
        replace(task, status=WipStatus.TEST_FAILED, last_error=compact_err)
        if task.status == WipStatus.AWAITING_TEST
        else task
        for task in state.tasks
    )
    return replace(state, tasks=new_tasks, last_verify=compact_report)


def _unique_task_id(existing_ids: set[str], base_id: str) -> str:
    candidate = base_id
    suffix = 2
    while candidate in existing_ids:
        candidate = f"{base_id}-{suffix}"
        suffix += 1
    return candidate


def apply_improvement_proposals(state: WipState, proposals: Sequence[ImprovementProposal]) -> WipState:
    """Automaticky schváli technical návrhy ako [tech] úlohy a ostatné uloží do čakajúcich návrhov."""
    tasks = list(state.tasks)
    task_ids = {task.task_id for task in tasks}
    pending = list(state.pending_proposals)
    known_proposal_ids = {p.proposal_id for p in pending} | {p.proposal_id for p in state.rejected_proposals}
    for proposal in proposals:
        if proposal.category == ImprovementCategory.TECHNICAL:
            task_id = f"tech-{proposal.proposal_id}"
            if task_id in task_ids:
                continue
            title = proposal.title if proposal.title.startswith(TECH_TASK_PREFIX) else f"{TECH_TASK_PREFIX} {proposal.title}"
            tasks.append(
                WipTask(
                    task_id=task_id,
                    title=title,
                    description=proposal.description,
                    status=WipStatus.TODO,
                    files=proposal.files,
                    priority=NORMAL_PRIORITY,
                )
            )
            task_ids.add(task_id)
        elif proposal.proposal_id not in known_proposal_ids:
            pending.append(replace(proposal, accepted=False))
            known_proposal_ids.add(proposal.proposal_id)
    return replace(state, tasks=tuple(tasks), pending_proposals=tuple(pending))


def approve_proposal(state: WipState, proposal_id: str) -> Result[WipState]:
    """Schváli čakajúci návrh vylepšenia na 1 klik a pridá ho ako aktívnu WIP úlohu."""
    target = next((p for p in state.pending_proposals if p.proposal_id == proposal_id), None)
    if target is None:
        return Result.fail(f"Návrh '{proposal_id}' nebol nájdený.", error_code="PROPOSAL_NOT_FOUND")
    remaining = tuple(p for p in state.pending_proposals if p.proposal_id != proposal_id)
    existing_ids = {task.task_id for task in state.tasks}
    task_id = _unique_task_id(existing_ids, f"imp-{target.proposal_id}")
    new_task = WipTask(
        task_id=task_id,
        title=target.title,
        description=target.description,
        status=WipStatus.TODO,
        files=target.files,
        priority=NORMAL_PRIORITY,
    )
    return Result.ok(replace(state, tasks=(*state.tasks, new_task), pending_proposals=remaining))


def reject_proposal(state: WipState, proposal_id: str) -> Result[WipState]:
    """Zamietne čakajúci návrh vylepšenia na 1 klik a presunie ho do zamietnutých."""
    target = next((p for p in state.pending_proposals if p.proposal_id == proposal_id), None)
    if target is None:
        return Result.fail(f"Návrh '{proposal_id}' nebol nájdený.", error_code="PROPOSAL_NOT_FOUND")
    remaining = tuple(p for p in state.pending_proposals if p.proposal_id != proposal_id)
    rejected = (*state.rejected_proposals, replace(target, accepted=False))
    return Result.ok(replace(state, pending_proposals=remaining, rejected_proposals=rejected))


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
            clean_title = task.title[len(PRIORITY_PREFIX):].strip() if task.title.startswith(PRIORITY_PREFIX) else task.title
            updated.append(replace(task, title=clean_title or task.title, priority=NORMAL_PRIORITY))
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
) -> RoundStats:
    """Čisto vypočíta RoundStats porovnaním predchádzajúceho a aktuálneho WIP stavu."""
    prev_map = {task.task_id: task for task in previous_state.tasks}
    done_count = sum(
        1 for t in current_state.tasks
        if t.status == WipStatus.DONE and (t.task_id not in prev_map or prev_map[t.task_id].status != WipStatus.DONE)
    )
    failed_count = sum(
        1 for t in current_state.tasks
        if t.status == WipStatus.TEST_FAILED and (t.task_id not in prev_map or prev_map[t.task_id].status != WipStatus.TEST_FAILED)
    )
    added_tasks = [t for t in current_state.tasks if t.task_id not in prev_map]
    auto_tech_count = sum(1 for t in added_tasks if t.title.startswith(TECH_TASK_PREFIX))
    active_count = sum(1 for t in current_state.tasks if t.status != WipStatus.DONE)
    return RoundStats(
        round_number=round_number if round_number is not None else current_state.round_number,
        done_count=done_count,
        failed_count=failed_count,
        added_count=len(added_tasks),
        auto_tech_count=auto_tech_count,
        active_count=active_count,
    )


def _validate_choice_answer(question: QuestionItem, answer: QuestionAnswer) -> Result[QuestionAnswer]:
    selected = tuple(dict.fromkeys(answer.selected_option_ids))
    if question.question_type == QuestionType.SINGLE_CHOICE and len(selected) > 1:
        return Result.fail(f"Otázka '{question.question_id}' povoľuje najviac jednu možnosť.", "SINGLE_CHOICE_MULTIPLE_SELECTED")
    if question.required and not selected:
        return Result.fail(f"Chýba povinná odpoveď na otázku '{question.question_id}'.", "MISSING_REQUIRED_ANSWER")
    valid_ids = {opt.option_id for opt in question.options}
    if any(opt_id not in valid_ids for opt_id in selected):
        return Result.fail(f"Neplatná možnosť pre otázku '{question.question_id}'.", "INVALID_OPTION")
    return Result.ok(replace(answer, selected_option_ids=selected, comment=sanitize_text(answer.comment)))


def _validate_yes_no_answer(question: QuestionItem, answer: QuestionAnswer) -> Result[QuestionAnswer]:
    if answer.selected_option_ids:
        return Result.fail(f"Otázka '{question.question_id}' typu áno/nie neprijíma ID možností.", "INVALID_OPTION")
    if question.required and answer.yes_no_value is None:
        return Result.fail(f"Chýba povinná odpoveď áno/nie pre '{question.question_id}'.", "MISSING_REQUIRED_ANSWER")
    return Result.ok(replace(answer, comment=sanitize_text(answer.comment)))


def validate_questionnaire_answers(
    questionnaire: Questionnaire,
    answers: Sequence[QuestionAnswer],
    global_comment: str = "",
) -> Result[QuestionnaireSubmission]:
    """Zvaliduje odpovede dotazníka vrátane povinnosti, možností a komentárov."""
    answer_map: dict[str, QuestionAnswer] = {}
    for ans in answers:
        if ans.question_id in answer_map:
            return Result.fail(f"Duplicitná odpoveď na otázku '{ans.question_id}'.", "DUPLICATE_ANSWER")
        answer_map[ans.question_id] = ans
    known_ids = {q.question_id for q in questionnaire.questions}
    for q_id in answer_map:
        if q_id not in known_ids:
            return Result.fail(f"Neznáma otázka dotazníka: '{q_id}'.", "UNKNOWN_QUESTION")

    normalized: list[QuestionAnswer] = []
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
    state: WipState,
    questionnaire: Questionnaire,
    answers: Sequence[QuestionAnswer],
    global_comment: str = "",
) -> Result[WipState]:
    """Zvaliduje a uloží odpovede dotazníka s komentármi do nového WipState."""
    sub_res = validate_questionnaire_answers(questionnaire, answers, global_comment)
    if sub_res.is_fail:
        return Result.fail(sub_res.error or "Neplatný dotazník.", sub_res.error_code or "INVALID_QUESTIONNAIRE")
    submission = sub_res.unwrap()
    filtered = tuple(s for s in state.questionnaire_submissions if s.questionnaire_id != submission.questionnaire_id)
    return Result.ok(replace(state, questionnaire_submissions=(*filtered, submission)))
