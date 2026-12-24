from __future__ import annotations
#FP: [V3|test:C] | Integračné E2E testy vrstvy workflows, BackgroundTaskRunner a Bootstrap DI.

import json
import sys
import time
from pathlib import Path

from src.background.task_runner import BackgroundTaskRunner, CancelToken
from src.bootstrap import build_app_container
from src.domain.enums import WipStatus
from src.domain.models_project import CommandConfig
from src.domain.models_wip import WipTask
from src.domain.result import Result
from src.services.wip_state_engine import QuestionAnswer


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


def test_e2e_pack_apply_verify_pass_branch(tmp_path: Path) -> None:
    """Vetva 1: testy prejdú -> kroky sú done a RoundStats sú presné."""
    project_dir = _init_sample_project(tmp_path)
    container = _setup_container(project_dir)

    add_res = container.wip_workflow.add_task(
        WipTask(task_id="t-1", title="Pridať multiply", files=("src/calc.py",))
    )
    assert add_res.is_ok, add_res.error

    pack_res = container.pack_workflow.pack_prompt("Implementuj multiply(a, b).")
    assert pack_res.is_ok, pack_res.error
    prompt_file = project_dir / ".codeup" / "out" / "prompt_01.txt"
    assert prompt_file.is_file()
    assert "def add(a: int, b: int)" in prompt_file.read_text(encoding="utf-8")

    ai_payload = {
        "edits": [
            {
                "action": "replace",
                "rel_path": "src/calc.py",
                "search": "def add(a: int, b: int) -> int:\n    return a + b",
                "replace": "def add(a: int, b: int) -> int:\n    return a + b\n\ndef multiply(a: int, b: int) -> int:\n    return a * b",
            },
            {
                "action": "write",
                "rel_path": "tests/test_calc.py",
                "content": "from src.calc import add, multiply\n\ndef test_add() -> None:\n    assert add(1, 2) == 3\n\ndef test_multiply() -> None:\n    assert multiply(3, 4) == 12\n",
            },
        ],
        "wip_updates": [
            {"task_id": "t-1", "title": "Pridať multiply", "status": "done", "files": ["src/calc.py"]}
        ],
        "test_targets": ["tests/test_calc.py"],
        "overview_tldr": "Projekt Sample poskytuje základné aritmetické operácie.",
    }
    apply_res = container.apply_workflow.apply_response(json.dumps(ai_payload))
    assert apply_res.is_ok, apply_res.error
    assert apply_res.unwrap().wip_state.tasks[0].status == WipStatus.AWAITING_TEST

    verify_res = container.verify_workflow.verify(apply_res.unwrap().test_targets)
    assert verify_res.is_ok, verify_res.error
    verified = verify_res.unwrap()
    assert verified.report.passed is True
    assert verified.wip_state.tasks[0].status == WipStatus.DONE
    assert verified.round_stats.round_number == 1
    assert verified.round_stats.done_count == 1
    assert verified.round_stats.failed_count == 0
    assert verified.round_stats.active_count == 0
    assert "multiply" in (project_dir / ".codeup" / "map.txt").read_text(encoding="utf-8")
    assert "základné aritmetické operácie" in (project_dir / ".codeup" / "docs" / "OVERVIEW.md").read_text(encoding="utf-8")


def test_e2e_verify_fail_propagates_error_to_next_prompt(tmp_path: Path) -> None:
    """Vetva 2: testy zlyhajú -> kroky sú test_failed a chyba sa dostane do ďalšieho prompt_01.txt."""
    project_dir = _init_sample_project(tmp_path)
    container = _setup_container(project_dir)

    container.wip_workflow.add_task(WipTask(task_id="t-fail", title="Opraviť delenie", files=("src/calc.py",)))
    ai_payload = {
        "edits": [
            {
                "action": "write",
                "rel_path": "tests/test_calc.py",
                "content": "from src.calc import add\n\ndef test_broken() -> None:\n    assert add(2, 2) == 999\n",
            }
        ],
        "wip_updates": [
            {"task_id": "t-fail", "title": "Opraviť delenie", "status": "done", "files": ["src/calc.py"]}
        ],
        "test_targets": ["tests/test_calc.py"],
    }
    apply_res = container.apply_workflow.apply_response(json.dumps(ai_payload))
    assert apply_res.is_ok, apply_res.error

    verify_res = container.verify_workflow.verify(apply_res.unwrap().test_targets)
    assert verify_res.is_ok, verify_res.error
    verified = verify_res.unwrap()
    assert verified.report.passed is False
    assert verified.wip_state.tasks[0].status == WipStatus.TEST_FAILED
    assert verified.round_stats.failed_count == 1
    assert verified.round_stats.done_count == 0

    next_pack = container.pack_workflow.pack_prompt("Oprav zlyhaný test.")
    assert next_pack.is_ok, next_pack.error
    next_prompt = (project_dir / ".codeup" / "out" / "prompt_01.txt").read_text(encoding="utf-8")
    assert "FAIL" in next_prompt
    assert "test_broken" in next_prompt


