from __future__ import annotations
#FP: [V3|test:C] | Cielené GUI testy pre dialógy Inštrukcie a Nastavenia, ikonové tlačidlá a skener schránky.

from pathlib import Path
from unittest.mock import MagicMock

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from src.bootstrap import build_app_container
from src.domain.enums import InstructionScope
from src.domain.models_project import BlacklistConfig, InstructionItem, InstructionsBundle, ProjectProfile
from src.gui.components.questionnaire_panel import QuestionnairePanel
from src.gui.components.wip_card_panel import WipCardPanel
from src.gui.dialogs.instructions_dialog import InstructionsDialog
from src.gui.dialogs.overview_dialog import OverviewDialog
from src.gui.dialogs.rules_editor import RulesEditorDialog
from src.gui.dialogs.settings_dialog import SettingsDialog
from src.gui.main_window.events import MainWindowController
from src.gui.main_window.signals import MainWindowSignals
from src.gui.main_window.view import MainWindowView
from src.repositories.config_repo import StoredProjectConfig


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_instructions_dialog_categories_and_system_lock() -> None:
    _app()
    bundle = InstructionsBundle(
        global_coding_rules="Global rules",
        global_design_rules="Global design",
        project_rules="Project rules",
        project_design_rules="Project design",
        system_instructions=(
            InstructionItem("sys1", "Kontrakt", "Read only obsah", InstructionScope.SYSTEM, read_only=True),
        ),
    )
    dlg = InstructionsDialog("Global rules", bundle=bundle)
    assert dlg.category_list.count() == 4
    dlg.category_list.setCurrentRow(3)
    assert dlg.content_stack.currentIndex() == 3
    assert dlg.instructions_edit.isReadOnly() is True
    assert "Read only obsah" in dlg.instructions_edit.toPlainText()
    assert dlg.save_btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    assert not dlg.save_btn.icon().isNull()


def test_settings_dialog_search_and_blacklist_editor(tmp_path: Path) -> None:
    _app()
    cfg = StoredProjectConfig(
        profile=ProjectProfile(
            name="Demo",
            root_path=str(tmp_path),
            blacklist=BlacklistConfig(files=("secret.env",), dirs=("node_modules",), extensions=(".pyc",)),
        ),
        show_tooltips=True,
    )
    dlg = SettingsDialog(cfg)
    assert dlg.category_list.count() == 3
    dlg.search_edit.setText("blacklist")
    assert dlg.category_list.currentRow() == 2
    assert "secret.env" in dlg.blacklist_files_edit.toPlainText()
    dlg.blacklist_dirs_edit.setPlainText("dist\nbuild")
    dlg.save_btn.click()
    res = dlg.result_payload()
    assert res is not None
    assert res.blacklist.dirs == ("dist", "build")
    assert dlg.save_btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly


def test_icon_only_buttons_across_dialogs_and_panels(tmp_path: Path) -> None:
    _app()
    wip = WipCardPanel()
    assert wip.add_task_btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    assert wip.delete_task_btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly

    qpanel = QuestionnairePanel()
    assert qpanel.save_btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly

    ov = OverviewDialog("# Prehľad")
    assert ov.audit_btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    assert ov.close_btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly

    rules = RulesEditorDialog(ProjectProfile(name="Demo", root_path=str(tmp_path)), "Pravidlo 1")
    assert rules.save_btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly


def test_controller_clipboard_scan_and_create_project(tmp_path: Path, monkeypatch) -> None:
    _app()
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    container = build_app_container(tmp_path)
    signals = MainWindowSignals()
    view = MainWindowView(signals)
    ctrl = MainWindowController(container, view, signals)

    signals.clipboard_scan_toggled.emit(True)
    assert ctrl._clipboard_timer.isActive() is True
    signals.clipboard_scan_toggled.emit(False)
    assert ctrl._clipboard_timer.isActive() is False

    opened: list[str] = []
    monkeypatch.setattr("src.gui.main_window.events.open_ai_in_browser", lambda url: opened.append(url))
    monkeypatch.setattr(QMessageBox, "question", MagicMock(return_value=QMessageBox.StandardButton.Yes))
    (tmp_path / "prompt.txt").write_text("Ďalší prompt", encoding="utf-8")
    ctrl._confirm_and_open_next_prompt('{"codev_task_status": "COMPLETED"}')
    assert len(opened) == 1
    ctrl.shutdown()
