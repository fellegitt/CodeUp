from __future__ import annotations
#FP: [V3|test:C] | Deterministické unit testy pre WIP engine v2, Test-Gated done, anti-stagnáciu, kompakciu a wip_compiler.

from pathlib import Path

from src.domain.constants import STAGNATION_LOCK_MARKER
from src.domain.enums import DeltaQuestionType, IdeaCategory, WipTaskStatus
from src.domain.models_wip import (
    WipEngineState,
    WipEngineTask,
    WipFileNote,
    WipIdea,
    WipQuestion,
)
from src.repositories.wip_repo import WipStateRepository
from src.services.repair_planner import compute_error_hash
from src.services.wip_compiler import compile_wip_txt
from src.domain.models_wip import VerifyReport
from src.services.wip_state_engine import (
    apply_engine_round,
    apply_verify_report_to_engine,
    manually_close_awaiting_test,
    resolve_verify_task_status,
)


def _task(
    task_id: str,
    title: str = "Úloha",
    status: WipTaskStatus = WipTaskStatus.PENDING,
    parent: str = "",
    priority: int = 1,
    files: tuple[str, ...] = (),
    note: str = "",
) -> WipEngineTask:
    return WipEngineTask(
        id=task_id,
        title=title,
        status=status,
        parent=parent,
        priority=priority,
        done_criteria="Prejdú relevantné unit testy.",
        files=files,
        note=note,
    )


def test_done_without_tests_goes_to_awaiting_test_and_can_close_manually() -> None:
    state = WipEngineState(tasks=(_task("t-1", "Implementácia bez testov"),))
    res = apply_engine_round(
        state,
        session="s1",
        round_number=1,
        task_updates=(_task("t-1", "Implementácia bez testov", status=WipTaskStatus.DONE),),
        has_code_changes=True,
        tests_configured=False,
        tests_run_count=0,
        test_exit_code=None,
    )
    assert res.is_ok
    outcome = res.unwrap()
    assert outcome.state.tasks[0].status == WipTaskStatus.AWAITING_TEST
    assert outcome.closed_task_ids == ()

    closed_res = manually_close_awaiting_test(outcome.state, "t-1")
    assert closed_res.is_ok
    assert closed_res.unwrap().tasks[0].status == WipTaskStatus.DONE


def test_test_failed_requires_new_done_proposal_and_green_tests() -> None:
    state = WipEngineState(tasks=(_task("t-1", "Oprava modulu"),))
    fail_res = apply_engine_round(
        state,
        session="s1",
        round_number=1,
        task_updates=(_task("t-1", "Oprava modulu", status=WipTaskStatus.DONE),),
        has_code_changes=True,
        tests_configured=True,
        tests_run_count=2,
        test_exit_code=1,
        verify_error="AssertionError: očakávaná hodnota 1",
    )
    assert fail_res.is_ok
    failed_state = fail_res.unwrap().state
    assert failed_state.tasks[0].status == WipTaskStatus.TEST_FAILED

    retry_no_done = apply_engine_round(
        failed_state,
        session="s1",
        round_number=2,
        task_updates=(_task("t-1", "Oprava modulu", status=WipTaskStatus.IN_PROGRESS),),
        has_code_changes=True,
        tests_configured=True,
        tests_run_count=2,
        test_exit_code=0,
    )
    assert retry_no_done.is_ok
    assert retry_no_done.unwrap().state.tasks[0].status != WipTaskStatus.DONE

    pass_res = apply_engine_round(
        retry_no_done.unwrap().state,
        session="s1",
        round_number=3,
        task_updates=(_task("t-1", "Oprava modulu", status=WipTaskStatus.DONE),),
        has_code_changes=True,
        tests_configured=True,
        tests_run_count=2,
        test_exit_code=0,
    )
    assert pass_res.is_ok
    pass_outcome = pass_res.unwrap()
    assert pass_outcome.state.tasks[0].status == WipTaskStatus.DONE
    assert pass_outcome.closed_task_ids == ("t-1",)


def test_split_parent_resets_stagnation_counter() -> None:
    state = WipEngineState(
        stagnation_rounds=1,
        tasks=(_task("t-parent", "Veľká úloha"),),
    )
    res = apply_engine_round(
        state,
        session="s1",
        round_number=1,
        task_updates=(_task("t-child-1", "Podúloha 1", parent="t-parent"),),
        has_code_changes=True,
    )
    assert res.is_ok
    outcome = res.unwrap()
    assert outcome.split_parent_ids == ("t-parent",)
    assert outcome.state.stagnation_rounds == 0
    assert not outcome.stagnation_locked


