from __future__ import annotations
#FP: [V3|test:C] | Integračné E2E testy vrstvy workflows (PackWorkflow, LoopWorkflow, VerifyWorkflow, BackgroundTaskRunner).

import sys
import time
from pathlib import Path

from src.background.task_runner import BackgroundTaskRunner, CancelToken
from src.bootstrap import build_app_container
from src.domain.enums import DeltaQuestionType, IdeaCategory, WipTaskStatus
from src.domain.models_project import CommandConfig
from src.domain.models_wip import (
    ReviewIdeaDecision,
    ReviewQuestionAnswer,
    RoundStats,
    WipEngineState,
    WipEngineTask,
    WipIdea,
    WipQuestion,
)
from src.domain.result import Result
from src.workflows.pack_workflow import BudgetEstimate


def _init_sample_project(tmp_path: Path) -> Path:
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "sample"\n', encoding="utf-8")
    (tmp_path / "src").mkdir(parents=True, exist_ok=True)
    (tmp_path / "tests").mkdir(parents=True, exist_ok=True)
    (tmp_path / "src" / "calc.py").write_text(
        'from __future__ import annotations\n#FP: [V3|dom:C] | Kalkulačka.\n\ndef add(a: int, b: int) -> int:\n    return a + b\n',
        encoding="utf-8",
    )
    (tmp_path / "tests" / "test_calc.py").write_text(
        "from src.calc import add\n\ndef test_add() -> None:\n    assert add(1, 2) == 3\n",
        encoding="utf-8",
    )
    return tmp_path


def _setup_container(project_dir: Path):
    app_root = Path(__file__).resolve().parent.parent
    container = build_app_container(project_dir, app_root=app_root)
    cmds = CommandConfig(test_command=(sys.executable, "-m", "pytest", "--noconftest", "-q"))
    res = container.project_workflow.open_project(name="Sample", custom_commands=cmds)
    assert res.is_ok, res.error
    return container


def test_e2e_pack_workflow_context_budgeter_round_increment_and_binary(tmp_path: Path) -> None:
    """Overí 7-krokový kontrakt, ATTACHED_BINARY_FILES, screenshoty a inkrementáciu round + 1."""
    project_dir = _init_sample_project(tmp_path)
    (project_dir / "assets").mkdir(parents=True, exist_ok=True)
    (project_dir / "assets" / "report.xlsx").write_bytes(b"PK\x03\x04\x00binary")
    container = _setup_container(project_dir)

    save_res = container.pack_workflow.save_screenshot("ui_bug.png", b"\x89PNG\r\n\x1a\n")
    assert save_res.is_ok, save_res.error
    assert len(container.pack_workflow.list_screenshots().unwrap()) == 1

    pack1 = container.pack_workflow.pack_prompt(
        "Implementuj multiply(a, b).",
        selected_files=["src/calc.py", "assets/report.xlsx"],
    )
    assert pack1.is_ok, pack1.error
    res1 = pack1.unwrap()
    assert res1.round_number == 1
    assert res1.attached_binary_files == ("assets/report.xlsx",)
    assert len(res1.screenshot_paths) == 1
    prompt_file = project_dir / ".codeup" / "out" / "prompt_01.txt"
    assert prompt_file.is_file()
    prompt_text = prompt_file.read_text(encoding="utf-8")
    assert "def add(a: int, b: int)" in prompt_text
    assert "ATTACHED_BINARY_FILES" in prompt_text
    assert "assets/report.xlsx" in prompt_text
    assert "ui_bug.png" in prompt_text
    assert (project_dir / ".codeup" / "wip_state.json").is_file()
    assert (project_dir / ".codeup" / "wip.txt").is_file()

    pack2 = container.pack_workflow.pack_prompt("", selected_files=["src/calc.py"])
    assert pack2.is_ok, pack2.error
    assert pack2.unwrap().round_number == 2
    assert container.wip_state_repo.load_state().unwrap().current_round == 2

    assert container.pack_workflow.delete_screenshot("ui_bug.png").unwrap() is True
    assert container.pack_workflow.list_screenshots().unwrap() == ()


def test_e2e_pack_auto_wip_and_maintenance_round(tmp_path: Path) -> None:
    """Overí Auto-WIP pri otvorených úlohách a udržiavacie kolo pri prázdnom WIP."""
    project_dir = _init_sample_project(tmp_path)
    container = _setup_container(project_dir)

    add_res = container.loop_workflow.add_engine_task("Implementovať delenie", "pytest prejde")
    assert add_res.is_ok, add_res.error
    pack_wip = container.pack_workflow.pack_prompt("")
    assert pack_wip.is_ok, pack_wip.error
    prompt_wip = (project_dir / ".codeup" / "out" / "prompt_01.txt").read_text(encoding="utf-8")
    assert "najprioritnejšej otvorenej WIP úlohy" in prompt_wip

    task_id = container.wip_state_repo.load_state().unwrap().tasks[0].id
    assert container.loop_workflow.delete_engine_task(task_id).is_ok
    (project_dir / "src" / "unmapped.py").write_text("VALUE = 42\n", encoding="utf-8")
    pack_maint = container.pack_workflow.pack_prompt("")
    assert pack_maint.is_ok, pack_maint.error
    prompt_maint = (project_dir / ".codeup" / "out" / "prompt_01.txt").read_text(encoding="utf-8")
    assert "udržiavacie kolo" in prompt_maint
    assert "src/unmapped.py" in pack_maint.unwrap().bundle.maintenance_files


