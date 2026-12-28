from __future__ import annotations
#FP: [V3|test:C] | Unit testy pre Test-Gated WIP automat, RoundStats, dotazník a command_runner.

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.domain.enums import ImprovementCategory, QuestionType, WipStatus, WipTaskStatus
from src.domain.models_wip import (
    HIGH_PRIORITY,
    NORMAL_PRIORITY,
    ImprovementProposal,
    QuestionAnswerInput as QuestionAnswer,
    QuestionItem,
    QuestionOption,
    Questionnaire,
    VerifyReport,
    WipEngineState,
    WipEngineTask,
    WipState,
    WipTask,
)
from src.services.command_runner import compact_error_output, extract_failed_tests, run_command, run_commands
from src.services.wip_state_engine import (
    add_task,
    advance_round,
    apply_ai_task_action,
    apply_engine_round,
    apply_improvement_proposals,
    apply_verify_report,
    approve_proposal,
    build_verify_report,
    clear_completed_tasks,
    compute_round_stats,
    is_high_priority,
    reject_proposal,
    request_task_completion,
    save_questionnaire_answers,
    toggle_task_priority,
    validate_questionnaire_answers,
)


def _sample_questionnaire() -> Questionnaire:
    return Questionnaire(
        questionnaire_id="q-arch",
        title="Upresnenie požiadaviek",
        questions=(
            QuestionItem(
                question_id="q1",
                prompt="Vyberte cieľový formát:",
                question_type=QuestionType.SINGLE_CHOICE,
                options=(
                    QuestionOption("json", "JSON"),
                    QuestionOption("toml", "TOML"),
                ),
                required=True,
            ),
            QuestionItem(
                question_id="q2",
                prompt="Vyberte doplnkové moduly:",
                question_type=QuestionType.MULTIPLE_CHOICE,
                options=(
                    QuestionOption("cli", "CLI"),
                    QuestionOption("gui", "GUI"),
                ),
                required=False,
            ),
            QuestionItem(
                question_id="q3",
                prompt="Povoliť prísne typy?",
                question_type=QuestionType.YES_NO,
                required=True,
            ),
        ),
    )


def test_test_gated_wip_never_sets_done_directly() -> None:
    initial = WipState(tasks=(WipTask(task_id="t1", title="Implementovať modul", status=WipStatus.IN_PROGRESS),))

    completed_req = request_task_completion(initial, "t1").unwrap()
    assert initial.tasks[0].status == WipStatus.IN_PROGRESS
    assert completed_req.tasks[0].status == WipStatus.AWAITING_TEST

    via_done = apply_ai_task_action(initial, "t1", "done").unwrap()
    assert via_done.tasks[0].status == WipStatus.AWAITING_TEST

    added_done = add_task(initial, WipTask(task_id="t2", title="AI úloha", status=WipStatus.DONE)).unwrap()
    assert added_done.tasks[1].status == WipStatus.AWAITING_TEST


def test_ai_task_action_transitions_and_errors() -> None:
    state = WipState(
        tasks=(
            WipTask(task_id="t1", title="Prvá", status=WipStatus.TODO),
            WipTask(task_id="t2", title="Hotová", status=WipStatus.DONE),
        )
    )
    started = apply_ai_task_action(state, "t1", "start").unwrap()
    assert started.tasks[0].status == WipStatus.IN_PROGRESS

    assert apply_ai_task_action(state, "missing", "complete").error_code == "TASK_NOT_FOUND"
    assert apply_ai_task_action(state, "t1", "fly").error_code == "UNKNOWN_AI_ACTION"
    assert apply_ai_task_action(state, "t2", "complete").error_code == "INVALID_TRANSITION"


def test_apply_verify_report_success_and_failure() -> None:
    state = WipState(
        tasks=(
            WipTask(task_id="t1", title="Čakajúca", status=WipStatus.AWAITING_TEST),
            WipTask(task_id="t2", title="Rozpracovaná", status=WipStatus.IN_PROGRESS),
        )
    )
    long_error = "\n".join(f"Riadok chyby {i}" for i in range(30))
    failed_state = apply_verify_report(
        state,
        VerifyReport(exit_code=1, command="pytest -q", error_output=long_error),
    )
    assert state.tasks[0].status == WipStatus.AWAITING_TEST
    assert failed_state.tasks[0].status == WipStatus.TEST_FAILED
    assert failed_state.tasks[1].status == WipStatus.IN_PROGRESS
    assert failed_state.last_verify is not None
    assert "skrátených" in failed_state.last_verify.error_output
    assert failed_state.tasks[0].last_error == failed_state.last_verify.error_output

    retried = request_task_completion(failed_state, "t1").unwrap()
    passed_state = apply_verify_report(retried, VerifyReport(exit_code=0, command="pytest -q"))
    assert passed_state.tasks[0].status == WipStatus.DONE
    assert passed_state.tasks[0].last_error == ""
    assert passed_state.last_verify is not None
    assert passed_state.last_verify.passed is True


