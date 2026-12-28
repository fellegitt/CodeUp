from __future__ import annotations
#FP: [V3|test:C] | Cielené GUI testy pre dialóg Nastavenia, ikonové tlačidlá a radič hlavného okna.

from pathlib import Path
from unittest.mock import MagicMock

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from src.bootstrap import build_app_container
from src.domain.models_project import BlacklistConfig, ProjectProfile
from src.gui.components.file_tree import FileTreePanel
from src.gui.dialogs.settings_dialog import SettingsDialog
from src.gui.dialogs.wip_dialog import WipDialog
from src.gui.main_window.events import MainWindowController
from src.gui.main_window.signals import MainWindowSignals
from src.gui.main_window.view import MainWindowView
from src.repositories.config_repo import StoredProjectConfig


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_settings_dialog_search_and_blacklist_editor(tmp_path: Path) -> None:
    _app()
    cfg = StoredProjectConfig(
        profile=ProjectProfile(
            name="Demo",
            root_path=str(tmp_path),
            blacklist=BlacklistConfig(
                files=("secret.env",),
                dirs=("node_modules",),
                extensions=(".pyc",),
            ),
        ),
        show_tooltips=True,
    )
    dlg = SettingsDialog(cfg)
    assert dlg.tabs.count() == 3
    assert dlg.global_tab.blacklist_edit is not None
    assert "secret.env" in dlg.project_tab.blacklist_edit.toPlainText()
    dlg.project_tab.blacklist_edit.setPlainText("dist/\nbuild/")
    dlg.save_btn.click()
    res = dlg.result_payload()
    assert res is not None
    assert res.blacklist.dirs == ("dist", "build")
    assert dlg.save_btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly


def test_icon_only_buttons_across_dialogs_and_panels() -> None:
    _app()
    tree = FileTreePanel()
    assert tree.clear_btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    assert tree.clear_btn.text() == ""
    dlg = WipDialog()
    assert dlg.add_btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    assert dlg.delete_btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    assert dlg.clear_done_btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    assert dlg.add_btn.text() == ""
    assert dlg.delete_btn.text() == ""
    assert dlg.clear_done_btn.text() == ""
    assert dlg.progress_bar.value() == 0
    assert dlg.clear_done_btn.isEnabled() is False

    from src.domain.enums import WipTaskStatus
    from src.domain.models_wip import WipEngineState, WipEngineTask
    from src.gui.dialogs.wip_dialog import WipDialogTask
    from src.workflows.loop_wip_ops import clear_done_tasks_from_state

    dlg.set_tasks([
        WipDialogTask("T1", "Hotová", "done"),
        WipDialogTask("T2", "Otvorená", "pending"),
    ])
    assert dlg.progress_bar.maximum() == 2
    assert dlg.progress_bar.value() == 1
    assert "1 / 2 (50 %)" in dlg.progress_bar.text()
    assert dlg.clear_done_btn.isEnabled() is True

    state = WipEngineState(tasks=(
        WipEngineTask(id="T1", title="Hotová", status=WipTaskStatus.DONE),
        WipEngineTask(id="T2", title="Otvorená", status=WipTaskStatus.PENDING),
    ))
    cleaned = clear_done_tasks_from_state(state).unwrap()
    assert [t.id for t in cleaned.tasks] == ["T2"]


def test_controller_clipboard_scan_and_create_project(tmp_path: Path, monkeypatch) -> None:
    _app()
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    container = build_app_container(tmp_path)
    signals = MainWindowSignals()
    view = MainWindowView(signals)
    ctrl = MainWindowController(container, view, signals)

    ctrl._clipboard_scanner.start()
    assert ctrl._clipboard_scanner.is_active() is True
    ctrl._clipboard_scanner.stop()
    assert ctrl._clipboard_scanner.is_active() is False

    packed: list[bool] = []
    monkeypatch.setattr(ctrl, "handle_pack", lambda: packed.append(True))
    monkeypatch.setattr(
        QMessageBox,
        "question",
        MagicMock(return_value=QMessageBox.StandardButton.Yes),
    )
    ctrl.confirm_and_open_next_prompt('{"codev_task_status": "COMPLETED"}')
    assert packed == [True]
    ctrl.shutdown()


