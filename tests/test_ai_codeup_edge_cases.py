from __future__ import annotations
#FP: [V3|test:C] | E2E testy edge-case interakcie medzi AI a CodeUp (Pack -> Loop -> Repair -> Rollback -> Delimiter).

import json
from pathlib import Path

from src.bootstrap import build_app_container
from src.domain.enums import WipTaskStatus
from src.domain.models_patch import TestResult
from src.domain.models_project import CommandConfig
from src.domain.result import Result


def _init_project(tmp_path: Path) -> Path:
    (tmp_path / "src").mkdir(parents=True, exist_ok=True)
    (tmp_path / "tests").mkdir(parents=True, exist_ok=True)
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "edge"\n', encoding="utf-8")
    (tmp_path / "src" / "app.py").write_text("def greet() -> str:\n    return 'hi'\n", encoding="utf-8")
    (tmp_path / "tests" / "test_app.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    return tmp_path


def _wrap_response(
    session: str,
    round_no: int,
    blocks: str,
    *,
    summary: str = "Zmena",
    tasks: list[dict] | None = None,
    tests: list[str] | None = None,
    delimiter_token: str = "",
) -> str:
    delta = {
        "session": session,
        "round": round_no,
        "summary": summary,
        "tasks": tasks or [],
        "tests": tests or [],
    }
    tok = f"::{delimiter_token}" if delimiter_token else ""
    body = f"#@@ HEADER{tok} session={session} round={round_no} mode=WORK\n"
    if blocks.strip():
        body += f"{blocks.rstrip()}\n"
    body += f"#!!#\n{json.dumps(delta, ensure_ascii=False)}"
    return f"~~~~\n{body}\n~~~~"


def test_full_ai_repair_cycle_and_duplicate_block(tmp_path: Path) -> None:
    """Overí cyklus Pack -> AI fail tests -> Auto-repair Pack -> AI fix -> Duplicate round guard."""
    root = _init_project(tmp_path)
    container = build_app_container(root)
    assert container.project_workflow.open_project(
        name="Edge",
        custom_commands=CommandConfig(test_command=("pytest",)),
    ).is_ok
    assert container.loop_workflow.add_engine_task("Opraviť greet", "pytest prejde").is_ok

    # Round 1: Pack
    pack1 = container.pack_workflow.pack_prompt("Zmeň greet na 'ahoj'.", selected_files=["src/app.py"])
    assert pack1.is_ok
    session = container.wip_state_repo.load_state().unwrap().active_session
    assert pack1.unwrap().round_number == 1

    # Round 1: AI applies patch, tests fail
    fail_wf = container.loop_workflow
    fail_wf = type(fail_wf)(
        project_root=root,
        wip_state_repo=container.wip_state_repo,
        history_repo=container.history_repo,
        run_commands=lambda cmds, cwd=None, timeout_sec=120, env=None: Result.ok(
            (TestResult(command="pytest", passed=False, exit_code=1, stderr="FAILED tests/test_app.py::test_ok - AssertionError"),)
        ),
        test_command_builder=lambda targets, level: (("pytest",),),
    )
    resp1 = _wrap_response(
        session, 1,
        "#@@ REPLACE src/app.py\n#@@ SEARCH\n    return 'hi'\n#@@ WITH\n    return 'zle'\n#@@ END",
        tasks=[{"id": "T1", "status": "done", "title": "Opraviť greet"}],
        tests=["tests/test_app.py"],
    )
    r1 = fail_wf.execute_round(resp1)
    assert r1.is_ok, r1.error
    res1 = r1.unwrap()
    assert res1.tests_passed is False
    assert res1.auto_repair_needed is True
    assert res1.pending_repair is not None
    assert "src/app.py" in res1.pending_repair.affected_files
    assert res1.wip_state.tasks[0].status == WipTaskStatus.TEST_FAILED
    assert res1.next_round == 2

    # Round 2: Pack automatically includes repair instructions
    pack2 = container.pack_workflow.pack_prompt("", selected_files=[])
    assert pack2.is_ok
    p2 = pack2.unwrap()
    assert p2.is_repair is True
    assert p2.round_number == 2
    assert "src/app.py" in p2.selected_files

    # Round 2: AI fixes it, tests pass -> task becomes DONE, pending_repair cleared
    pass_wf = type(fail_wf)(
        project_root=root,
        wip_state_repo=container.wip_state_repo,
        history_repo=container.history_repo,
        run_commands=lambda cmds, cwd=None, timeout_sec=120, env=None: Result.ok(
            (TestResult(command="pytest", passed=True, exit_code=0),)
        ),
        test_command_builder=lambda targets, level: (("pytest",),),
    )
    resp2 = _wrap_response(
        session, 2,
        "#@@ REPLACE src/app.py\n#@@ SEARCH\n    return 'zle'\n#@@ WITH\n    return 'ahoj'\n#@@ END",
        tasks=[{"id": "T1", "status": "done", "title": "Opraviť greet"}],
        tests=["tests/test_app.py"],
    )
    r2 = pass_wf.execute_round(resp2)
    assert r2.is_ok, r2.error
    res2 = r2.unwrap()
    assert res2.tests_passed is True
    assert res2.pending_repair is None
    # Dokončená úloha T1 sa z WIP odstráni automaticky
    assert all(t.id != "T1" for t in res2.wip_state.tasks)

    # Re-applying round 2 must be blocked as DUPLICATE_ROUND
    dup = pass_wf.execute_round(resp2)
    assert dup.is_fail
    assert dup.error_code == "DUPLICATE_ROUND"


def test_ai_repeated_error_triggers_brake_and_stops_auto_repair(tmp_path: Path) -> None:
    """2 zhodné chyby po sebe zastavia automatickú opravu."""
    root = _init_project(tmp_path)
    container = build_app_container(root)
    container.project_workflow.open_project(name="Brake")
    pack = container.pack_workflow.pack_prompt("Zmena", selected_files=["src/app.py"])
    assert pack.is_ok
    session = container.wip_state_repo.load_state().unwrap().active_session

    bad_resp = _wrap_response(
        session, 1,
        "#@@ REPLACE src/app.py\n#@@ SEARCH\nNON_EXISTENT_LINE\n#@@ WITH\nx = 1\n#@@ END",
    )
    r1 = container.loop_workflow.execute_round(bad_resp)
    assert r1.is_ok
    assert r1.unwrap().repeated_error_detected is False
    assert r1.unwrap().auto_repair_needed is True

    bad_resp2 = _wrap_response(
        session, 2,
        "#@@ REPLACE src/app.py\n#@@ SEARCH\nNON_EXISTENT_LINE\n#@@ WITH\nx = 1\n#@@ END",
    )
    r2 = container.loop_workflow.execute_round(bad_resp2)
    assert r2.is_ok
    assert r2.unwrap().repeated_error_detected is True
    assert r2.unwrap().auto_repair_needed is False


def test_ai_path_traversal_and_protected_codeup_write_rejected(tmp_path: Path) -> None:
    """AI nesmie zapisovať mimo root ani do .codeup/."""
    root = _init_project(tmp_path)
    container = build_app_container(root)
    container.project_workflow.open_project(name="Sec")
    container.pack_workflow.pack_prompt("Skúška", selected_files=["src/app.py"])
    session = container.wip_state_repo.load_state().unwrap().active_session

    for bad_path in ("../escape.py", ".codeup/project.json", ".git/config"):
        resp = _wrap_response(
            session, 1,
            f"#@@ WRITE {bad_path}\nBAD = True\n#@@ END",
        )
        res = container.loop_workflow.execute_round(resp)
        assert res.is_ok  # failure captured as LoopResult with error_code
        assert res.unwrap().tests_passed is False
        assert res.unwrap().error_code != ""
        assert not (tmp_path.parent / "escape.py").exists()


def test_ai_protocol_token_delimiter_with_embedded_markers(tmp_path: Path) -> None:
    """AI môže zapísať súbor obsahujúci #@@ END aj ~~~~ pomocou ::TOKEN."""
    root = _init_project(tmp_path)
    container = build_app_container(root)
    container.project_workflow.open_project(name="Delim")
    container.pack_workflow.pack_prompt("Pridaj doc.", selected_files=["src/app.py"])
    session = container.wip_state_repo.load_state().unwrap().active_session

    resp = (
        "~~~~\n"
        f"#@@ HEADER session={session} round=1 mode=WORK\n"
        "#@@ WRITE src/protocol_doc.md ::TOK\n"
        "Example:\n~~~~\n#@@ END\n"
        "#@@ END ::TOK\n"
        "#!!#\n"
        f'{{"session": "{session}", "round": 1, "summary": "Doc s markermi"}}\n'
        "~~~~"
    )
    wf = type(container.loop_workflow)(
        project_root=root,
        wip_state_repo=container.wip_state_repo,
        history_repo=container.history_repo,
        run_commands=lambda cmds, cwd=None, timeout_sec=120, env=None: Result.ok(
            (TestResult(command="pytest", passed=True, exit_code=0),)
        ),
        test_command_builder=lambda targets, level: (("pytest",),),
    )
    res = wf.execute_round(resp)
    assert res.is_ok, res.error
    assert res.unwrap().error_code == "", res.unwrap().error_output
    assert res.unwrap().tests_passed is True
    written = (root / "src" / "protocol_doc.md").read_text(encoding="utf-8")
    assert "~~~~" in written
    assert "#@@ END" in written


def test_ai_crlf_response_and_post_write_ast_rollback(tmp_path: Path) -> None:
    """CRLF odpoveď s neplatnou Python syntaxou sa bezpečne vráti rollbackom."""
    root = _init_project(tmp_path)
    container = build_app_container(root)
    container.project_workflow.open_project(name="Ast")
    container.pack_workflow.pack_prompt("Uprav", selected_files=["src/app.py"])
    session = container.wip_state_repo.load_state().unwrap().active_session
    original = (root / "src" / "app.py").read_text(encoding="utf-8")

    bad_syntax = _wrap_response(
        session, 1,
        "#@@ REPLACE src/app.py\n#@@ SEARCH\ndef greet() -> str:\n#@@ WITH\ndef greet(:\n#@@ END",
    ).replace("\n", "\r\n")
    res = container.loop_workflow.execute_round(bad_syntax)
    assert res.is_ok
    assert res.unwrap().tests_passed is False
    assert (root / "src" / "app.py").read_text(encoding="utf-8") == original


def test_ai_done_without_tests_stays_awaiting_test(tmp_path: Path) -> None:
    """Test-Gated WIP: bez nakonfigurovaných testov ostane úloha awaiting_test."""
    root = _init_project(tmp_path)
    container = build_app_container(root)
    container.project_workflow.open_project(name="NoTests")
    container.loop_workflow.add_engine_task("Bez testov", "Ručné overenie")
    container.pack_workflow.pack_prompt("Spraviť", selected_files=["src/app.py"])
    session = container.wip_state_repo.load_state().unwrap().active_session

    no_test_wf = type(container.loop_workflow)(
        project_root=root,
        wip_state_repo=container.wip_state_repo,
        history_repo=container.history_repo,
        run_commands=lambda cmds, cwd=None, timeout_sec=120, env=None: Result.ok(()),
        test_command_builder=None,
    )
    resp = _wrap_response(
        session, 1,
        "#@@ REPLACE src/app.py\n#@@ SEARCH\n    return 'hi'\n#@@ WITH\n    return 'ok'\n#@@ END",
        tasks=[{"id": "T1", "status": "done", "title": "Bez testov"}],
    )
    res = no_test_wf.execute_round(resp)
    assert res.is_ok, res.error
    assert res.unwrap().wip_state.tasks[0].status == WipTaskStatus.AWAITING_TEST


def test_ai_need_files_persisted_and_auto_included_next_round(tmp_path: Path) -> None:
    """AI požiada o need_files -> uloží sa do WipEngineState -> ďalší pack ich automaticky priloží a vyčistí."""
    root = _init_project(tmp_path)
    (root / "src" / "extra.py").write_text("EXTRA_TOKEN = 'NEEDED_BY_AI'\n", encoding="utf-8")
    container = build_app_container(root)
    assert container.project_workflow.open_project(name="NeedFiles").is_ok
    pack1 = container.pack_workflow.pack_prompt("Preskúmaj projekt.", selected_files=["src/app.py"])
    assert pack1.is_ok
    session = container.wip_state_repo.load_state().unwrap().active_session

    called_tests = {"count": 0}

    def _spy_runner(*a: object, **k: object) -> Result[tuple[TestResult, ...]]:
        called_tests["count"] += 1
        return Result.fail("Nemali by bežať testy!", "UNEXPECTED_TEST")

    delta = {
        "session": session,
        "round": 1,
        "summary": "Potrebujem vidieť src/extra.py",
        "tasks": [],
        "tests": [],
        "need_files": ["src/extra.py"],
    }
    resp = f"~~~~\n#@@ HEADER session={session} round=1 mode=WORK\n#!!#\n{json.dumps(delta)}\n~~~~"
    wf = type(container.loop_workflow)(
        project_root=root,
        wip_state_repo=container.wip_state_repo,
        history_repo=container.history_repo,
        run_commands=_spy_runner,
        test_command_builder=lambda targets, level: (("pytest", "-q"),),
    )
    r1 = wf.execute_round(resp)
    assert r1.is_ok, r1.error
    assert called_tests["count"] == 0
    assert r1.unwrap().tests_passed is True
    assert r1.unwrap().auto_repair_needed is False
    assert r1.unwrap().wip_state.pending_need_files == ("src/extra.py",)
    assert container.wip_state_repo.load_state().unwrap().pending_need_files == ("src/extra.py",)

    pack2 = container.pack_workflow.pack_prompt("", selected_files=[])
    assert pack2.is_ok, pack2.error
    p2 = pack2.unwrap()
    assert "src/extra.py" in p2.bundle.included_files
    prompt_body = (root / ".codeup" / "out" / "prompt_01.txt").read_text(encoding="utf-8")
    assert "EXTRA_TOKEN = 'NEEDED_BY_AI'" in prompt_body
    assert container.wip_state_repo.load_state().unwrap().pending_need_files == ()


def test_task_update_without_title_and_question_aliases() -> None:
    """Overí, že aktualizácia existujúcej úlohy bez title a otázky s aliasmi prejdú parserom."""
    from src.services.block_parser import parse_block_response
    from src.workflows.loop_manifest import to_engine_tasks
    from src.domain.models_wip import WipEngineTask

    delta = {
        "session": "s-1",
        "round": 2,
        "summary": "Update existujúcej úlohy + otázka",
        "tasks": [{"id": "T1", "status": "in_progress", "note": "Pokračujem"}],
        "questions": [
            {"id": "q1", "prompt": "Pokračovať?", "options": ["Áno", "Nie"]},
            {"id": "q2", "text": "Spustiť testy?", "type": "boolean"},
        ],
    }
    raw = f"#@@ HEADER session=s-1 round=2 mode=WORK\n#!!#\n{json.dumps(delta, ensure_ascii=False)}"
    parsed = parse_block_response(raw, expected_session="s-1")
    assert parsed.is_ok, parsed.error
    merged = to_engine_tasks(parsed.unwrap(), (WipEngineTask(id="T1", title="Pôvodný názov"),))
    assert merged[0].title == "Pôvodný názov"
    assert merged[0].status == WipTaskStatus.IN_PROGRESS
    assert merged[0].note == "Pokračujem"
    assert len(parsed.unwrap().delta.questions) == 2


def test_noisy_ai_response_with_prose_and_backticks_parsed_cleanly() -> None:
    """Overí extrakciu protokolu a JSON delty aj pri balaste, backtickoch a texte okolo."""
    from src.gui.components.clipboard_io import clean_clipboard_response_text
    from src.services.block_parser import parse_block_response

    noisy = (
        "Jasné, tu je riešenie!\n"
        "```markdown\n"
        "~~~~\n"
        "#@@ HEADER session=s-noisy round=3 mode=WORK\n"
        "```python\n"
        "#@@ WRITE src/hello.py\n"
        "print('ahoj')\n"
        "#@@ END\n"
        "```\n"
        "#!!#\n"
        "```json\n"
        '{"session": "s-noisy", "round": 3, "summary": "Hotovo"}\n'
        "```\n"
        "~~~~\n"
        "```\n"
        "Dúfam, že to pomôže.\n"
    )
    cleaned = clean_clipboard_response_text(noisy)
    parsed = parse_block_response(cleaned, expected_session="s-noisy")
    assert parsed.is_ok, parsed.error
    res = parsed.unwrap()
    assert len(res.operations) == 1
    assert res.operations[0].rel_path == "src/hello.py"
    assert res.operations[0].content == "print('ahoj')\n"
    assert res.delta.summary == "Hotovo"


def test_list_all_project_files_includes_non_code_and_respects_blacklist(tmp_path: Path) -> None:
    """TreeView dostane všetky súbory projektu okrem blacklistovaných priečinkov, súborov a prípon."""
    from src.domain.models_project import BlacklistConfig
    from src.services.project_mapper import list_all_project_files

    (tmp_path / "src").mkdir()
    (tmp_path / "ignored_dir").mkdir()
    (tmp_path / "src" / "main.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("# Doc\n", encoding="utf-8")
    (tmp_path / "config.json").write_text("{}\n", encoding="utf-8")
    (tmp_path / "secret.env").write_text("K=V\n", encoding="utf-8")
    (tmp_path / "notes.tmp").write_text("x\n", encoding="utf-8")
    (tmp_path / "ignored_dir" / "a.txt").write_text("x\n", encoding="utf-8")

    bl = BlacklistConfig(files=("secret.env",), dirs=("ignored_dir",), extensions=(".tmp",))
    files = list_all_project_files(tmp_path, blacklist=bl)
    assert files == ("README.md", "config.json", "src/main.py")


def test_icon_only_modern_ui_across_window_and_dialogs(tmp_path: Path) -> None:
    """Overí, že hlavné okno aj všetky dialógy používajú výhradne ikonové tlačidlá bez QPushButton."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QPushButton, QToolButton

    from src.domain.models_project import ProjectProfile
    from src.gui.dialogs.settings_dialog import SettingsDialog
    from src.gui.dialogs.test_runner_dialog import TestRunnerDialog
    from src.gui.dialogs.turn_review_dialog import TurnReviewDialog, TurnReviewInput
    from src.gui.dialogs.wip_dialog import WipDialog
    from src.gui.main_window.signals import MainWindowSignals
    from src.gui.main_window.view import MainWindowView
    from src.repositories.config_repo import StoredProjectConfig

    _app = QApplication.instance() or QApplication([])
    widgets = [
        MainWindowView(MainWindowSignals()),
        SettingsDialog(StoredProjectConfig(profile=ProjectProfile(name="UI", root_path=str(tmp_path)))),
        WipDialog(),
        TestRunnerDialog(),
        TurnReviewDialog(TurnReviewInput(summary="Zhrnutie", tests_passed=True)),
    ]
    try:
        for widget in widgets:
            assert widget.findChildren(QPushButton) == [], f"{type(widget).__name__} obsahuje QPushButton"
            for btn in widget.findChildren(QToolButton):
                if btn.objectName().startswith("qt_") or btn.objectName() in ("ScrollLeftButton", "ScrollRightButton"):
                    continue
                assert btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
                assert btn.text() == "", f"{type(widget).__name__} má text na tlačidle: {btn.text()!r}"
                assert btn.toolTip() != "", f"{type(widget).__name__} má tlačidlo bez tooltipu"
    finally:
        for widget in widgets:
            widget.close()
            widget.deleteLater()