def test_e2e_undo_restores_modified_and_deletes_new_files(tmp_path: Path) -> None:
    """Vetva 3: Undo obnoví pôvodný stav upravených súborov a zmaže novovytvorené súbory."""
    project_dir = _init_sample_project(tmp_path)
    container = _setup_container(project_dir)
    original_calc = (project_dir / "src" / "calc.py").read_text(encoding="utf-8")

    ai_payload = {
        "edits": [
            {
                "action": "write",
                "rel_path": "src/calc.py",
                "content": "# prepísaný obsah\n",
            },
            {
                "action": "write",
                "rel_path": "src/brand_new.py",
                "content": "# nový súbor\n",
            },
        ]
    }
    apply_res = container.apply_workflow.apply_response(json.dumps(ai_payload))
    assert apply_res.is_ok, apply_res.error
    assert (project_dir / "src" / "brand_new.py").is_file()

    undo_res = container.apply_workflow.undo()
    assert undo_res.is_ok, undo_res.error
    assert (project_dir / "src" / "calc.py").read_text(encoding="utf-8") == original_calc
    assert not (project_dir / "src" / "brand_new.py").exists()


def test_e2e_questionnaire_and_auto_tech_improvements(tmp_path: Path) -> None:
    """Vetva 4: dotazník a automatické schválenie technical návrhov vylepšení."""
    project_dir = _init_sample_project(tmp_path)
    container = _setup_container(project_dir)

    ai_payload = {
        "edits": [],
        "improvements": [
            {
                "proposal_id": "imp-tech-1",
                "title": "Refaktorovať parser",
                "description": "Rozdeliť parser na menšie funkcie.",
                "category": "technical",
                "files": ["src/calc.py"],
            },
            {
                "proposal_id": "imp-ux-1",
                "title": "Pridať tmavý režim",
                "description": "Pridať prepínač témy.",
                "category": "ui_ux",
                "files": ["src/calc.py"],
            },
        ],
        "questionnaire": {
            "questionnaire_id": "q-1",
            "title": "Upresnenie cieľa",
            "questions": [
                {
                    "question_id": "q-mode",
                    "prompt": "Ktorý režim preferuješ?",
                    "question_type": "single_choice",
                    "options": [
                        {"option_id": "fast", "label": "Rýchly"},
                        {"option_id": "strict", "label": "Striktný"},
                    ],
                }
            ],
        },
    }
    apply_res = container.apply_workflow.apply_response(json.dumps(ai_payload))
    assert apply_res.is_ok, apply_res.error
    wip_after = apply_res.unwrap().wip_state
    assert any(t.title.startswith("[tech]") and t.status == WipStatus.TODO for t in wip_after.tasks)
    assert len(wip_after.improvements) == 1
    assert wip_after.improvements[0].proposal_id == "imp-ux-1"

    approved = container.wip_workflow.approve_proposal("imp-ux-1")
    assert approved.is_ok, approved.error
    assert len(approved.unwrap().improvements) == 0

    saved_q = container.wip_workflow.save_questionnaire_answers(
        [QuestionAnswer(question_id="q-mode", selected_option_ids=("strict",), comment="Bez výnimiek")],
        global_comment="Drž sa pravidiel.",
    )
    assert saved_q.is_ok, saved_q.error

    pack_res = container.pack_workflow.pack_prompt("Pokračuj podľa dotazníka.")
    assert pack_res.is_ok, pack_res.error
    prompt_text = (project_dir / ".codeup" / "out" / "prompt_01.txt").read_text(encoding="utf-8")
    assert "strict" in prompt_text
    assert "Bez výnimiek" in prompt_text
    assert "Drž sa pravidiel." in prompt_text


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