def test_controller_manual_clipboard_marks_processed(tmp_path: Path, monkeypatch) -> None:
    _app()
    from src.domain.result import Result
    from src.gui.main_window import events as events_mod

    container = build_app_container(tmp_path)
    signals = MainWindowSignals()
    view = MainWindowView(signals)
    ctrl = MainWindowController(container, view, signals)

    marked: list[str] = []
    submitted: list[str] = []
    monkeypatch.setattr(events_mod, "read_ai_response_from_clipboard", lambda: Result.ok("RAW_CLIP_DATA"))
    monkeypatch.setattr(ctrl._clipboard_scanner, "mark_processed", lambda raw: marked.append(raw))
    monkeypatch.setattr(ctrl, "_submit_bg", lambda op, fn, text: submitted.append(op))

    ctrl.handle_apply_from_clipboard()
    assert marked == ["RAW_CLIP_DATA"]
    assert submitted == ["apply"]
    ctrl.shutdown()


def test_controller_active_bg_ops_and_auto_stop_on_pack_error(tmp_path: Path, monkeypatch) -> None:
    _app()
    from src.domain.result import Result
    from src.gui.main_window.signals import BackgroundTaskResult

    container = build_app_container(tmp_path)
    signals = MainWindowSignals()
    view = MainWindowView(signals)
    ctrl = MainWindowController(container, view, signals)

    busy_calls: list[bool] = []
    monkeypatch.setattr(view, "set_busy", lambda busy, text="": busy_calls.append(busy))
    monkeypatch.setattr(QMessageBox, "warning", MagicMock())

    ctrl._auto_mode_enabled = True
    ctrl._auto_continue_timer.start()
    ctrl._active_bg_ops = 2
    ctrl._on_background_result(BackgroundTaskResult(op_name="pack", result=Result.fail("Chyba balenia")))
    assert ctrl._auto_continue_timer.isActive() is False
    assert ctrl._active_bg_ops == 1
    assert busy_calls == []

    ctrl._on_background_result(BackgroundTaskResult(op_name="refresh_map", result=Result.fail("Chyba mapy")))
    assert ctrl._active_bg_ops == 0
    assert busy_calls == [False]
    ctrl.shutdown()


def test_controller_apply_pack_result_attaches_existing_binaries(tmp_path: Path, monkeypatch) -> None:
    _app()
    from src.domain.result import Result
    from src.services.context_budgeter import BudgetedPromptResult
    from src.workflows.pack_workflow import PackResult

    existing_bin = tmp_path / "img.png"
    existing_bin.write_bytes(b"PNG")
    missing_bin = tmp_path / "missing.png"
    prompt_file = tmp_path / "prompt_01.txt"
    prompt_file.write_text("prompt", encoding="utf-8")

    container = build_app_container(tmp_path)
    signals = MainWindowSignals()
    view = MainWindowView(signals)
    ctrl = MainWindowController(container, view, signals)
    view.copy_as_text_check.setChecked(False)

    captured_files: list[tuple[Path, ...]] = []

    def _fake_start_paste(_profile, text: str = "", file_paths: tuple[Path, ...] = ()):
        captured_files.append(file_paths)
        return Result.ok("OK")

    monkeypatch.setattr(ctrl._browser_paster, "start_paste", _fake_start_paste)
    pack_res = PackResult(
        bundle=BudgetedPromptResult(
            parts=(),
            total_tokens=0,
            included_files=(),
            dropped_files=(),
            attached_binary_files=(),
            screenshot_paths=(),
            maintenance_files=(),
            total_attachments=0,
        ),
        written_paths=(prompt_file,),
        selected_files=(),
        screenshot_paths=(),
        attached_binary_files=(existing_bin, missing_bin),
    )
    ctrl._apply_pack_result(pack_res)
    assert captured_files == [(prompt_file, existing_bin)]
    ctrl.shutdown()