def test_improvement_proposals_keep_all_pending_until_approved() -> None:
    proposals = (
        ImprovementProposal("p1", "Pridať cache", "Optimalizovať lookup", ImprovementCategory.TECHNICAL, ("src/a.py",)),
        ImprovementProposal("p2", "Zlepšiť farby", "Vyšší kontrast", ImprovementCategory.UI_UX),
        ImprovementProposal("p3", "Rýchlejší flow", "Skrátiť kroky", ImprovementCategory.WORKFLOW),
        ImprovementProposal("p4", "Zjednodušiť API", "Menej parametrov", ImprovementCategory.SIMPLICITY),
    )
    state = apply_improvement_proposals(WipState(), proposals)
    assert state.tasks == ()
    assert [p.proposal_id for p in state.pending_proposals] == ["p1", "p2", "p3", "p4"]

    approved = approve_proposal(state, "p2").unwrap()
    assert len(approved.tasks) == 1
    assert approved.tasks[0].title == "Zlepšiť farby"
    assert approved.tasks[0].status == WipStatus.TODO
    assert [p.proposal_id for p in approved.pending_proposals] == ["p1", "p3", "p4"]

    rejected = reject_proposal(approved, "p3").unwrap()
    assert [p.proposal_id for p in rejected.pending_proposals] == ["p1", "p4"]
    assert [p.proposal_id for p in rejected.rejected_proposals] == ["p3"]
    assert approve_proposal(rejected, "unknown").error_code == "PROPOSAL_NOT_FOUND"
    assert reject_proposal(rejected, "unknown").error_code == "PROPOSAL_NOT_FOUND"


def test_priority_toggle_clear_completed_and_round_stats() -> None:
    prev = WipState(
        tasks=(
            WipTask(task_id="t1", title="Krok 1", status=WipStatus.AWAITING_TEST),
            WipTask(task_id="t2", title="Krok 2", status=WipStatus.AWAITING_TEST),
            WipTask(task_id="t3", title="Krok 3", status=WipStatus.TODO),
        ),
        round_number=1,
    )
    toggled = toggle_task_priority(prev, "t3").unwrap()
    assert is_high_priority(toggled.tasks[2]) is True
    assert toggled.tasks[2].title == "[!] Krok 3"
    untoggled = toggle_task_priority(toggled, "t3").unwrap()
    assert is_high_priority(untoggled.tasks[2]) is False
    assert untoggled.tasks[2].title == "Krok 3"
    assert toggle_task_priority(prev, "missing").error_code == "TASK_NOT_FOUND"

    after_verify = apply_verify_report(prev, VerifyReport(exit_code=0, command="pytest"))
    after_props = apply_improvement_proposals(
        after_verify,
        (ImprovementProposal("pt1", "Refaktor", "Čistejší kód", ImprovementCategory.TECHNICAL),),
    )
    after_add = add_task(after_props, WipTask(task_id="t4", title="Nová manuálna úloha")).unwrap()
    next_round = advance_round(after_add)

    stats = compute_round_stats(prev, next_round)
    assert stats.round_number == 2
    assert stats.done_count == 2
    assert stats.failed_count == 0
    assert stats.added_count == 1
    assert stats.auto_tech_count == 0
    assert stats.active_count == 2
    assert [p.proposal_id for p in next_round.pending_proposals] == ["pt1"]

    cleared = clear_completed_tasks(next_round)
    assert all(task.status != WipStatus.DONE for task in cleared.tasks)
    assert len(cleared.tasks) == 2


