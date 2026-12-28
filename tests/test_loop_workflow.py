from __future__ import annotations
#FP: [V3|test:C] | Povinné testy pre LoopWorkflow, append-only history.jsonl, rollback a ochranu testov (Krok 7).

import json
from pathlib import Path

from src.domain.enums import ImprovementCategory, WipTaskStatus
from src.domain.models_patch import TestResult
from src.domain.models_wip import ImprovementProposal, WipEngineState, WipEngineTask, WipState
from src.domain.result import Result
from src.repositories.error_log_repo import ErrorLogRepository
from src.repositories.history_repo import HistoryRepository, compute_error_hash
from src.repositories.wip_repo import WipStateRepository
from src.services.wip_state_engine import apply_improvement_proposals
from src.workflows.loop_workflow import LoopWorkflow


def _make_response(session: str, round_no: int, ops: str, summary: str = "Test zmeny", tests: list[str] | None = None, tasks: list[dict] | None = None) -> str:
    delta = {
        "session": session,
        "round": round_no,
        "summary": summary,
        "tasks": tasks or [],
        "tests": tests or ["tests/test_sample.py"],
    }
    return f"~~~~text\n#@@ HEADER session={session} round={round_no} mode=WORK\n\n{ops}\n\n#!!#\n{json.dumps(delta)}\n~~~~\n"


def test_failed_tests_keep_code_on_disk_and_mark_test_failed(tmp_path: Path) -> None:
    target = tmp_path / "src" / "a.py"
    target.parent.mkdir(parents=True)
    target.write_text("x = 1\n", encoding="utf-8")

    wip_repo = WipStateRepository(tmp_path)
    wip_repo.save_state(WipEngineState(active_session="s1", current_round=1))
    hist_repo = HistoryRepository(tmp_path)

    def _fail_runner(cmds, cwd=None, timeout_sec=120, env=None):
        return Result.ok((TestResult(command="pytest", passed=False, exit_code=1, stderr="AssertionError at line 12"),))

    wf = LoopWorkflow(
        project_root=tmp_path,
        wip_state_repo=wip_repo,
        history_repo=hist_repo,
        run_commands=_fail_runner,
        test_command_builder=lambda targets, level: (("pytest",),),
    )
    resp = _make_response(
        "s1",
        1,
        "#@@ REPLACE src/a.py\n#@@ SEARCH\nx = 1\n#@@ WITH\nx = 2\n#@@ END",
        tasks=[{"id": "t-1", "title": "Úprava", "status": "done"}],
    )
    res = wf.execute_round(resp)
    assert res.is_ok
    out = res.unwrap()
    assert not out.tests_passed
    assert target.read_text(encoding="utf-8") == "x = 2\n"
    assert wf.backup_count() == 1
    assert out.wip_state.tasks[0].status == WipTaskStatus.TEST_FAILED


def test_rollback_restores_wip_state_and_preserves_history(tmp_path: Path) -> None:
    target = tmp_path / "src" / "a.py"
    target.parent.mkdir(parents=True)
    target.write_text("x = 1\n", encoding="utf-8")

    wip_repo = WipStateRepository(tmp_path)
    initial_state = WipEngineState(active_session="s1", current_round=1, applied_rounds=())
    wip_repo.save_state(initial_state)
    hist_repo = HistoryRepository(tmp_path)

    wf = LoopWorkflow(
        project_root=tmp_path,
        wip_state_repo=wip_repo,
        history_repo=hist_repo,
        run_commands=lambda cmds, cwd=None, timeout_sec=120, env=None: Result.ok((TestResult(command="pytest", passed=True, exit_code=0),)),
        test_command_builder=lambda targets, level: (("pytest",),),
    )
    resp = _make_response("s1", 1, "#@@ REPLACE src/a.py\n#@@ SEARCH\nx = 1\n#@@ WITH\nx = 9\n#@@ END")
    res = wf.execute_round(resp)
    assert res.is_ok
    assert "s1:1" in wip_repo.load_state().unwrap().applied_rounds
    assert len(hist_repo.read_records().unwrap()) == 1

    rb = wf.rollback()
    assert rb.is_ok
    assert target.read_text(encoding="utf-8") == "x = 1\n"
    assert wip_repo.load_state().unwrap().applied_rounds == ()
    records = hist_repo.read_records().unwrap()
    assert len(records) == 2
    assert records[0].event_type == "round_audit"
    assert records[1].event_type == "rollback"


