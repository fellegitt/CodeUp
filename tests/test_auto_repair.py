from __future__ import annotations
#FP: [V3|test:C] | Deterministické unit testy pre automatickú prioritnú opravu, anti-loop a prioritu nad WIP úlohami.

import json
from pathlib import Path
from types import SimpleNamespace

from src.domain.enums import WipTaskStatus
from src.domain.models_patch import TestResult
from src.domain.models_project import GlobalConfig, ProjectProfile
from src.repositories.config_repo import StoredProjectConfig
from src.domain.models_wip import PendingRepair, WipEngineState, WipEngineTask
from src.domain.result import Result
from src.repositories.history_repo import HistoryRepository
from src.repositories.wip_repo import (
    WipStateRepository,
    deserialize_wip_engine_state,
    serialize_wip_engine_state,
)
from src.services.prompt_renderer import (
    OrderedPromptSpec,
    render_ordered_prefix_sections,
    render_ordered_suffix_sections,
)
from src.services.repair_planner import (
    build_priority_repair_prompt,
    build_runtime_errors_prompt,
    classify_failure,
    compute_error_hash,
    plan_pending_repair,
    select_repair_files,
)
from src.services.wip_compiler import compile_wip_txt
from src.workflows.loop_workflow import LoopWorkflow
from src.workflows.pack_workflow import PackWorkflow


class _FakeRunner:
    def __init__(self, passed: bool = True, error_text: str = "") -> None:
        self.passed = passed
        self.error_text = error_text

    def __call__(self, commands: tuple[tuple[str, ...], ...], cwd: Path, timeout_sec: int = 120) -> Result[tuple[TestResult, ...]]:
        _ = (cwd, timeout_sec)
        cmd_str = " ".join(commands[0]) if commands else "pytest"
        if self.passed:
            return Result.ok((TestResult(command=cmd_str, passed=True, exit_code=0, stdout="ok"),))
        return Result.ok((TestResult(command=cmd_str, passed=False, exit_code=1, stderr=self.error_text),))


def _make_block_response(session: str, round_num: int, rel_path: str, search: str, replace: str, summary: str = "Úprava") -> str:
    delta = {
        "session": session,
        "round": round_num,
        "summary": summary,
        "tasks": [],
        "tests": ["tests/test_sample.py"],
        "file_notes": [],
        "lessons": [],
        "questions": [],
        "ideas": [],
        "need_files": [],
    }
    return "\n".join([
        "~~~~",
        f"#@@ HEADER session={session} round={round_num} mode=WORK",
        f"#@@ REPLACE {rel_path}",
        "#@@ SEARCH",
        search,
        "#@@ WITH",
        replace,
        "#@@ END",
        "#!!#",
        json.dumps(delta, ensure_ascii=False),
        "~~~~",
    ])


def _setup_loop(tmp_path: Path, runner: _FakeRunner | None = None, state: WipEngineState | None = None) -> tuple[LoopWorkflow, WipStateRepository, HistoryRepository]:
    wip_repo = WipStateRepository(project_root=tmp_path)
    hist_repo = HistoryRepository(project_root=tmp_path)
    if state is not None:
        assert wip_repo.save_state(state).is_ok
    wf = LoopWorkflow(
        project_root=tmp_path,
        wip_state_repo=wip_repo,
        history_repo=hist_repo,
        run_commands=runner or _FakeRunner(passed=True),
        test_command_builder=lambda targets, level: (("pytest", *targets),),
    )
    return wf, wip_repo, hist_repo


def test_pending_repair_serialization_roundtrip() -> None:
    repair = PendingRepair(
        error_code="SYNTAX_ERROR",
        error_message="SyntaxError v src/app.py",
        affected_files=("src/app.py",),
        error_hash="abcd1234abcd1234",
        attempt_count=2,
    )
    state = WipEngineState(active_session="s1", current_round=3, pending_repair=repair)
    raw = serialize_wip_engine_state(state)
    restored = deserialize_wip_engine_state(raw)
    assert restored.pending_repair == repair


def test_classify_all_patch_and_test_failures() -> None:
    assert classify_failure("SYNTAX_ERROR", "invalid syntax") == "SYNTAX_ERROR"
    assert classify_failure("SEARCH_NOT_FOUND", "search blok 0x") == "SEARCH_NOT_FOUND"
    assert classify_failure("AMBIGUOUS_SEARCH", "search blok 2x") == "AMBIGUOUS_SEARCH"
    assert classify_failure("TRUNCATED_RESPONSE", "neuzavretý blok") == "TRUNCATED_RESPONSE"
    assert classify_failure("TEST_FAILED", "pytest FAIL") == "TEST_FAILED"
    assert classify_failure("UNKNOWN_CODE", "SyntaxError: bad token") == "SYNTAX_ERROR"
    assert classify_failure("UNKNOWN_CODE", "nečakaná chyba patchu") == "PATCH_ERROR"
    assert compute_error_hash("SYNTAX_ERROR", "  Foo   Bar ") == compute_error_hash("SYNTAX_ERROR", "foo bar")


