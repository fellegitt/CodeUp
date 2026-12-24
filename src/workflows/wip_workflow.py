from __future__ import annotations
#FP: [V3|wf:C] | Orchestrátor WIP fronty, návrhov vylepšení, dotazníka a auto-výberu súborov z aktívnych úloh.
#FD: id=wf.wip | triggers=add_task,toggle_priority,clear_completed,approve_proposal,reject_proposal | inputs=task_id,proposal_id | outputs=Result[WipState]
#FD: id=wf.wip.questionnaire | triggers=save_questionnaire_answers,get_auto_selected_files | inputs=answers,global_comment | outputs=Result[WipState],Result[tuple[str,...]]

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

from src.domain.enums import WipStatus
from src.domain.models_wip import (
    COMMENT_PREFIX,
    NO_VALUE,
    YES_VALUE,
    QuestionAnswerInput,
    StoredQuestionAnswer,
    WipRoundStats,
    WipState,
    WipTask,
)
from src.domain.result import Result
from src.services.wip_state_engine import (
    add_task as engine_add_task,
    approve_proposal as engine_approve_proposal,
    clear_completed_tasks,
    compute_round_stats as engine_compute_round_stats,
    delete_task as engine_delete_task,
    reject_proposal as engine_reject_proposal,
    toggle_task_priority,
    validate_questionnaire_answers,
)
from src.workflows.protocols import WipRepoProtocol


def select_active_wip_files(wip_state: WipState) -> tuple[str, ...]:
    """Vráti unikátne cesty súborov z aktívnych (nedokončených) WIP úloh."""
    selected: list[str] = []
    seen: set[str] = set()
    for task in wip_state.tasks:
        if task.status == WipStatus.DONE:
            continue
        for rel_path in task.files:
            if rel_path not in seen:
                seen.add(rel_path)
                selected.append(rel_path)
    return tuple(selected)


def _encode_answer(ans: QuestionAnswerInput) -> StoredQuestionAnswer:
    values = list(ans.selected_option_ids)
    if ans.yes_no_value is not None and not values:
        values.append(YES_VALUE if ans.yes_no_value else NO_VALUE)
    if ans.comment.strip():
        values.append(f"{COMMENT_PREFIX}{ans.comment.strip()}")
    return StoredQuestionAnswer(question_id=ans.question_id, values=tuple(values))


@dataclass(frozen=True, slots=True)
class WipWorkflow:
    """Workflow pre správu WIP úloh, návrhov vylepšení a odpovedí dotazníka."""

    wip_repo: WipRepoProtocol

    def load_state(self) -> Result[WipState]:
        """Načíta stav WIP alebo vráti prázdny stav, ak wip.json ešte neexistuje."""
        res = self.wip_repo.load()
        if res.is_ok:
            return res
        if res.error_code in ("NOT_FOUND", "FILE_NOT_FOUND"):
            return Result.ok(WipState())
        return res

    def add_task(self, task: WipTask) -> Result[WipState]:
        """Pridá novú WIP úlohu a uloží stav."""
        return self._mutate_engine(lambda state: engine_add_task(state, task))

    def toggle_priority(self, task_id: str) -> Result[WipState]:
        """Prepne prioritu úlohy [!] a uloží stav."""
        return self._mutate_engine(lambda state: toggle_task_priority(state, task_id))

    def delete_task(self, task_id: str) -> Result[WipState]:
        """Zmaže úlohu podľa task_id a uloží stav."""
        return self._mutate_engine(lambda state: engine_delete_task(state, task_id))

    def clear_completed(self) -> Result[WipState]:
        """Odstráni dokončené úlohy (status == done) a uloží stav."""
        return self._mutate_engine(lambda state: Result.ok(clear_completed_tasks(state)))

    def approve_proposal(self, proposal_id: str) -> Result[WipState]:
        """Schváli návrh vylepšenia a pridá ho ako WIP úlohu."""
        return self._mutate_engine(lambda state: engine_approve_proposal(state, proposal_id))

    def reject_proposal(self, proposal_id: str) -> Result[WipState]:
        """Zamietne návrh vylepšenia a odstráni ho z čakajúcich návrhov."""
        return self._mutate_engine(lambda state: engine_reject_proposal(state, proposal_id))

    def save_questionnaire_answers(
        self,
        answers: Sequence[QuestionAnswerInput],
        global_comment: str = "",
    ) -> Result[WipState]:
        """Zvaliduje a uloží odpovede aktívneho dotazníka do wip.json."""
        loaded = self.load_state()
        if loaded.is_fail:
            return loaded
        wip_state = loaded.unwrap()
        if wip_state.questionnaire is None:
            return Result.fail("V stave WIP nie je aktívny žiadny dotazník.", error_code="NO_QUESTIONNAIRE")
        sub_res = validate_questionnaire_answers(wip_state.questionnaire, answers, global_comment=global_comment)
        if sub_res.is_fail:
            return Result.fail(sub_res.error or "Neplatné odpovede.", sub_res.error_code or "INVALID_QUESTIONNAIRE")
        submission = sub_res.unwrap()
        encoded = [_encode_answer(item) for item in submission.answers]
        if submission.global_comment:
            encoded.append(StoredQuestionAnswer(question_id="__global__", values=(submission.global_comment,)))
        filtered = tuple(s for s in wip_state.questionnaire_submissions if s.questionnaire_id != submission.questionnaire_id)
        updated = replace(wip_state, answers=tuple(encoded), questionnaire_submissions=(*filtered, submission))
        save_res = self.wip_repo.save(updated)
        if save_res.is_fail:
            return Result.fail(save_res.error or "Uloženie odpovedí zlyhalo.", save_res.error_code or "IO_ERROR")
        return Result.ok(updated)

    def get_auto_selected_files(self) -> Result[tuple[str, ...]]:
        """Vráti unikátne cesty súborov z aktívnych (nedokončených) WIP úloh."""
        loaded = self.load_state()
        if loaded.is_fail:
            return Result.fail(loaded.error or "Chyba načítania WIP.", loaded.error_code or "WIP_ERROR")
        return Result.ok(select_active_wip_files(loaded.unwrap()))

    def compute_round_stats(
        self, previous: WipState, current: WipState, round_number: int
    ) -> tuple[WipRoundStats, int]:
        """Vypočíta štatistiky kola bez toho, aby GUI vrstva importovala služby."""
        next_round = max(1, round_number, current.round_number)
        return engine_compute_round_stats(previous, current, next_round), next_round

    def _mutate_engine(
        self, mutator: Callable[[WipState], Result[WipState]]
    ) -> Result[WipState]:
        loaded = self.load_state()
        if loaded.is_fail:
            return loaded
        wip_state = loaded.unwrap()
        next_res = mutator(wip_state)
        if next_res.is_fail:
            return Result.fail(next_res.error or "Mutácia WIP zlyhala.", next_res.error_code or "WIP_ERROR")
        updated = next_res.unwrap()
        save_res = self.wip_repo.save(updated)
        if save_res.is_fail:
            return Result.fail(save_res.error or "Uloženie WIP zlyhalo.", save_res.error_code or "IO_ERROR")
        return Result.ok(updated)