def test_stagnation_lock_triggers_after_two_code_rounds_without_progress() -> None:
    state = WipEngineState(tasks=(_task("t-1", "Prioritná úloha", priority=3),))
    r1 = apply_engine_round(
        state,
        session="s1",
        round_number=1,
        has_code_changes=True,
    )
    assert r1.is_ok
    assert r1.unwrap().state.stagnation_rounds == 1
    assert not r1.unwrap().stagnation_locked

    r2 = apply_engine_round(
        r1.unwrap().state,
        session="s1",
        round_number=2,
        has_code_changes=True,
    )
    assert r2.is_ok
    locked_outcome = r2.unwrap()
    assert locked_outcome.state.stagnation_rounds == 2
    assert locked_outcome.stagnation_locked

    compiled = compile_wip_txt(locked_outcome.state)
    assert compiled.startswith(f"## {STAGNATION_LOCK_MARKER}")


def test_need_files_limit_allows_two_consecutive_and_blocks_third() -> None:
    state = WipEngineState(tasks=(_task("t-1", "Čaká na súbory"),))
    r1 = apply_engine_round(state, session="s1", round_number=1, need_files=("src/a.py",))
    assert r1.is_ok
    assert r1.unwrap().state.consecutive_need_files_rounds == 1
    assert r1.unwrap().state.stagnation_rounds == 0

    r2 = apply_engine_round(r1.unwrap().state, session="s1", round_number=2, need_files=("src/b.py",))
    assert r2.is_ok
    assert r2.unwrap().state.consecutive_need_files_rounds == 2
    assert r2.unwrap().state.stagnation_rounds == 0

    r3 = apply_engine_round(r2.unwrap().state, session="s1", round_number=3, need_files=("src/c.py",))
    assert r3.is_fail
    assert r3.error_code == "NEED_FILES_LIMIT_EXCEEDED"


def test_duplicate_round_blocked_after_reload_from_wip_state_json(tmp_path: Path) -> None:
    repo = WipStateRepository(project_root=tmp_path)
    initial = WipEngineState(tasks=(_task("t-1", "Test perzistencie"),))
    r1 = apply_engine_round(
        initial,
        session="sess-abc",
        round_number=7,
        task_updates=(_task("t-1", "Test perzistencie", status=WipTaskStatus.DONE),),
        has_code_changes=True,
        tests_configured=True,
        tests_run_count=1,
        test_exit_code=0,
        summary="Dokončená úloha t-1.",
    )
    assert r1.is_ok
    save_res = repo.save_state(r1.unwrap().state)
    assert save_res.is_ok

    reloaded_res = repo.load_state()
    assert reloaded_res.is_ok
    reloaded = reloaded_res.unwrap()
    assert reloaded.active_session == "sess-abc"
    assert reloaded.current_round == 7
    assert "sess-abc:7" in reloaded.applied_rounds

    dup = apply_engine_round(reloaded, session="sess-abc", round_number=7, has_code_changes=True)
    assert dup.is_fail
    assert dup.error_code == "DUPLICATE_ROUND"


def test_local_compaction_preserves_open_tasks_questions_and_key_lessons() -> None:
    done_tasks = tuple(_task(f"done-{i}", f"Dokončená úloha {i} " + ("x" * 150), status=WipTaskStatus.DONE) for i in range(40))
    open_task = _task("open-1", "Otvorená prioritná úloha", status=WipTaskStatus.IN_PROGRESS, priority=5, files=("src/core.py",))
    notes = tuple(WipFileNote(path=f"src/mod_{i}.py", note="dlhšia poznámka " * 25) for i in range(30))
    lessons = tuple(f"Poučenie číslo {i} pre budúce kolá." for i in range(25))
    question = WipQuestion(
        question_id="q-1",
        prompt="Zachovať spätnú kompatibilitu?",
        question_type=DeltaQuestionType.YES_NO,
    )
    state = WipEngineState(
        active_session="sess-compact",
        current_round=12,
        tasks=(*done_tasks, open_task),
        file_notes=notes,
        lessons=lessons,
        questions=(question,),
    )
    res = apply_engine_round(
        state,
        session="sess-compact",
        round_number=13,
        max_tokens=1500,
    )
    assert res.is_ok
    outcome = res.unwrap()
    assert outcome.compaction_record is not None
    assert outcome.compaction_record.event_type == "wip_compaction"
    assert outcome.compaction_record.archived_done_tasks == 40
    assert outcome.compaction_record.tokens_before > outcome.compaction_record.tokens_after

    remaining_ids = {task.id for task in outcome.state.tasks}
    assert "open-1" in remaining_ids
    assert all(f"done-{i}" not in remaining_ids for i in range(40))
    assert any(q.question_id == "q-1" for q in outcome.state.questions)
    assert "Poučenie číslo 24 pre budúce kolá." in outcome.state.lessons


