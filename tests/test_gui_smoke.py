from __future__ import annotations
#FP: [V3|test:C] | Deterministické offscreen PySide6 smoke testy hlavného okna a dialógov.

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from src.bootstrap import build_app_container
from src.gui.main_window.events import MainWindowController
from src.gui.main_window.signals import MainWindowSignals
from src.gui.main_window.view import MainWindowView

_APP = QApplication.instance() or QApplication([])


def test_main_window_view_minimal_topbar_and_file_menu() -> None:
    signals = MainWindowSignals()
    view = MainWindowView(signals)

    assert not hasattr(view, "auto_mode_btn")
    assert not hasattr(view, "clipboard_scan_btn")
    assert not hasattr(view, "settings_btn")
    assert not hasattr(view, "undo_btn")
    assert not hasattr(view, "open_project_btn")
    assert view.file_menu.title() == "Projekt"
    assert view.rollback_action in view.file_menu.actions()
    assert view.settings_action in view.settings_menu.actions()
    assert view.about_action in view.settings_menu.actions()
    assert not view.run_tests_btn.icon().isNull()


def test_main_window_controller_sync_workflows_without_qthread(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("print('ok')\n", encoding="utf-8")
    container = build_app_container(tmp_path)
    container.task_runner.submit = lambda fn, on_done=None, on_error=None: (  # type: ignore[method-assign]
        on_done(fn(None)) if on_done is not None else None
    )
    signals = MainWindowSignals()
    view = MainWindowView(signals)
    controller = MainWindowController(container, view, signals)

    controller.initialize_project()
    assert controller._auto_mode_enabled is True
    res = container.loop_workflow.add_engine_task("Smoke úloha", "Hotovo")
    assert res.is_ok
    controller._update_wip_badge(res.unwrap())
    assert view.wip_badge_label.text() == "(1)"