def test_rollback_conflict_blocks_overwrite(tmp_path: Path) -> None:
    target = tmp_path / "src" / "a.py"
    target.parent.mkdir(parents=True)
    target.write_text("x = 1\n", encoding="utf-8")

    wip_repo = WipStateRepository(tmp_path)
    wip_repo.save_state(WipEngineState(active_session="s1", current_round=1))
    hist_repo = HistoryRepository(tmp_path)
    wf = LoopWorkflow(
        project_root=tmp_path,
        wip_state_repo=wip_repo,
        history_repo=hist_repo,
        run_commands=lambda cmds, cwd=None, timeout_sec=120, env=None: Result.ok((TestResult(command="pytest", passed=True, exit_code=0),)),
        test_command_builder=lambda targets, level: (("pytest",),),
    )
    res = wf.execute_round(_make_response("s1", 1, "#@@ REPLACE src/a.py\n#@@ SEARCH\nx = 1\n#@@ WITH\nx = 2\n#@@ END"))
    assert res.is_ok

    target.write_text("x = 999  # cudzia zmena\n", encoding="utf-8")
    rb = wf.rollback()
    assert rb.is_fail
    assert rb.error_code == "ROLLBACK_CONFLICT"
    assert "999" in target.read_text(encoding="utf-8")


def test_double_apply_blocked_after_restart(tmp_path: Path) -> None:
    target = tmp_path / "src" / "a.py"
    target.parent.mkdir(parents=True)
    target.write_text("x = 1\n", encoding="utf-8")

    wip_repo = WipStateRepository(tmp_path)
    wip_repo.save_state(WipEngineState(active_session="s1", current_round=1))
    hist_repo = HistoryRepository(tmp_path)
    runner = lambda cmds, cwd=None, timeout_sec=120, env=None: Result.ok((TestResult(command="pytest", passed=True, exit_code=0),))
    wf1 = LoopWorkflow(tmp_path, wip_repo, hist_repo, runner, test_command_builder=lambda t, l: (("pytest",),))
    resp = _make_response("s1", 1, "#@@ REPLACE src/a.py\n#@@ SEARCH\nx = 1\n#@@ WITH\nx = 2\n#@@ END")
    assert wf1.execute_round(resp).is_ok

    wf2 = LoopWorkflow(tmp_path, WipStateRepository(tmp_path), HistoryRepository(tmp_path), runner)
    second = wf2.execute_round(resp)
    assert second.is_fail
    assert second.error_code == "DUPLICATE_ROUND"


def test_ast_error_triggers_immediate_rollback_without_tests(tmp_path: Path) -> None:
    target = tmp_path / "src" / "a.py"
    target.parent.mkdir(parents=True)
    target.write_text("x = 1\n", encoding="utf-8")

    called = {"tests": False}

    def _runner(cmds, cwd=None, timeout_sec=120, env=None):
        called["tests"] = True
        return Result.ok((TestResult(command="pytest", passed=True, exit_code=0),))

    wip_repo = WipStateRepository(tmp_path)
    wip_repo.save_state(WipEngineState(active_session="s1", current_round=1))
    wf = LoopWorkflow(
        tmp_path,
        wip_repo,
        HistoryRepository(tmp_path),
        _runner,
        test_command_builder=lambda t, l: (("pytest",),),
    )
    bad = _make_response("s1", 1, "#@@ REPLACE src/a.py\n#@@ SEARCH\nx = 1\n#@@ WITH\ndef broken(:\n#@@ END")
    res = wf.execute_round(bad)
    assert res.is_ok
    out = res.unwrap()
    assert not out.tests_passed
    assert out.auto_repair_needed
    assert out.error_code in ("SYNTAX_ERROR", "POST_WRITE_AST_ERROR")
    assert not called["tests"]
    assert target.read_text(encoding="utf-8") == "x = 1\n"