def test_repair_planner_prompt_and_file_priority() -> None:
    repair = plan_pending_repair(
        "SEARCH_NOT_FOUND",
        "SEARCH_NOT_FOUND v src/mod.py (difflib podobnosť 82 %)",
        affected_files=("src/mod.py",),
    )
    assert repair.error_code == "SEARCH_NOT_FOUND"
    assert repair.affected_files == ("src/mod.py",)
    assert repair.attempt_count == 1
    prompt = build_priority_repair_prompt(repair)
    assert "[PRIORITNÁ OPRAVA" in prompt
    assert "SEARCH_NOT_FOUND" in prompt
    assert "difflib" in prompt
    assert select_repair_files(repair, ("src/other.py", "src/mod.py")) == ("src/mod.py", "src/other.py")


def test_syntax_error_sets_pending_repair_and_wip_txt_top(tmp_path: Path) -> None:
    target = tmp_path / "src/mod.py"
    target.parent.mkdir(parents=True)
    target.write_text("value = 1\n", encoding="utf-8")
    init_state = WipEngineState(
        active_session="sess1",
        current_round=1,
        tasks=(WipEngineTask(id="T1", title="Bežná úloha", priority=2),),
    )
    wf, wip_repo, _ = _setup_loop(tmp_path, state=init_state)
    bad = _make_block_response("sess1", 1, "src/mod.py", "value = 1", "def broken(:\n    pass")
    res = wf.execute_round(bad)
    assert res.is_ok
    out = res.unwrap()
    assert out.tests_passed is False
    assert out.auto_repair_needed is True
    assert out.pending_repair is not None
    assert out.pending_repair.error_code in ("SYNTAX_ERROR", "POST_WRITE_AST_ERROR")
    wip_txt = wip_repo.load_wip_txt().unwrap()
    assert wip_txt.startswith("## PRIORITY_REPAIR")
    assert wip_txt.index("## PRIORITY_REPAIR") < wip_txt.index("## OPEN_TASKS")


def test_search_not_found_0x_and_ambiguous_2x(tmp_path: Path) -> None:
    target = tmp_path / "src/dup.py"
    target.parent.mkdir(parents=True)
    target.write_text("x = 1\nx = 1\n", encoding="utf-8")
    wf, wip_repo, _ = _setup_loop(tmp_path, state=WipEngineState(active_session="s2", current_round=1))

    res_0x = wf.execute_round(_make_block_response("s2", 1, "src/dup.py", "missing_line = 99", "x = 2"))
    assert res_0x.is_ok
    out_0x = res_0x.unwrap()
    assert out_0x.auto_repair_needed is True
    assert out_0x.pending_repair is not None
    assert out_0x.pending_repair.error_code == "SEARCH_NOT_FOUND"
    assert wip_repo.load_wip_txt().unwrap().startswith("## PRIORITY_REPAIR")

    res_2x = wf.execute_round(_make_block_response("s2", 2, "src/dup.py", "x = 1", "x = 2"))
    assert res_2x.is_ok
    out_2x = res_2x.unwrap()
    assert out_2x.auto_repair_needed is True
    assert out_2x.pending_repair is not None
    assert out_2x.pending_repair.error_code == "AMBIGUOUS_SEARCH"


def test_other_patch_error_and_antiloop_on_two_identical_hashes(tmp_path: Path) -> None:
    wf, _, hist_repo = _setup_loop(tmp_path, state=WipEngineState(active_session="s3", current_round=1))
    broken = "~~~~\n#@@ HEADER session=s3 round=1\nREPLACE src/a.py\nSEARCH\nabc"
    first = wf.execute_round(broken)
    assert first.is_ok
    assert first.unwrap().auto_repair_needed is True
    assert first.unwrap().repeated_error_detected is False
    assert first.unwrap().pending_repair is not None

    second = wf.execute_round(broken)
    assert second.is_ok
    out2 = second.unwrap()
    assert out2.repeated_error_detected is True
    assert out2.auto_repair_needed is False
    assert out2.repeated_error_hash is not None
    assert hist_repo.history_path.is_file()