def test_compiled_wip_txt_contains_all_required_sections(tmp_path: Path) -> None:
    state = WipEngineState(
        active_session="sess-1",
        current_round=4,
        applied_rounds=("sess-1:3", "sess-1:4"),
        tasks=(
            _task("t-open", "Otvorená úloha", status=WipTaskStatus.IN_PROGRESS, priority=2, files=("src/app.py",)),
            _task("t-done", "Hotová úloha", status=WipTaskStatus.DONE),
        ),
        file_notes=(WipFileNote(path="src/app.py", note="Hlavný vstup aplikácie."),),
        lessons=("Nikdy nemeniť test_command cez AI deltu.",),
        questions=(WipQuestion(question_id="q-1", prompt="Použiť tmavú tému?", question_type=DeltaQuestionType.YES_NO),),
        ideas=(WipIdea(idea_id="i-1", title="Zjednotiť helpery", description="Menej duplicity", category=IdeaCategory.ZJEDNODUSENIE),),
        last_summary="Overený nový WIP kompilátor.",
    )
    text = compile_wip_txt(state)
    for header in ("## SESSION", "## OPEN_TASKS", "## COMPLETED_TASKS", "## FILE_NOTES", "## LESSONS", "## QUESTIONS", "## IDEAS"):
        assert header in text

    repo = WipStateRepository(project_root=tmp_path)
    assert repo.save_wip_txt(text).is_ok
    loaded = repo.load_wip_txt()
    assert loaded.is_ok
    assert loaded.unwrap() == text


def test_compiled_wip_txt_omits_empty_sections_and_duplicate_error() -> None:
    from src.domain.models_wip import PendingRepair

    repair = PendingRepair(
        error_code="TEST_FAILED",
        error_message="AssertionError: boom",
        affected_files=("src/app.py",),
        error_hash="abc123",
        attempt_count=1,
    )
    state = WipEngineState(
        active_session="sess-2",
        current_round=2,
        last_verify_exit_code=1,
        last_verify_error="AssertionError: boom",
        pending_repair=repair,
    )
    text = compile_wip_txt(state)
    assert "## PRIORITY_REPAIR" in text
    assert text.count("AssertionError: boom") == 1
    assert "see ## PRIORITY_REPAIR" in text
    for empty_header in ("## COMPLETED_TASKS", "## FILE_NOTES", "## LESSONS", "## QUESTIONS", "## IDEAS"):
        assert empty_header not in text


def test_unified_verify_transition_for_engine_state() -> None:
    assert resolve_verify_task_status(WipTaskStatus.AWAITING_TEST, True) == WipTaskStatus.DONE
    assert resolve_verify_task_status(WipTaskStatus.AWAITING_TEST, False) == WipTaskStatus.TEST_FAILED
    assert resolve_verify_task_status(WipTaskStatus.TEST_FAILED, True) == WipTaskStatus.TEST_FAILED
    assert (
        resolve_verify_task_status(WipTaskStatus.TEST_FAILED, True, close_test_failed_on_pass=True)
        == WipTaskStatus.DONE
    )

    state = WipEngineState(
        tasks=(
            _task("t-await", "Čaká na test", status=WipTaskStatus.AWAITING_TEST, files=("src/a.py",)),
            _task("t-prog", "Rozpracovaná", status=WipTaskStatus.IN_PROGRESS),
        )
    )
    unchanged = apply_verify_report_to_engine(
        state,
        VerifyReport(exit_code=1, error_output="žiadne testy"),
        tests_configured=False,
    )
    assert unchanged == state

    failed = apply_verify_report_to_engine(
        state,
        VerifyReport(
            exit_code=1,
            command="pytest -q",
            error_output="AssertionError: x != y",
            failed_tests=("tests/test_a.py::test_fail",),
        ),
    )
    assert failed.tasks[0].status == WipTaskStatus.TEST_FAILED
    assert failed.tasks[1].status == WipTaskStatus.IN_PROGRESS
    assert failed.pending_repair is not None
    assert failed.pending_repair.error_code == "TEST_FAILED"
    assert failed.pending_repair.affected_files == ("tests/test_a.py", "src/a.py")
    assert len(failed.pending_repair.error_hash) == 16
    assert failed.pending_repair.error_hash == compute_error_hash("TEST_FAILED", "AssertionError: x != y")
    assert failed.pending_repair.attempt_count == 1

    failed_again = apply_verify_report_to_engine(
        failed,
        VerifyReport(
            exit_code=1,
            command="pytest -q",
            error_output="AssertionError: x != y",
            failed_tests=("tests/test_a.py::test_fail",),
        ),
    )
    assert failed_again.pending_repair is not None
    assert failed_again.pending_repair.error_hash == failed.pending_repair.error_hash
    assert failed_again.pending_repair.attempt_count == 2

    passed = apply_verify_report_to_engine(failed_again, VerifyReport(exit_code=0, command="pytest -q"))
    assert passed.tasks[0].status == WipTaskStatus.DONE
    assert passed.pending_repair is None
    assert passed.last_verify_exit_code == 0
