from __future__ import annotations
#FP: [V3|test:C] | Unit testy pre Test-Gated WIP engine (WipEngineState), pending_need_files a command_runner.

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.domain.enums import WipTaskStatus
from src.domain.models_wip import (
    HIGH_PRIORITY,
    NORMAL_PRIORITY,
    VerifyReport,
    WipEngineState,
    WipEngineTask,
)
from src.services.command_runner import compact_error_output, extract_failed_tests, run_command, run_commands
from src.services.wip_state_engine import (
    apply_engine_round,
    apply_verify_report_to_engine,
    build_verify_report,
    manually_close_awaiting_test,
)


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

    closed = manually_close_awaiting_test(no_tests, "T1").unwrap()
    assert closed.tasks[0].status == WipTaskStatus.DONE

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
    assert failed_1.pending_repair.affected_files == (
        "src/services/wip_state_engine.py",
        "tests/test_x.py",
    )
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


def test_apply_verify_report_to_engine_updates_awaiting_and_failed_tasks() -> None:
    state = WipEngineState(
        tasks=(
            WipEngineTask(id="T1", title="Čaká", status=WipTaskStatus.AWAITING_TEST),
            WipEngineTask(id="T2", title="Rozpracovaná", status=WipTaskStatus.IN_PROGRESS),
        )
    )
    failed = apply_verify_report_to_engine(state, VerifyReport(exit_code=1, command="pytest", error_output="AssertionError"))
    assert failed.tasks[0].status == WipTaskStatus.TEST_FAILED
    assert failed.tasks[1].status == WipTaskStatus.IN_PROGRESS

    passed = apply_verify_report_to_engine(failed, VerifyReport(exit_code=0, command="pytest"))
    assert passed.tasks[0].status == WipTaskStatus.DONE
    assert passed.last_verify_error == ""
