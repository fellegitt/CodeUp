from __future__ import annotations
#FP: [V3|test:C] | Cielené GUI testy pre dialóg Nastavenia, ikonové tlačidlá a radič hlavného okna.

from pathlib import Path
from unittest.mock import MagicMock

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from src.bootstrap import build_app_container
from src.domain.models_project import BlacklistConfig, ProjectProfile
from src.gui.components.wip_card_panel import WipCardPanel
from src.gui.dialogs.settings_dialog import SettingsDialog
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
    dlg.search_edit.setText("blacklist")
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
    wip = WipCardPanel()
    assert wip.add_task_btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    assert wip.delete_task_btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly


def test_controller_clipboard_scan_and_create_project(tmp_path: Path, monkeypatch) -> None:
    _app()
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    container = build_app_container(tmp_path)
    signals = MainWindowSignals()
    view = MainWindowView(signals)
    ctrl = MainWindowController(container, view, signals)

    signals.clipboard_scan_toggled.emit(True)
    assert ctrl._clipboard_scanner.is_active() is True
    signals.clipboard_scan_toggled.emit(False)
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
