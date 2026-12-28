from __future__ import annotations
#FP: [V3|test:C] | Unit testy 3-panelového MainWindowView, MainWindowController a vstupného bodu src/main.py.

from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QPushButton

from src.domain.enums import ImprovementCategory, QuestionType, WipStatus
from src.domain.models_patch import TestResult
from src.domain.models_wip import (
    ImprovementProposal,
    QuestionItem,
    QuestionOption,
    Questionnaire,
    VerifyReport,
    WipRoundStats as RoundStats,
    WipState,
    WipTask,
)
import sys
import threading

from src.main import ErrorHooksHandle, create_main_window, install_error_hooks
from src.repositories.error_log_repo import ErrorLogRepository
from src.workflows.verify_workflow import VerifyResult


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        return QApplication([])
    assert isinstance(app, QApplication)
    return app


def test_create_main_window_and_render_wip_questionnaire(tmp_path: Path) -> None:
    _ensure_qapp()
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")

    container, view, controller = create_main_window(project_root=tmp_path)
    try:
        assert view.pack_btn.toolTip() != ""
        view.set_tooltips_enabled(False)
        assert view.pack_btn.toolTip() == ""
        view.set_tooltips_enabled(True)

        controller._update_wip_ui(WipState(), increment_round=False)
        assert "Kolo #1" in view.wip_panel.stats_label.text()

        task = WipTask(task_id="t1", title="Pridať strom", status=WipStatus.IN_PROGRESS, files=("src/app.py",), priority=2)
        prop = ImprovementProposal(
            proposal_id="p1",
            title="Zrýchliť štart",
            description="Optimalizovať načítanie.",
            category=ImprovementCategory.UI_UX,
        )
        q = Questionnaire(
            questionnaire_id="q1",
            title="Upresnenie",
            questions=(
                QuestionItem(
                    question_id="q_item",
                    prompt="Použiť cache?",
                    question_type=QuestionType.SINGLE_CHOICE,
                    options=(QuestionOption(option_id="o1", label="Áno"),),
                ),
            ),
        )
        view.render_wip_tasks((task,))
        view.render_proposals((prop,))
        view.render_questionnaire(q)
        assert view.center_tabs.currentWidget() is view.questionnaire_panel

        view.center_tabs.setCurrentWidget(view.wip_panel)
        view.render_questionnaire(q)
        assert view.center_tabs.currentWidget() is view.wip_panel

        assert view.wip_list.count() == 1
        assert view.proposals_list.count() == 1
        answers, _global_comment = view.collect_questionnaire_answers()
        assert len(answers) == 1
        assert answers[0].question_id == "q_item"
    finally:
        controller.shutdown()
        container.task_runner.shutdown(wait=True)


def test_prepare_fix_prompt_and_controls(tmp_path: Path) -> None:
    _ensure_qapp()
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_fail.py").write_text("def test_x(): assert False\n", encoding="utf-8")

    container, view, controller = create_main_window(project_root=tmp_path)
    try:
        view.file_tree.set_files(["tests/test_fail.py"], preserve_checked=False)
        verify_res = VerifyResult(
            report=VerifyReport(exit_code=1, error_output="AssertionError", failed_tests=("tests/test_fail.py::test_x",)),
            test_results=(TestResult(command="pytest", passed=False, exit_code=1, stderr="AssertionError"),),
            round_stats=RoundStats(round_number=1),
            wip_state=WipState(),
        )
        controller._apply_verify_result(verify_res)
        assert view.prepare_fix_btn.isEnabled() is True

        controller.handle_prepare_fix_prompt()
        assert view.file_tree.checked_files() == ("tests/test_fail.py",)
        assert "AssertionError" in view.prompt_edit.toPlainText()
        assert view.include_overview_check.isChecked() is True

        nav_events: list[int] = []
        sidebar_events: list[bool] = []
        view.signals.navigation_changed.connect(nav_events.append)
        view.signals.sidebar_toggled.connect(sidebar_events.append)
        view.nav_wip_btn.click()
        assert nav_events == [1]
        assert view.center_tabs.currentWidget() is view.wip_panel
        view.right_sidebar.toggle()
        assert sidebar_events == [False]

        controller.handle_screenshot_pasted(b"\x89PNG\r\n\x1a\n", "test_shot.png")
        assert len(view.prompt_edit.screenshots()) == 1
        controller.handle_screenshot_removed("test_shot.png")
        assert view.prompt_edit.screenshots() == ()

        assert view.findChildren(QPushButton) == []
        assert view.nav_prompt_btn.text() == ""
        assert view.nav_wip_btn.text() == ""
        assert view.nav_questionnaire_btn.text() == ""
        assert view.nav_prompt_btn.toolTip() != ""
        assert view.prompt_target_combo.itemText(0) == "Gemini"
        assert view.prompt_target_combo.itemText(1) == "AI Studio"
        action_texts = [a.text() for a in view.file_menu.actions() if not a.isSeparator()]
        assert "Projekt" in action_texts
        assert "Inštrukcie" in action_texts
        assert "Nastavenia..." in action_texts
        proj_texts = [a.text() for a in view.project_menu.actions()]
        assert "Vytvoriť projekt..." in proj_texts
        assert "Otvoriť projekt..." in proj_texts
        assert "Naposledy otvorené projekty" in proj_texts
        assert view.pack_btn.text() == ""
        assert view.clipboard_scan_btn.isCheckable() is True
        assert view.clipboard_scan_btn.isChecked() is False
    finally:
        controller.shutdown()
        container.task_runner.shutdown(wait=True)


def test_install_error_hooks_ingests_dump_and_closes_idempotently(tmp_path: Path) -> None:
    repo = ErrorLogRepository(tmp_path)
    repo.crash_dump_path.parent.mkdir(parents=True, exist_ok=True)
    repo.crash_dump_path.write_text("Fatal Python error: Segmentation fault\n", encoding="utf-8")
    prev_sys_hook = sys.excepthook
    prev_thread_hook = threading.excepthook

    handle = install_error_hooks(repo, faulthandler_path=repo.crash_dump_path)
    try:
        assert isinstance(handle, ErrorHooksHandle)
        entries = repo.load_entries().unwrap()
        assert len(entries) == 1
        assert entries[0].source == "faulthandler"
        assert entries[0].error_type == "FatalCrash"
    finally:
        handle.close()
        handle.close()

    assert sys.excepthook is prev_sys_hook
    assert threading.excepthook is prev_thread_hook