def test_questionnaire_validation_and_saving_with_comments() -> None:
    questionnaire = _sample_questionnaire()
    valid_answers = (
        QuestionAnswer("q1", selected_option_ids=("json",), comment="Preferujem čitateľný formát\r\n"),
        QuestionAnswer("q2", selected_option_ids=("cli", "cli", "gui"), comment="Oba moduly"),
        QuestionAnswer("q3", yes_no_value=True, comment="Áno, prísne mypy"),
    )
    saved = save_questionnaire_answers(WipState(), questionnaire, valid_answers, "Globálny komentár\r\n").unwrap()
    assert len(saved.questionnaire_submissions) == 1
    sub = saved.questionnaire_submissions[0]
    assert sub.global_comment == "Globálny komentár"
    assert sub.answers[0].comment == "Preferujem čitateľný formát"
    assert sub.answers[1].selected_option_ids == ("cli", "gui")

    optional_omitted = validate_questionnaire_answers(
        questionnaire,
        (
            QuestionAnswer("q1", selected_option_ids=("toml",)),
            QuestionAnswer("q3", yes_no_value=False),
        ),
    )
    assert optional_omitted.is_ok

    missing_req = validate_questionnaire_answers(questionnaire, (QuestionAnswer("q1", selected_option_ids=("json",)),))
    assert missing_req.error_code == "MISSING_REQUIRED_ANSWER"

    multi_single = validate_questionnaire_answers(
        questionnaire,
        (
            QuestionAnswer("q1", selected_option_ids=("json", "toml")),
            QuestionAnswer("q3", yes_no_value=True),
        ),
    )
    assert multi_single.error_code == "SINGLE_CHOICE_MULTIPLE_SELECTED"

    bad_opt = validate_questionnaire_answers(
        questionnaire,
        (
            QuestionAnswer("q1", selected_option_ids=("yaml",)),
            QuestionAnswer("q3", yes_no_value=True),
        ),
    )
    assert bad_opt.error_code == "INVALID_OPTION"

    dup_q = validate_questionnaire_answers(
        questionnaire,
        (
            QuestionAnswer("q1", selected_option_ids=("json",)),
            QuestionAnswer("q1", selected_option_ids=("toml",)),
        ),
    )
    assert dup_q.error_code == "DUPLICATE_ANSWER"

    unknown_q = validate_questionnaire_answers(
        questionnaire,
        (
            QuestionAnswer("q1", selected_option_ids=("json",)),
            QuestionAnswer("q3", yes_no_value=True),
            QuestionAnswer("q999", yes_no_value=False),
        ),
    )
    assert unknown_q.error_code == "UNKNOWN_QUESTION"


def test_command_runner_success_failure_timeout_and_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    captured_kwargs: dict[str, object] = {}

    def _fake_ok(*args: object, **kwargs: object) -> SimpleNamespace:
        captured_kwargs.update(kwargs)
        return SimpleNamespace(returncode=0, stdout="2 passed\r\n", stderr="")

    monkeypatch.setattr(subprocess, "run", _fake_ok)
    ok_res = run_command(["pytest", "-q"], cwd=tmp_path)
    assert ok_res.is_ok
    assert ok_res.unwrap().passed is True
    assert ok_res.unwrap().exit_code == 0
    assert captured_kwargs["capture_output"] is True
    assert captured_kwargs["text"] is True
    assert captured_kwargs["encoding"] == "utf-8"
    assert captured_kwargs["errors"] == "replace"
    assert captured_kwargs["timeout"] == 120

    def _fake_fail(*args: object, **kwargs: object) -> SimpleNamespace:
        noise = "\n".join(f"trace {idx}" for idx in range(30))
        return SimpleNamespace(returncode=1, stdout=f"{noise}\nFAILED tests/test_x.py::test_one - AssertionError", stderr="Chyba")

    monkeypatch.setattr(subprocess, "run", _fake_fail)
    fail_res = run_command("pytest tests/test_x.py", cwd=tmp_path)
    assert fail_res.is_ok
    test_res = fail_res.unwrap()
    assert test_res.passed is False
    assert test_res.exit_code == 1
    assert test_res.failed_tests == ("tests/test_x.py::test_one",)
    assert "skrátených" in test_res.stderr
    report = build_verify_report((test_res,))
    assert report.exit_code == 1
    assert report.failed_tests == ("tests/test_x.py::test_one",)

    def _fake_timeout(*args: object, **kwargs: object) -> SimpleNamespace:
        raise subprocess.TimeoutExpired(cmd="pytest", timeout=5, output=b"zachyteny vystup", stderr=b"cas vyprsal")

    monkeypatch.setattr(subprocess, "run", _fake_timeout)
    timeout_res = run_command("pytest", cwd=tmp_path, timeout_sec=5)
    assert timeout_res.is_fail
    assert timeout_res.error_code == "COMMAND_TIMEOUT"
    assert "zachyteny vystup" in (timeout_res.error or "")

    def _fake_missing(*args: object, **kwargs: object) -> SimpleNamespace:
        raise FileNotFoundError("neexistujuci_binar")

    monkeypatch.setattr(subprocess, "run", _fake_missing)
    missing_res = run_command("neexistujuci_binar", cwd=tmp_path)
    assert missing_res.is_fail
    assert missing_res.error_code == "COMMAND_NOT_FOUND"

    assert run_command("", cwd=tmp_path).error_code == "EMPTY_COMMAND"
    assert run_command("pytest", cwd=tmp_path / "missing_dir").error_code == "INVALID_CWD"
    assert run_command("pytest", timeout_sec=0).error_code == "INVALID_TIMEOUT"
    assert run_commands(("neexistujuci_binar",), cwd=tmp_path).error_code == "COMMAND_NOT_FOUND"
    assert extract_failed_tests("FAILED tests/a.py::t1 - err\nERROR tests/b.py::t2") == (
        "tests/a.py::t1",
        "tests/b.py::t2",
    )
    compacted = compact_error_output("\n".join(f"L{i}" for i in range(25)), "", max_lines=6, max_chars=200)
    assert len(compacted) <= 200
    assert "skrátených" in compacted