def test_controller_prepare_fix_prompt_includes_wip_state_failed_tasks(tmp_path: Path, monkeypatch) -> None:
    _app()
    from src.domain.enums import WipTaskStatus
    from src.domain.models_wip import WipEngineState, WipEngineTask
    from src.domain.result import Result

    container = build_app_container(tmp_path)
    signals = MainWindowSignals()
    view = MainWindowView(signals)
    ctrl = MainWindowController(container, view, signals)

    failed_task = WipEngineTask(
        id="t-fail",
        title="Opraviť chybu",
        status=WipTaskStatus.TEST_FAILED,
        files=("src/a.py",),
    )
    from src.workflows.loop_workflow import LoopWorkflow
    from src.workflows.verify_workflow import VerifyWorkflow

    monkeypatch.setattr(
        LoopWorkflow,
        "load_wip_engine_state",
        lambda _self: Result.ok(WipEngineState(tasks=(failed_task,))),
    )
    captured_tasks: list[tuple] = []
    monkeypatch.setattr(
        VerifyWorkflow,
        "collect_failed_files",
        lambda _self, targets, tasks, failed: (captured_tasks.append(tasks) or ("src/a.py",)),
    )
    monkeypatch.setattr(
        VerifyWorkflow,
        "build_fix_prompt",
        lambda _self, tasks, verify_res, fallback="": "FIX PROMPT",
    )

    ctrl.handle_prepare_fix_prompt()
    assert len(captured_tasks) == 1
    assert [t.id for t in captured_tasks[0]] == ["t-fail"]
    assert view.prompt_edit.toPlainText() == "FIX PROMPT"
    ctrl.shutdown()


def test_controller_turn_review_outcomes(tmp_path: Path, monkeypatch) -> None:
    _app()
    from src.domain.models_wip import WipEngineState
    from src.gui.dialogs.turn_review_dialog import TurnReviewDecision
    from src.gui.main_window import events as events_mod
    from src.workflows.loop_workflow import LoopResult

    container = build_app_container(tmp_path)
    signals = MainWindowSignals()
    view = MainWindowView(signals)
    ctrl = MainWindowController(container, view, signals)

    packed: list[bool] = []
    undone: list[bool] = []
    monkeypatch.setattr(ctrl, "handle_pack", lambda: packed.append(True))
    monkeypatch.setattr(ctrl, "handle_undo", lambda: undone.append(True))
    monkeypatch.setattr(ctrl, "handle_refresh_map", lambda: None)

    for outcome, new_prompt, exp_pack, exp_undo in [
        ("continue", "Nový prompt", [True], []),
        ("stop", "Ignorovať", [True], []),
        ("rollback", "", [True], [True]),
    ]:
        class _FakeReviewDlg:
            def __init__(self, *_a, _outcome: str = outcome, _prompt: str = new_prompt, **_kw) -> None:
                self._outcome = _outcome
                self._prompt = _prompt

            def exec(self) -> int:
                return 0

            def decision_payload(self) -> TurnReviewDecision:
                return TurnReviewDecision(
                    outcome=self._outcome,
                    answers=(),
                    idea_decisions=(),
                    new_prompt=self._prompt,
                )

        monkeypatch.setattr(events_mod, "TurnReviewDialog", _FakeReviewDlg)
        loop_res = LoopResult(
            parsed=None,
            planned=None,
            test_results=(),
            tests_passed=True,
            error_output="",
            wip_state=WipEngineState(),
            iter_name="iter_01",
            next_round=2,
            validation_level="A",
        )
        ctrl._apply_loop_result(loop_res)
        assert packed == exp_pack
        assert undone == exp_undo
        if outcome == "continue":
            assert view.prompt_edit.toPlainText() == "Nový prompt"
    ctrl.shutdown()