def test_startup_detects_in_progress_and_corrupted_manifest(tmp_path: Path) -> None:
    iter_dir = tmp_path / ".codeup" / "backups" / "iter_1"
    iter_dir.mkdir(parents=True)
    (iter_dir / "manifest.json").write_text(json.dumps({"transaction_status": "in_progress", "files": []}), encoding="utf-8")
    wf = LoopWorkflow(tmp_path, WipStateRepository(tmp_path), HistoryRepository(tmp_path), lambda *a, **k: Result.ok(()))
    st = wf.check_startup_transaction().unwrap()
    assert st.has_issue
    assert st.status == "in_progress"

    (iter_dir / "manifest.json").write_text("{broken json", encoding="utf-8")
    st2 = wf.check_startup_transaction().unwrap()
    assert st2.has_issue
    assert st2.status == "corrupted"


def test_history_detects_two_identical_error_hashes(tmp_path: Path) -> None:
    repo = HistoryRepository(tmp_path)
    e1 = "2026-12-28 10:00:01 AssertionError in D:\\proj\\a.py line 12 addr 0x1a2b"
    e2 = "2026-12-28 10:05:99 AssertionError in D:\\other\\b.py line 88 addr 0xffff"
    assert compute_error_hash(e1) == compute_error_hash(e2)
    repo.append_round_audit(session="s1", round_number=1, status="test_failed", summary="f1", error_text=e1)
    repo.append_round_audit(session="s1", round_number=2, status="test_failed", summary="f2", error_text=e2)
    repeated, err_hash, pair = repo.detect_repeated_error().unwrap()
    assert repeated is True
    assert err_hash == compute_error_hash(e1)
    assert len(pair) == 2


def test_warning_on_test_file_modification(tmp_path: Path) -> None:
    test_file = tmp_path / "tests" / "test_demo.py"
    test_file.parent.mkdir(parents=True)
    test_file.write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    wip_repo = WipStateRepository(tmp_path)
    wip_repo.save_state(WipEngineState(active_session="s1", current_round=1))
    wf = LoopWorkflow(
        tmp_path,
        wip_repo,
        HistoryRepository(tmp_path),
        lambda cmds, cwd=None, timeout_sec=120, env=None: Result.ok((TestResult(command="pytest", passed=True, exit_code=0),)),
        test_command_builder=lambda t, l: (("pytest",),),
    )
    resp = _make_response("s1", 1, "#@@ REPLACE tests/test_demo.py\n#@@ SEARCH\n    assert True\n#@@ WITH\n    assert 1 == 1\n#@@ END")
    res = wf.execute_round(resp)
    assert res.is_ok
    assert any("tests/test_demo.py" in w for w in res.unwrap().test_file_warnings)


def test_prepare_next_round_increments_on_repair(tmp_path: Path) -> None:
    wip_repo = WipStateRepository(tmp_path)
    wip_repo.save_state(WipEngineState(active_session="s1", current_round=3, applied_rounds=("s1:1", "s1:2")))
    wf = LoopWorkflow(tmp_path, wip_repo, HistoryRepository(tmp_path), lambda *a, **k: Result.ok(()))
    session, next_round = wf.prepare_next_round(is_repair=True).unwrap()
    assert session == "s1"
    assert next_round == 4
    assert wip_repo.load_state().unwrap().current_round == 4


def test_no_auto_approval_for_tech_proposals() -> None:
    proposal = ImprovementProposal("p1", "Tech návrh", "Popis", ImprovementCategory.TECHNICAL, ("src/a.py",))
    state = apply_improvement_proposals(WipState(), (proposal,))
    assert state.tasks == ()
    assert len(state.improvements) == 1