def test_apply_rollback_done_protection_priority_and_rejected_persistence(tmp_path: Path, monkeypatch) -> None:
    project_dir = _init_sample_project(tmp_path)
    container = _setup_container(project_dir)
    original_calc = (project_dir / "src" / "calc.py").read_text(encoding="utf-8")

    container.wip_workflow.add_task(WipTask(task_id="t-done", title="Hotová", status=WipStatus.AWAITING_TEST))
    container.verify_workflow.verify(["tests/test_calc.py"])
    container.wip_workflow.add_task(WipTask(task_id="t-prio", title="Dôležitá", status=WipStatus.TODO, priority=1))
    container.wip_workflow.toggle_priority("t-prio")

    payload_updates = {
        "edits": [],
        "wip_updates": [
            {"task_id": "t-done", "title": "Prepísaná", "status": "todo", "files": []},
            {"task_id": "t-prio", "title": "Dôležitá", "status": "in_progress", "priority": 1, "files": []},
        ],
        "improvements": [
            {
                "proposal_id": "imp-rej",
                "title": "Nechcený návrh",
                "description": "Zamietnuť ho.",
                "category": "ui_ux",
            }
        ],
    }
    res1 = container.apply_workflow.apply_response(json.dumps(payload_updates)).unwrap()
    tasks_by_id = {t.task_id: t for t in res1.wip_state.tasks}
    assert tasks_by_id["t-done"].status == WipStatus.DONE
    assert tasks_by_id["t-prio"].priority == 2
    assert tasks_by_id["t-prio"].title.startswith("[!]")

    assert container.wip_workflow.reject_proposal("imp-rej").is_ok
    res2 = container.apply_workflow.apply_response(json.dumps(payload_updates)).unwrap()
    assert res2.wip_state.improvements == ()
    assert len(res2.wip_state.rejected_proposals) == 1

    assert container.wip_workflow.delete_task("t-prio").is_ok
    assert all(t.task_id != "t-prio" for t in container.wip_workflow.load_state().unwrap().tasks)
    assert container.project_workflow.load_config().is_ok
    assert container.project_workflow.load_overview().is_ok

    def _fail_write(*_args, **_kwargs):
        return Result.fail("Simulovaná chyba disku", error_code="IO_ERROR")

    monkeypatch.setattr(container.fs_repo, "write_file", _fail_write)
    fail_apply = container.apply_workflow.apply_response(
        json.dumps({"edits": [{"action": "write", "rel_path": "src/calc.py", "content": "# broken\n"}]})
    )
    assert fail_apply.is_fail
    assert (project_dir / "src" / "calc.py").read_text(encoding="utf-8") == original_calc


def test_pack_workflow_includes_saved_screenshots(tmp_path: Path) -> None:
    project_dir = _init_sample_project(tmp_path)
    container = _setup_container(project_dir)

    save_res = container.pack_workflow.save_screenshot("ui_bug.png", b"\x89PNG\r\n\x1a\n")
    assert save_res.is_ok, save_res.error
    listed = container.pack_workflow.list_screenshots()
    assert listed.is_ok and len(listed.unwrap()) == 1

    pack_res = container.pack_workflow.pack_prompt("Pozri priložený screenshot.", selected_files=["src/calc.py"])
    assert pack_res.is_ok, pack_res.error
    result = pack_res.unwrap()
    assert len(result.screenshot_paths) == 1
    assert result.screenshot_paths[0].name == "ui_bug.png"
    prompt_text = (project_dir / ".codeup" / "out" / "prompt_01.txt").read_text(encoding="utf-8")
    assert "Priložené screenshoty" in prompt_text
    assert "ui_bug.png" in prompt_text

    del_res = container.pack_workflow.delete_screenshot("ui_bug.png")
    assert del_res.is_ok and del_res.unwrap() is True
    assert container.pack_workflow.list_screenshots().unwrap() == ()


def test_apply_workflow_process_clipboard_payload(tmp_path: Path) -> None:
    project_dir = _init_sample_project(tmp_path)
    container = _setup_container(project_dir)
    assert container.apply_workflow.process_clipboard_payload("   ").error_code == "EMPTY_CLIPBOARD"

    payload = {
        "edits": [{"action": "write", "rel_path": "src/note.py", "content": "x = 1\n"}],
        "wip_updates": [{"task_id": "t-clip", "title": "Zo schránky", "status": "in_progress", "files": ["src/note.py"]}],
    }
    res = container.apply_workflow.process_clipboard_payload(json.dumps(payload))
    assert res.is_ok, res.error
    assert (project_dir / "src" / "note.py").is_file()
    assert any(t.task_id == "t-clip" for t in res.unwrap().wip_state.tasks)
