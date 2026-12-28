from __future__ import annotations
#FP: [V3|test:C] | Unit testy 3-panelového MainWindowView, MainWindowController a vstupného bodu src/main.py.

from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from types import SimpleNamespace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton

from src.domain.models_patch import TestResult
from src.domain.models_wip import VerifyReport, WipEngineState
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


@pytest.fixture(autouse=True)
def _suppress_modal_qmessagebox_local(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        staticmethod(lambda *args, **kwargs: QMessageBox.StandardButton.Ok),
    )
    monkeypatch.setattr(
        QMessageBox,
        "question",
        staticmethod(lambda *args, **kwargs: QMessageBox.StandardButton.Yes),
    )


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

        controller._update_wip_badge(WipEngineState())
        assert view.wip_badge_label.text() == "(0)"

        view.set_wip_badge(2, 1)
        assert view.wip_badge_label.text() == "(2 / 1!)"
        assert view.wip_badge_label.property("failed") == "true"

        view.set_wip_badge(1, 0)
        assert view.wip_badge_label.text() == "(1)"
        assert view.wip_badge_label.property("failed") == "false"

        view.show_auto_continue_banner(3)
        assert "3 s" in view.auto_continue_label.text()
        view.hide_auto_continue_banner()
        assert view.auto_continue_banner.isVisible() is False
    finally:
        controller.shutdown()
        container.task_runner.shutdown(wait=True)
        view.close()
        view.deleteLater()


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
            wip_state=WipEngineState(),
        )
        controller._apply_verify_result(verify_res)
        assert view.prepare_fix_btn.isEnabled() is True

        controller.handle_prepare_fix_prompt()
        assert view.file_tree.checked_files() == ("tests/test_fail.py",)
        assert "AssertionError" in view.prompt_edit.toPlainText()
        assert view.copy_as_text_check.isChecked() is False

        sidebar_events: list[bool] = []
        view.signals.sidebar_toggled.connect(sidebar_events.append)
        view.right_sidebar.toggle()
        assert sidebar_events == [True]
        assert view.right_sidebar.is_expanded() is True
        view.right_sidebar.toggle()
        assert sidebar_events == [True, False]
        assert all("WIP" not in act.text() for act in view.file_menu.actions())

        controller.handle_screenshot_pasted(b"\x89PNG\r\n\x1a\n", "test_shot.png")
        assert len(view.prompt_edit.screenshots()) == 1
        controller.handle_screenshot_removed("test_shot.png")
        assert view.prompt_edit.screenshots() == ()

        assert view.findChildren(QPushButton) == []
        assert view.project_title_label.text() == "Projekt"
        assert view.ai_target_label.text() == "AI"
        assert view.prompt_target_combo.itemText(0) == "Gemini"
        assert view.prompt_target_combo.itemText(1) == "AI Studio"
        assert view.file_menu.title() == "Projekt"
        action_texts = [a.text() for a in view.file_menu.actions() if not a.isSeparator()]
        assert "Vytvoriť projekt..." in action_texts
        assert "Otvoriť projekt..." in action_texts
        assert "Naposledy otvorené projekty" in action_texts
        assert "Obnoviť mapu projektu" in action_texts
        assert "Rollback poslednej zmeny" in action_texts
        assert "WIP úlohy..." not in action_texts
        assert view.settings_menu.title() == "Nastavenia"
        settings_texts = [a.text() for a in view.settings_menu.actions() if not a.isSeparator()]
        assert "Preferencie..." in settings_texts
        assert "O aplikácii..." in settings_texts
        assert view.instructions_action.text() == "Inštrukcie"
        assert view.settings_action.toolTip() != ""
        settings_tip = view.settings_action.toolTip()
        view.set_tooltips_enabled(False)
        assert view.settings_action.toolTip() != settings_tip
        view.set_tooltips_enabled(True)
        assert view.settings_action.toolTip() == settings_tip
        settings_clicks: list[bool] = []
        view.signals.open_settings_dialog_requested.connect(lambda: settings_clicks.append(True))
        view.settings_action.trigger()
        assert settings_clicks == [True]
        assert view.pack_btn.text() == ""
        assert view.pack_btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    finally:
        controller.shutdown()
        container.task_runner.shutdown(wait=True)
        view.close()
        view.deleteLater()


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


def test_handle_open_settings_dialog_saves_accent_color_and_updates_view(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _ensure_qapp()
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")

    container, view, controller = create_main_window(project_root=tmp_path)
    try:
        open_res = container.project_workflow.open_project()
        assert open_res.is_ok
        stored = open_res.unwrap().config
        global_cfg = container.project_workflow.load_global_config().unwrap_or(None)

        fake_payload = SimpleNamespace(
            max_tokens_per_file=4000,
            max_files=20,
            test_command="",
            lint_command="",
            show_tooltips=stored.show_tooltips,
            blacklist=stored.profile.blacklist,
            gemini_url=stored.gemini_url,
            ai_studio_url=stored.ai_studio_url,
            platform=stored.profile.platform,
            project_manifest=stored.profile.project_manifest,
            project_sections=stored.profile.project_sections,
            overrides=stored.profile.overrides,
            global_config=global_cfg,
            accent_color="#2563EB",
        )

        class _FakeSettingsDialog:
            class DialogCode:
                Accepted = 1

            def __init__(self, _stored: object, global_config: object = None, parent: object = None) -> None:
                self._payload = fake_payload

            def exec(self) -> int:
                return self.DialogCode.Accepted

            def result_payload(self) -> SimpleNamespace:
                return self._payload

        appearance_calls: list[object] = []
        header_calls: list[tuple[str, str, str]] = []
        recent_calls: list[tuple[tuple[str, ...], str, dict[str, str] | None]] = []
        orig_apply_appearance = view.apply_appearance
        orig_set_header = view.set_project_header
        orig_set_recent = view.set_recent_projects

        def _spy_appearance(appearance: object) -> None:
            appearance_calls.append(appearance)
            orig_apply_appearance(appearance)  # type: ignore[arg-type]

        def _spy_header(name: str, platform: str, accent_color: str = "") -> None:
            header_calls.append((name, platform, accent_color))
            orig_set_header(name, platform, accent_color=accent_color)

        def _spy_recent(
            paths: tuple[str, ...],
            current_path: str = "",
            project_colors: dict[str, str] | None = None,
        ) -> None:
            recent_calls.append((tuple(paths), current_path, dict(project_colors) if project_colors else None))
            orig_set_recent(paths, current_path=current_path, project_colors=project_colors)

        monkeypatch.setattr("src.gui.main_window.events.SettingsDialog", _FakeSettingsDialog)
        monkeypatch.setattr(view, "apply_appearance", _spy_appearance)
        monkeypatch.setattr(view, "set_project_header", _spy_header)
        monkeypatch.setattr(view, "set_recent_projects", _spy_recent)

        controller.handle_open_settings_dialog()

        reloaded = container.project_workflow.load_config()
        assert reloaded.is_ok
        assert reloaded.unwrap().profile.accent_color == "#2563EB"
        # Globálny vzhľad sa aplikuje nezávisle od projektového akcentu
        assert len(appearance_calls) == 1
        assert header_calls == [(stored.profile.name, stored.profile.platform.value, "")]
        assert len(recent_calls) == 1
        assert recent_calls[0][2] is not None
        assert recent_calls[0][2].get(stored.profile.root_path) == "#2563EB"
    finally:
        controller.shutdown()
        container.task_runner.shutdown(wait=True)
        view.close()
        view.deleteLater()