def test_engine_merge_preserves_user_metadata_unless_explicitly_overwritten() -> None:
    initial = WipEngineState(
        tasks=(
            WipEngineTask(
                id="T1",
                title="Pôvodná úloha",
                status=WipTaskStatus.IN_PROGRESS,
                done_criteria="Prejdú unit testy",
                files=("src/a.py",),
                priority=HIGH_PRIORITY,
            ),
        )
    )
    delta_keep = (
        WipEngineTask(
            id="T1",
            title="Aktualizovaná úloha",
            status=WipTaskStatus.IN_PROGRESS,
            done_criteria="",
            files=(),
            priority=NORMAL_PRIORITY,
        ),
    )
    kept = apply_engine_round(initial, "sess-1", 1, task_updates=delta_keep).unwrap().state
    task = kept.tasks[0]
    assert task.title == "Aktualizovaná úloha"
    assert task.priority == HIGH_PRIORITY
    assert task.done_criteria == "Prejdú unit testy"
    assert task.files == ("src/a.py",)

    delta_overwrite = (
        WipEngineTask(
            id="T1",
            title="Prepísaná úloha",
            status=WipTaskStatus.IN_PROGRESS,
            done_criteria="Nové kritérium",
            files=("src/b.py",),
            priority=HIGH_PRIORITY,
        ),
    )
    overwritten = apply_engine_round(kept, "sess-1", 2, task_updates=delta_overwrite).unwrap().state
    assert overwritten.tasks[0].done_criteria == "Nové kritérium"
    assert overwritten.tasks[0].files == ("src/b.py",)
    assert overwritten.tasks[0].priority == HIGH_PRIORITY


def test_engine_verify_report_distinguishes_unconfigured_failed_and_passed() -> None:
    base = WipEngineState(
        tasks=(
            WipEngineTask(
                id="T1",
                title="Overiť WIP",
                status=WipTaskStatus.IN_PROGRESS,
                files=("src/services/wip_state_engine.py",),
            ),
        )
    )
    no_tests = apply_engine_round(
        base,
        "sess-v",
        1,
        task_updates=(WipEngineTask(id="T1", title="Overiť WIP", status=WipTaskStatus.DONE),),
        tests_configured=False,
        tests_run_count=0,
        test_exit_code=None,
    ).unwrap().state
    assert no_tests.tasks[0].status == WipTaskStatus.AWAITING_TEST
    assert no_tests.pending_repair is None
    assert no_tests.last_verify_error == ""

    failed_1 = apply_engine_round(
        no_tests,
        "sess-v",
        2,
        task_updates=(WipEngineTask(id="T1", title="Overiť WIP", status=WipTaskStatus.DONE),),
        tests_configured=True,
        tests_run_count=1,
        test_exit_code=1,
        verify_command="pytest -q",
        verify_error="FAILED tests/test_x.py::test_a",
    ).unwrap().state
    assert failed_1.tasks[0].status == WipTaskStatus.TEST_FAILED
    assert failed_1.pending_repair is not None
    assert failed_1.pending_repair.error_code == "TEST_FAILED"
    assert failed_1.pending_repair.affected_files == ("src/services/wip_state_engine.py",)
    assert failed_1.pending_repair.attempt_count == 1

    failed_2 = apply_engine_round(
        failed_1,
        "sess-v",
        3,
        task_updates=(WipEngineTask(id="T1", title="Overiť WIP", status=WipTaskStatus.DONE),),
        tests_configured=True,
        tests_run_count=1,
        test_exit_code=1,
        verify_command="pytest -q",
        verify_error="FAILED tests/test_x.py::test_a",
    ).unwrap().state
    assert failed_2.pending_repair is not None
    assert failed_2.pending_repair.attempt_count == 2

    passed_outcome = apply_engine_round(
        failed_2,
        "sess-v",
        4,
        task_updates=(WipEngineTask(id="T1", title="Overiť WIP", status=WipTaskStatus.DONE),),
        tests_configured=True,
        tests_run_count=1,
        test_exit_code=0,
        verify_command="pytest -q",
    ).unwrap()
    assert passed_outcome.state.tasks[0].status == WipTaskStatus.DONE
    assert passed_outcome.state.pending_repair is None
    assert passed_outcome.repaired_test_failed_ids == ("T1",)
    assert is_high_priority(WipTask(task_id="hp", title="[!] Priorita")) is True