def test_test_failure_triggers_repair_and_green_round_clears_it(tmp_path: Path) -> None:
    target = tmp_path / "src/calc.py"
    target.parent.mkdir(parents=True)
    target.write_text("VALUE = 1\n", encoding="utf-8")

    fail_wf, wip_repo, _ = _setup_loop(
        tmp_path,
        runner=_FakeRunner(passed=False, error_text="AssertionError: expected 2 got 1"),
        state=WipEngineState(active_session="s4", current_round=1),
    )
    fail_res = fail_wf.execute_round(_make_block_response("s4", 1, "src/calc.py", "VALUE = 1", "VALUE = 2"))
    assert fail_res.is_ok
    assert fail_res.unwrap().tests_passed is False
    assert fail_res.unwrap().auto_repair_needed is True
    repair_after_fail = wip_repo.load_state().unwrap().pending_repair
    assert repair_after_fail is not None
    assert repair_after_fail.error_code == "TEST_FAILED"
    assert len(repair_after_fail.error_hash) == 16
    assert repair_after_fail.attempt_count == 1

    pass_wf, wip_repo2, _ = _setup_loop(tmp_path, runner=_FakeRunner(passed=True))
    pass_res = pass_wf.execute_round(_make_block_response("s4", 2, "src/calc.py", "VALUE = 2", "VALUE = 3"))
    assert pass_res.is_ok
    assert pass_res.unwrap().tests_passed is True
    assert pass_res.unwrap().pending_repair is None
    assert wip_repo2.load_state().unwrap().pending_repair is None
    assert "## PRIORITY_REPAIR" not in wip_repo2.load_wip_txt().unwrap()


def test_pack_workflow_gives_absolute_priority_to_pending_repair(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir(parents=True)
    (tmp_path / "src/buggy.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "src/feature.py").write_text("y = 2\n", encoding="utf-8")

    wip_state_repo = WipStateRepository(project_root=tmp_path)
    repair = plan_pending_repair("SYNTAX_ERROR", "SyntaxError v src/buggy.py", affected_files=("src/buggy.py",))
    state = WipEngineState(
        active_session="s5",
        current_round=2,
        tasks=(WipEngineTask(id="T1", title="Nová funkcia", status=WipTaskStatus.PENDING, files=("src/feature.py",), priority=2),),
        pending_repair=repair,
    )
    assert wip_state_repo.save_state(state).is_ok
    assert compile_wip_txt(state).startswith("## PRIORITY_REPAIR")

    written_prompts: list[str] = []

    class _CfgRepo:
        def load_config(self) -> Result[StoredProjectConfig]:
            return Result.ok(StoredProjectConfig(profile=ProjectProfile(name="Demo", root_path=str(tmp_path))))

    class _MapRepo:
        def load_map(self) -> Result[str]:
            return Result.ok("root/\n src/\n  buggy.py\n  feature.py\n")

    class _FsRepo:
        def read_file(self, rel_path: str) -> Result[str]:
            return Result.ok((tmp_path / rel_path).read_text(encoding="utf-8"))

        def list_screenshots(self) -> Result[tuple[Path, ...]]:
            return Result.ok(())

        def write_prompt_pack(self, parts: list[str]) -> Result[tuple[Path, ...]]:
            written_prompts.extend(parts)
            p = tmp_path / ".codeup/out/prompt_01.txt"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("\n\n".join(parts), encoding="utf-8")
            return Result.ok((p,))

        def write_file(self, rel_path: str, content: str) -> Result[Path]:
            p = tmp_path / rel_path
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
            return Result.ok(p)

    wf = PackWorkflow(
        config_repo=_CfgRepo(),
        map_repo=_MapRepo(),
        rules_repo=SimpleNamespace(),
        fs_repo=_FsRepo(),
        project_root=tmp_path,
        global_config_repo=SimpleNamespace(load=lambda: Result.ok(GlobalConfig())),
        wip_state_repo=wip_state_repo,
    )
    res = wf.pack_prompt("Pokračuj vo feature úlohe", selected_files=["src/feature.py"], is_manual_round=False)
    assert res.is_ok
    pack = res.unwrap()
    assert pack.is_repair is True
    assert pack.round_number == 2
    assert pack.selected_files[0] == "src/buggy.py"
    joined = "\n".join(written_prompts)
    assert "[PRIORITNÁ OPRAVA" in joined
    assert "## PRIORITY_REPAIR" in joined


def test_runtime_errors_prompt_and_renderer_priority() -> None:
    block = build_runtime_errors_prompt((("abcd1234abcd1234", "sys.excepthook", "AttributeError: bad attr"),))
    assert "PRIORITNÁ OPRAVA RUNTIME CHÝB" in block
    assert "abcd1234abcd1234" in block
    spec = OrderedPromptSpec(
        global_manifest="Dodrž pravidlá.",
        wip_text=block,
        user_request="Bežná úloha",
    )
    text = "\n\n".join((*render_ordered_prefix_sections(spec), *render_ordered_suffix_sections(spec)))
    assert "PRIORITNÁ OPRAVA RUNTIME CHÝB" in text
    assert text.index("PRIORITNÁ OPRAVA RUNTIME CHÝB") < text.index("Bežná úloha")
