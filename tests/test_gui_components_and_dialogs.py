from __future__ import annotations
#FP: [V3|test:C] | Unit testy komponentu FileTreePanel a dialógov RulesEditorDialog a OverviewDialog.

from PySide6.QtWidgets import QApplication

from src.domain.models_project import CommandConfig, ContextLimits, ProjectProfile
from src.domain.result import Result
from src.gui.components.file_tree import FileTreePanel
from src.gui.dialogs.overview_dialog import OverviewDialog
from src.gui.dialogs.rules_editor import RulesEditorDialog


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        return QApplication([])
    assert isinstance(app, QApplication)
    return app


def test_file_tree_filter_and_selection() -> None:
    _ensure_qapp()
    tree = FileTreePanel()
    tree.set_files(["src/main.py", "src/gui/view.py", "tests/test_app.py"])
    tree.set_checked_files(["src/main.py", "tests/test_app.py"])
    assert tree.checked_files() == ("src/main.py", "tests/test_app.py")

    tree.apply_filter("gui")
    tree.clear_selection()
    assert tree.checked_files() == ()

    tree.set_tooltips_enabled(False)
    assert tree.auto_wip_btn.toolTip() == ""
    tree.set_tooltips_enabled(True)
    assert "WIP" in tree.auto_wip_btn.toolTip()


def test_rules_editor_dialog_saves_payload_and_resets() -> None:
    _ensure_qapp()
    profile = ProjectProfile(
        name="Demo",
        root_path="/tmp/demo",
        limits=ContextLimits(max_tokens_per_file=40000, max_files=10),
        commands=CommandConfig(test_command=("pytest", "-q"), lint_command=("ruff", "check")),
    )
    dlg = RulesEditorDialog(
        profile=profile,
        rules_text="Pôvodné pravidlá",
        show_tooltips=True,
        on_reset_rules=lambda: Result.ok("Predvolené pravidlá"),
    )
    dlg.reset_btn.click()
    assert dlg.rules_edit.toPlainText() == "Predvolené pravidlá"

    dlg.max_tokens_spin.setValue(32000)
    dlg.max_files_spin.setValue(8)
    dlg.tooltips_check.setChecked(False)
    dlg.save_btn.click()

    payload = dlg.result_payload()
    assert payload is not None
    assert payload.max_tokens_per_file == 32000
    assert payload.max_files == 8
    assert payload.show_tooltips is False
    assert payload.test_command == ("pytest", "-q")


def test_overview_dialog_audit_flag() -> None:
    _ensure_qapp()
    dlg = OverviewDialog("# Prehľad\nObsah projektu.", show_tooltips=True)
    assert "Obsah projektu." in dlg.viewer.toPlainText()
    dlg.audit_btn.click()
    assert dlg.audit_requested is True
