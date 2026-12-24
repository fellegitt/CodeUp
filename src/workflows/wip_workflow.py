from __future__ import annotations
#FP: [V3|wf:C] | Orchestrátor WIP fronty, návrhov vylepšení, dotazníka a auto-výberu súborov z aktívnych úloh.
#FD: id=wf.wip | triggers=add_task,toggle_priority,clear_completed,approve_proposal,reject_proposal | inputs=task_id,proposal_id | outputs=Result[WipState]
#FD: id=wf.wip.questionnaire | triggers=save_questionnaire_answers,get_auto_selected_files | inputs=answers,global_comment | outputs=Result[WipState],Result[tuple[str,...]]

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

from src.domain.enums import WipStatus
from src.domain.models_patch import TestResult
from src.domain.models_wip import (
    COMMENT_PREFIX,
    NO_VALUE,
    YES_VALUE,
    QuestionAnswerInput as EngineQuestionAnswer,
    StoredQuestionAnswer as RepoQuestionAnswer,
    VerifyReport,
    WipRoundStats,
    WipTask,
)
from src.domain.result import Result
from src.repositories.wip_repo import WipState as RepoWipState
from src.services.wip_state_engine import (
    WipState as EngineWipState,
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


def select_active_wip_files(wip_state: RepoWipState) -> tuple[str, ...]:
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


def repo_to_engine_state(repo_state: RepoWipState) -> EngineWipState:
    """Prevedie perzistovaný RepoWipState na doménový stavový automat EngineWipState."""
    pending = tuple(p for p in repo_state.improvements if not p.accepted)
    verify = None
    if repo_state.last_verify is not None:
        lv = repo_state.last_verify
        verify = VerifyReport(
            exit_code=lv.exit_code,
            command=lv.command,
            error_output=lv.stderr or lv.stdout,
            duration_sec=lv.duration_sec,
            failed_tests=lv.failed_tests,
        )
    round_num = max((s.round_number for s in repo_state.round_stats), default=0) + 1
    return EngineWipState(
        tasks=repo_state.tasks,
        pending_proposals=pending,
        rejected_proposals=repo_state.rejected_proposals,
        last_verify=verify,
        round_number=round_num,
    )


def engine_to_repo_state(engine_state: EngineWipState, base_repo: RepoWipState) -> RepoWipState:
    """Prevedie EngineWipState späť do perzistovateľného RepoWipState."""
    last_verify = base_repo.last_verify
    if engine_state.last_verify is not None:
        vr = engine_state.last_verify
        last_verify = TestResult(
            command=vr.command or "verify",
            passed=vr.passed,
            exit_code=vr.exit_code,
            duration_sec=vr.duration_sec,
            stdout="",
            stderr=vr.error_output,
            failed_tests=vr.failed_tests,
        )
    return replace(
        base_repo,
        tasks=engine_state.tasks,
        improvements=engine_state.pending_proposals,
        rejected_proposals=engine_state.rejected_proposals,
        last_verify=last_verify,
    )


def _encode_answer(ans: EngineQuestionAnswer) -> RepoQuestionAnswer:
    values = list(ans.selected_option_ids)
    if ans.yes_no_value is not None and not values:
        values.append(YES_VALUE if ans.yes_no_value else NO_VALUE)
    if ans.comment.strip():
        values.append(f"{COMMENT_PREFIX}{ans.comment.strip()}")
    return RepoQuestionAnswer(question_id=ans.question_id, values=tuple(values))


@dataclass(frozen=True, slots=True)
class WipWorkflow:
    """Workflow pre správu WIP úloh, návrhov vylepšení a odpovedí dotazníka."""

    wip_repo: WipRepoProtocol

    def load_state(self) -> Result[RepoWipState]:
        """Načíta stav WIP alebo vráti prázdny stav, ak wip.json ešte neexistuje."""
        res = self.wip_repo.load()
        if res.is_ok:
            return res
        if res.error_code in ("NOT_FOUND", "FILE_NOT_FOUND"):
            return Result.ok(RepoWipState())
        return res

    def add_task(self, task: WipTask) -> Result[RepoWipState]:
        """Pridá novú WIP úlohu a uloží stav."""
        return self._mutate_engine(lambda state: engine_add_task(state, task))

    def toggle_priority(self, task_id: str) -> Result[RepoWipState]:
        """Prepne prioritu úlohy [!] a uloží stav."""
        return self._mutate_engine(lambda state: toggle_task_priority(state, task_id))

    def delete_task(self, task_id: str) -> Result[RepoWipState]:
        """Zmaže úlohu podľa task_id a uloží stav."""
        return self._mutate_engine(lambda state: engine_delete_task(state, task_id))

    def clear_completed(self) -> Result[RepoWipState]:
        """Odstráni dokončené úlohy (status == done) a uloží stav."""
        return self._mutate_engine(lambda state: Result.ok(clear_completed_tasks(state)))

    def approve_proposal(self, proposal_id: str) -> Result[RepoWipState]:
        """Schváli návrh vylepšenia a pridá ho ako WIP úlohu."""
        return self._mutate_engine(lambda state: engine_approve_proposal(state, proposal_id))

    def reject_proposal(self, proposal_id: str) -> Result[RepoWipState]:
        """Zamietne návrh vylepšenia a odstráni ho z čakajúcich návrhov."""
        return self._mutate_engine(lambda state: engine_reject_proposal(state, proposal_id))

    def save_questionnaire_answers(
        self,
        answers: Sequence[EngineQuestionAnswer],
        global_comment: str = "",
    ) -> Result[RepoWipState]:
        """Zvaliduje a uloží odpovede aktívneho dotazníka do wip.json."""
        loaded = self.load_state()
        if loaded.is_fail:
            return loaded
        repo_state = loaded.unwrap()
        if repo_state.questionnaire is None:
            return Result.fail("V stave WIP nie je aktívny žiadny dotazník.", error_code="NO_QUESTIONNAIRE")
        sub_res = validate_questionnaire_answers(repo_state.questionnaire, answers, global_comment=global_comment)
        if sub_res.is_fail:
            return Result.fail(sub_res.error or "Neplatné odpovede.", sub_res.error_code or "INVALID_QUESTIONNAIRE")
        submission = sub_res.unwrap()
        encoded = [_encode_answer(item) for item in submission.answers]
        if submission.global_comment:
            encoded.append(RepoQuestionAnswer(question_id="__global__", values=(submission.global_comment,)))
        updated = replace(repo_state, answers=tuple(encoded))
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
        self, previous: RepoWipState, current: RepoWipState, round_number: int
    ) -> tuple[WipRoundStats, int]:
        """Vypočíta štatistiky kola bez toho, aby GUI vrstva importovala služby."""
        prev_engine = repo_to_engine_state(previous)
        curr_engine = repo_to_engine_state(current)
        next_round = max(1, round_number, curr_engine.round_number)
        return engine_compute_round_stats(prev_engine, curr_engine, next_round), next_round

    def _mutate_engine(
        self, mutator: Callable[[EngineWipState], Result[EngineWipState]]
    ) -> Result[RepoWipState]:
        loaded = self.load_state()
        if loaded.is_fail:
            return loaded
        repo_state = loaded.unwrap()
        engine_state = repo_to_engine_state(repo_state)
        next_res = mutator(engine_state)
        if next_res.is_fail:
            return Result.fail(next_res.error or "Mutácia WIP zlyhala.", next_res.error_code or "WIP_ERROR")
        updated_repo = engine_to_repo_state(next_res.unwrap(), repo_state)
        save_res = self.wip_repo.save(updated_repo)
        if save_res.is_fail:
            return Result.fail(save_res.error or "Uloženie WIP zlyhalo.", save_res.error_code or "IO_ERROR")
        return Result.ok(updated_repo)