def test_no_configured_tests_keeps_no_false_test_failed(tmp_path: Path) -> None:
    target = tmp_path / "src" / "a.py"
    target.parent.mkdir(parents=True)
    target.write_text("x = 1\n", encoding="utf-8")

    wip_repo = WipStateRepository(tmp_path)
    wip_repo.save_state(WipEngineState(active_session="s1", current_round=1))
    hist_repo = HistoryRepository(tmp_path)

    wf = LoopWorkflow(
        project_root=tmp_path,
        wip_state_repo=wip_repo,
        history_repo=hist_repo,
        run_commands=lambda cmds, cwd=None, timeout_sec=120, env=None: Result.ok(()),
        test_command_builder=lambda targets, level: (),
    )
    resp = _make_response(
        "s1",
        1,
        "#@@ REPLACE src/a.py\n#@@ SEARCH\nx = 1\n#@@ WITH\nx = 2\n#@@ END",
        tasks=[{"id": "t-1", "title": "Úprava", "status": "done"}],
    )
    res = wf.execute_round(resp)
    assert res.is_ok
    out = res.unwrap()
    assert out.error_code == ""
    assert out.pending_repair is None
    assert out.auto_repair_needed is False
    assert out.wip_state.tasks[0].status == WipTaskStatus.AWAITING_TEST


def test_to_engine_tasks_preserves_user_metadata(tmp_path: Path) -> None:
    target = tmp_path / "src" / "a.py"
    target.parent.mkdir(parents=True)
    target.write_text("x = 1\n", encoding="utf-8")

    existing = WipEngineTask(
        id="t-1",
        title="Pôvodná",
        status=WipTaskStatus.PENDING,
        done_criteria="Prejdú všetky testy",
        files=("src/a.py",),
        priority=5,
    )
    wip_repo = WipStateRepository(tmp_path)
    wip_repo.save_state(WipEngineState(active_session="s1", current_round=1, tasks=(existing,)))
    wf = LoopWorkflow(
        project_root=tmp_path,
        wip_state_repo=wip_repo,
        history_repo=HistoryRepository(tmp_path),
        run_commands=lambda cmds, cwd=None, timeout_sec=120, env=None: Result.ok((TestResult(command="pytest", passed=True, exit_code=0),)),
        test_command_builder=lambda targets, level: (("pytest",),),
    )
    resp = _make_response(
        "s1",
        1,
        "#@@ REPLACE src/a.py\n#@@ SEARCH\nx = 1\n#@@ WITH\nx = 2\n#@@ END",
        tasks=[{"id": "t-1", "title": "Pôvodná", "status": "in_progress"}],
    )
    res = wf.execute_round(resp)
    assert res.is_ok
    task = res.unwrap().wip_state.tasks[0]
    assert task.priority == 5
    assert task.done_criteria == "Prejdú všetky testy"
    assert task.files == ("src/a.py",)


def test_read_raw_snapshot_rejects_traversal(tmp_path: Path) -> None:
    wf = LoopWorkflow(
        project_root=tmp_path,
        wip_state_repo=WipStateRepository(tmp_path),
        history_repo=HistoryRepository(tmp_path),
        run_commands=lambda *a, **k: Result.ok(()),
    )
    res = wf._read_raw_snapshot(["../outside.py"])
    assert res.is_fail
    assert res.error_code == "INVALID_PATH"