def test_e2e_loop_workflow_wip_state_manual_close_and_turn_review(tmp_path: Path) -> None:
    """Overí ručné uzavretie awaiting_test a uloženie odpovedí/rozhodnutí z TurnReviewDialog."""
    project_dir = _init_sample_project(tmp_path)
    container = _setup_container(project_dir)

    initial = WipEngineState(
        active_session="sess-demo",
        current_round=1,
        tasks=(
            WipEngineTask(
                id="T1",
                title="Čaká na ručné uzavretie",
                status=WipTaskStatus.AWAITING_TEST,
                done_criteria="Manuálna kontrola",
            ),
        ),
        questions=(
            WipQuestion(
                question_id="q1",
                prompt="Použiť prísny režim?",
                question_type=DeltaQuestionType.YES_NO,
            ),
        ),
        ideas=(
            WipIdea(
                idea_id="i1",
                title="Zjednodušiť modul",
                description="Zlúčiť duplicitné helpery.",
                category=IdeaCategory.ZJEDNODUSENIE,
            ),
            WipIdea(
                idea_id="i2",
                title="Zbytočný nápad",
                description="Pridať animáciu.",
                category=IdeaCategory.UX,
            ),
        ),
    )
    assert container.wip_state_repo.save_state(initial).is_ok

    closed_res = container.loop_workflow.manually_close_awaiting_test("T1")
    assert closed_res.is_ok, closed_res.error
    assert closed_res.unwrap().tasks[0].status == WipTaskStatus.DONE

    rev_res = container.loop_workflow.apply_turn_review_decisions(
        answers=(ReviewQuestionAnswer(question_id="q1", values=("Áno",), comment="Bez výnimiek"),),
        idea_decisions=(
            ReviewIdeaDecision(idea_id="i1", action="priority", reason="Hneď v ďalšom kole"),
            ReviewIdeaDecision(idea_id="i2", action="reject", reason="Nízky prínos"),
        ),
    )
    assert rev_res.is_ok, rev_res.error
    state_after = rev_res.unwrap()
    assert state_after.questions[0].resolved is True
    assert "Áno" in state_after.questions[0].answer
    assert "Bez výnimiek" in state_after.questions[0].answer
    ideas_by_id = {i.idea_id: i for i in state_after.ideas}
    assert ideas_by_id["i1"].status == "approved"
    assert ideas_by_id["i2"].status == "rejected"
    added_tasks = [t for t in state_after.tasks if t.id == "idea-i1"]
    assert len(added_tasks) == 1
    assert added_tasks[0].priority == 2
    wip_txt = container.wip_state_repo.load_wip_txt().unwrap()
    assert "vyriešená" in wip_txt
    assert "Zjednodušiť modul" in wip_txt


def test_e2e_project_refresh_map_and_verify_workflow(tmp_path: Path) -> None:
    """Overí obnovu mapy bez OVERVIEW.md a spustenie VerifyWorkflow."""
    project_dir = _init_sample_project(tmp_path)
    container = _setup_container(project_dir)

    assert container.project_workflow.load_config().is_ok
    refreshed = container.project_workflow.refresh_map()
    assert refreshed.is_ok, refreshed.error
    assert "calc.py" in (project_dir / ".codeup" / "map.txt").read_text(encoding="utf-8")
    assert not (project_dir / ".codeup" / "docs" / "OVERVIEW.md").exists()

    estimate = BudgetEstimate(used_tokens=120, max_tokens=1000)
    assert estimate.used_tokens == 120
    assert estimate.max_tokens == 1000

    verify_res = container.verify_workflow.verify(["tests/test_calc.py"])
    assert verify_res.is_ok, verify_res.error
    verified = verify_res.unwrap()
    assert verified.report.passed is True
    assert verified.round_stats is None or isinstance(verified.round_stats, RoundStats)
    assert container.verify_workflow.global_config_repo is container.global_config_repo


def test_background_task_runner_executes_and_cancels() -> None:
    """Overí thread-safe vykonanie aj zrušenie úlohy cez CancelToken."""
    runner = BackgroundTaskRunner()
    try:
        h_ok = runner.submit(lambda _tok: Result.ok(42))
        res_ok = h_ok.result(timeout=2.0)
        assert res_ok.is_ok and res_ok.unwrap() == 42

        def slow_task(token: CancelToken) -> Result[str]:
            token.wait(timeout=2.0)
            return Result.ok("done")

        h_cancel = runner.submit(slow_task)
        time.sleep(0.02)
        h_cancel.cancel()
        res_cancel = h_cancel.result(timeout=2.0)
        assert res_cancel.is_fail
        assert res_cancel.error_code == "CANCELLED"
    finally:
        runner.shutdown(wait=True, timeout=2.0)
