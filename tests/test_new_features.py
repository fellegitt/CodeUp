from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QApplication

from src.domain.models_project import AppearanceConfig, GlobalConfig
from src.gui.components.file_tree import FileTreePanel
from src.gui.components.round_log_table import RoundLogTable
from src.gui.dialogs.new_project_dialog import NewProjectDialog
from src.gui.dialogs.settings_appearance_tab import SettingsAppearanceTab
from src.gui.dialogs.settings_global_tab import SettingsGlobalTab
from src.gui.main_window.signals import MainWindowSignals
from src.gui.main_window.view import MainWindowView
from src.gui.theme.stylesheet import build_palette
from src.repositories.global_config_repo import deserialize_global_config, serialize_global_config
from src.services.github_service import create_github_repo
from src.services.project_creator import create_new_project


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    return app if isinstance(app, QApplication) else QApplication([])


def test_file_tree_sorts_folders_before_files_alphabetically() -> None:
    _ensure_qapp()
    panel = FileTreePanel()
    panel.set_files(["z_file.py", "a_file.py", "b_dir/z.py", "b_dir/a.py", "b_dir/sub/x.py", "A_dir/one.py"])
    top_labels = [panel.tree.topLevelItem(i).text(0) for i in range(panel.tree.topLevelItemCount())]
    assert top_labels == ["A_dir", "b_dir", "a_file.py", "z_file.py"]
    b_dir = panel.tree.topLevelItem(1)
    assert not b_dir.icon(0).isNull()
    child_labels = [b_dir.child(i).text(0) for i in range(b_dir.childCount())]
    assert child_labels == ["sub", "a.py", "z.py"]
    assert not b_dir.child(1).icon(0).isNull()


def test_round_log_table_parses_rows_and_visibility() -> None:
    _ensure_qapp()
    table = RoundLogTable()
    table.set_log_text("PASS | pytest tests/a.py (exit=0)\nFAIL | pytest tests/b.py (exit=1)\nDetail line", failed=True)
    assert table.rowCount() == 3
    assert table.item(0, 0).text() == "PASS"
    assert table.item(1, 0).text() == "FAIL"
    assert "pytest tests/a.py" in table.toPlainText()

    view = MainWindowView(MainWindowSignals())
    assert view.test_output_edit.isHidden()
    view.set_busy(True, "Beží kolo...")
    assert not view.test_output_edit.isHidden()
    view.set_busy(False)
    assert view.test_output_edit.isHidden()
    view.set_test_output("FAIL | test_x (exit=1)", failed=True)
    assert not view.test_output_edit.isHidden()
    view.set_test_output("PASS | test_x (exit=0)", failed=False)
    assert view.test_output_edit.isHidden()
    view.set_wip_badge(2, failed_count=1)
    assert not view.test_output_edit.isHidden()
    view.set_wip_badge(2, failed_count=0)
    assert view.test_output_edit.isHidden()


def test_create_new_project_with_git(tmp_path: Path) -> None:
    res = create_new_project(tmp_path, "DemoApp", create_venv=False, create_git=True)
    assert res.is_ok
    proj = res.unwrap()
    assert proj == tmp_path.resolve() / "DemoApp"
    assert proj.is_dir()
    assert (proj / ".git").is_dir()
    assert (proj / ".gitignore").is_file()


def test_new_project_dialog_collects_options(tmp_path: Path) -> None:
    _ensure_qapp()
    dlg = NewProjectDialog(default_parent_dir=tmp_path)
    dlg.name_edit.setText("SampleProj")
    dlg.create_venv_check.setChecked(False)
    dlg.create_git_check.setChecked(True)
    dlg._handle_create()
    payload = dlg.result_payload()
    assert payload is not None
    assert payload.name == "SampleProj"
    assert payload.parent_dir == tmp_path
    assert payload.create_venv is False
    assert payload.create_git is True


def test_global_config_github_fields_roundtrip() -> None:
    _ensure_qapp()
    cfg = GlobalConfig(github_token="ghp_test123", github_auto_publish_enabled=True, github_auto_publish_interval_sec=120)
    restored = deserialize_global_config(serialize_global_config(cfg))
    assert restored.github_token == "ghp_test123"
    assert restored.github_auto_publish_enabled is True
    assert restored.github_auto_publish_interval_sec == 120

    tab = SettingsGlobalTab(cfg)
    assert tab.github_token_edit.text() == "ghp_test123"
    assert tab.github_auto_publish_check.isChecked() is True
    assert tab.github_interval_spin.value() == 120
    tab.github_token_edit.setText("ghp_updated")
    tab.github_interval_spin.setValue(180)
    collected = tab.collect_global_config()
    assert collected.github_token == "ghp_updated"
    assert collected.github_auto_publish_interval_sec == 180


def test_github_publish_action_button_and_missing_token() -> None:
    _ensure_qapp()
    signals = MainWindowSignals()
    view = MainWindowView(signals)
    called: list[bool] = []
    signals.github_publish_requested.connect(lambda: called.append(True))
    view.github_publish_btn.click()
    assert called == [True]

    res = create_github_repo("", "demo-repo")
    assert res.is_fail
    assert res.error_code == "GITHUB_TOKEN_MISSING"


def test_appearance_bg_and_surface_colors_and_left_splitter() -> None:
    _ensure_qapp()
    app_cfg = AppearanceConfig(accent_color="#4EC9B0", bg_color="#121316", surface_color="#2A2D34")
    pal = build_palette(app_cfg.accent_color, surface_tint="neutral", bg_color=app_cfg.bg_color, surface_color=app_cfg.surface_color)
    assert pal["bg_main"] == "#121316"
    assert pal["bg_panel"] == "#2A2D34"

    tab = SettingsAppearanceTab(app_cfg)
    assert tab.bg_color_btn.text() == "#121316"
    assert tab.surface_color_btn.text() == "#2A2D34"
    tab.reset_defaults()
    assert tab.bg_color_btn.text() == "#1E1E1E"
    assert tab.surface_color_btn.text() == "#252526"

    view = MainWindowView(MainWindowSignals())
    assert view.splitter.count() == 3
    assert view.splitter.widget(0) is view.left_nav_bar
    assert view.left_nav_bar.minimumWidth() >= 72
    assert view.wip_badge_label.wordWrap() is False
    assert view.apply_btn.iconSize() == QSize(14, 14)
    assert view.github_publish_btn.objectName() == "cmdActionBtn"