def test_refresh_map_callback_is_called_during_execute_round(tmp_path: Path) -> None:
    target = tmp_path / "src" / "a.py"
    target.parent.mkdir(parents=True)
    target.write_text("x = 1\n", encoding="utf-8")

    wip_repo = WipStateRepository(tmp_path)
    wip_repo.save_state(WipEngineState(active_session="s1", current_round=1))
    hist_repo = HistoryRepository(tmp_path)
    observed: list[tuple[str, list[str]]] = []

    def _refresh_map(*_args: object) -> Result[None]:
        records = hist_repo.read_records().unwrap()
        observed.append((target.read_text(encoding="utf-8"), [r.event_type for r in records]))
        return Result.ok(None)

    wf = LoopWorkflow(
        project_root=tmp_path,
        wip_state_repo=wip_repo,
        history_repo=hist_repo,
        run_commands=lambda cmds, cwd=None, timeout_sec=120, env=None: Result.ok(
            (TestResult(command="pytest", passed=True, exit_code=0),)
        ),
        test_command_builder=lambda targets, level: (("pytest",),),
        refresh_map_callback=_refresh_map,
    )
    resp = _make_response(
        "s1",
        1,
        "#@@ REPLACE src/a.py\n#@@ SEARCH\nx = 1\n#@@ WITH\nx = 2\n#@@ END",
    )
    res = wf.execute_round(resp)
    assert res.is_ok
    assert len(observed) == 1
    content_at_call, events_at_call = observed[0]
    assert content_at_call == "x = 2\n"
    assert "round_audit" in events_at_call
    assert target.read_text(encoding="utf-8") == "x = 2\n"

    # Zlyhanie refresh_map_callback nesmie zrušiť commitnutú transakciu.
    fail_root = tmp_path / "fail_case"
    fail_target = fail_root / "src" / "b.py"
    fail_target.parent.mkdir(parents=True)
    fail_target.write_text("y = 1\n", encoding="utf-8")

    wip_repo_fail = WipStateRepository(fail_root)
    wip_repo_fail.save_state(WipEngineState(active_session="s2", current_round=1))
    hist_repo_fail = HistoryRepository(fail_root)
    fail_calls = 0

    def _failing_refresh_map(*_args: object) -> Result[None]:
        nonlocal fail_calls
        fail_calls += 1
        return Result.fail("MAP_REFRESH_FAILED", "Simulované zlyhanie obnovy mapy")

    wf_fail = LoopWorkflow(
        project_root=fail_root,
        wip_state_repo=wip_repo_fail,
        history_repo=hist_repo_fail,
        run_commands=lambda cmds, cwd=None, timeout_sec=120, env=None: Result.ok(
            (TestResult(command="pytest", passed=True, exit_code=0),)
        ),
        test_command_builder=lambda targets, level: (("pytest",),),
        refresh_map_callback=_failing_refresh_map,
    )
    resp_fail = _make_response(
        "s2",
        1,
        "#@@ REPLACE src/b.py\n#@@ SEARCH\ny = 1\n#@@ WITH\ny = 2\n#@@ END",
    )
    res_fail = wf_fail.execute_round(resp_fail)
    assert res_fail.is_ok
    assert fail_calls == 1
    assert fail_target.read_text(encoding="utf-8") == "y = 2\n"
    fail_records = hist_repo_fail.read_records().unwrap()
    assert any(r.event_type == "round_audit" for r in fail_records)


def test_loop_workflow_clears_runtime_errors_after_passing_tests(tmp_path: Path) -> None:
    target = tmp_path / "src" / "a.py"
    target.parent.mkdir(parents=True)
    target.write_text("x = 1\n", encoding="utf-8")

    err_repo = ErrorLogRepository(project_root=tmp_path)
    recorded = err_repo.record_error(source="sys.excepthook", message="Boom runtime", error_code="RuntimeError")
    assert recorded.is_ok
    assert len(err_repo.load_entries().unwrap()) == 1

    wip_repo = WipStateRepository(tmp_path)
    wip_repo.save_state(WipEngineState(active_session="s9", current_round=1))
    wf = LoopWorkflow(
        project_root=tmp_path,
        wip_state_repo=wip_repo,
        history_repo=HistoryRepository(tmp_path),
        run_commands=lambda cmds, cwd=None, timeout_sec=120, env=None: Result.ok(
            (TestResult(command="pytest", passed=True, exit_code=0),)
        ),
        test_command_builder=lambda targets, level: (("pytest",),),
        error_log_repo=err_repo,
    )
    resp = _make_response("s9", 1, "#@@ REPLACE src/a.py\n#@@ SEARCH\nx = 1\n#@@ WITH\nx = 2\n#@@ END")
    res = wf.execute_round(resp)
    assert res.is_ok
    assert res.unwrap().tests_passed is True
    assert len(res.unwrap().cleared_error_hashes) == 1
    assert err_repo.load_entries().unwrap() == ()
