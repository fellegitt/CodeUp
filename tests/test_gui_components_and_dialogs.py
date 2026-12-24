from __future__ import annotations
#FP: [V3|test:C] | Unit testy komponentov FileTreePanel, WipCardPanel, QuestionnairePanel a dialógov.

from pathlib import Path

from PySide6.QtCore import QMimeData, Qt, QUrl
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QLabel, QSplitter

from src.domain.enums import QuestionType, WipStatus
from src.domain.models_project import CommandConfig, ContextLimits, ProjectProfile
from src.domain.models_wip import QuestionItem, QuestionOption, Questionnaire, WipTask
from src.domain.result import Result
from src.gui.components.collapsible_sidebar import CollapsibleSidebar
from src.gui.components.file_tree import FileTreePanel
from src.gui.components.prompt_editor import PromptEditor
from src.gui.components.questionnaire_panel import QuestionnairePanel
from src.gui.components.wip_card_panel import WipCardPanel
from src.gui.dialogs.instructions_dialog import InstructionsDialog
from src.gui.dialogs.overview_dialog import OverviewDialog
from src.gui.dialogs.rules_editor import RulesEditorDialog
from src.gui.dialogs.settings_dialog import SettingsDialog
from src.repositories.config_repo import ConfigRepository, StoredProjectConfig
from src.repositories.wip_repo import QuestionAnswer as RepoQuestionAnswer


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        return QApplication([])
    assert isinstance(app, QApplication)
    return app


def test_file_tree_preserve_checked_tooltips_and_budget() -> None:
    _ensure_qapp()
    tree = FileTreePanel()
    tree.set_files(
        ["src/main.py", "src/gui/view.py", "tests/test_app.py"],
        file_tokens={"src/main.py": 120, "src/gui/view.py": 340},
    )
    tree.set_checked_files(["src/main.py", "tests/test_app.py"])
    assert tree.checked_files() == ("src/main.py", "tests/test_app.py")

    tree.set_files(["src/main.py", "src/gui/view.py", "tests/test_app.py", "src/new.py"], preserve_checked=True)
    assert tree.checked_files() == ("src/main.py", "tests/test_app.py")

    tree.set_budget_status("Vybrané: 2 súbory | ~460 tokenov | 1 časť", level="warning")
    assert tree.budget_label.objectName() == "warningLabel"

    tree.apply_filter("gui")
    tree.clear_selection()
    assert tree.checked_files() == ()

    tree.set_tooltips_enabled(False)
    assert tree.auto_wip_btn.toolTip() == ""
    assert tree.git_select_btn.toolTip() == ""
    tree.set_tooltips_enabled(True)
    assert "WIP" in tree.auto_wip_btn.toolTip()
    assert "Git" in tree.git_select_btn.toolTip()


def test_wip_card_panel_sorting_prefix_delete_and_tooltip() -> None:
    _ensure_qapp()
    panel = WipCardPanel()
    tasks = (
        WipTask(task_id="done1", title="Hotová", status=WipStatus.DONE),
        WipTask(task_id="todo1", title="[!] Bežná priorita", status=WipStatus.TODO, priority=2),
        WipTask(task_id="fail1", title="Zlyhaný test", status=WipStatus.TEST_FAILED, files=("src/a.py",), last_error="AssertionError"),
    )
    panel.render_tasks(tasks)
    assert panel.wip_list.count() == 3
    assert "Zlyhaný test" in panel.wip_list.item(0).text()
    assert panel.wip_list.item(1).text() == "[!] [todo] Bežná priorita"
    assert "Hotová" in panel.wip_list.item(2).text()
    assert "AssertionError" in panel.wip_list.item(0).toolTip()

    deleted: list[str] = []
    panel.delete_task_requested.connect(deleted.append)
    panel.wip_list.setCurrentRow(0)
    panel.delete_task_btn.click()
    assert deleted == ["fail1"]


def test_questionnaire_panel_prefills_answers_and_disables_save_when_empty() -> None:
    _ensure_qapp()
    panel = QuestionnairePanel()
    assert panel.save_btn.isEnabled() is False

    q = Questionnaire(
        questionnaire_id="q1",
        title="Dotazník",
        questions=(
            QuestionItem(
                question_id="q_single",
                prompt="Vyber?",
                question_type=QuestionType.SINGLE_CHOICE,
                options=(QuestionOption(option_id="a", label="Možnosť A"), QuestionOption(option_id="b", label="Možnosť B")),
            ),
        ),
    )
    saved = (
        RepoQuestionAnswer(question_id="q_single", values=("b", "__comment__:poznámka")),
        RepoQuestionAnswer(question_id="__global__", values=("globálne",)),
    )
    panel.render_questionnaire(q, saved_answers=saved)
    assert panel.save_btn.isEnabled() is True
    answers, global_comment = panel.collect_answers()
    assert answers[0].selected_option_ids == ("b",)
    assert answers[0].comment == "poznámka"
    assert global_comment == "globálne"


def test_rules_editor_dialog_saves_payload_and_validates_errors() -> None:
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


def test_file_tree_multicolumn_and_folder_propagation(tmp_path: Path) -> None:
    _ensure_qapp()
    tree = FileTreePanel()
    assert tree.tree.columnCount() == 3
    tree.set_blacklist_patterns(files=["secret.env"], dirs=["build"], extensions=[".pyc"])
    tree.set_files(
        ["src/a.py", "src/sub/b.py", "README.md", "secret.env", "build/out.txt", "src/x.pyc"],
        file_tokens={"src/a.py": 100, "src/sub/b.py": 200},
    )
    src_item = tree.tree.topLevelItem(1)
    assert src_item is not None and src_item.text(0) == "src"
    assert src_item.isExpanded() is False
    assert src_item.text(1) == "Priečinok"
    assert tree.auto_wip_btn.text() == ""
    assert tree.git_select_btn.text() == ""
    tree.watch_directory(tmp_path)
    tree.stop_watching()
    src_item.setCheckState(0, Qt.CheckState.Checked)
    assert tree.checked_files() == ("src/a.py", "src/sub/b.py")
    src_item.setCheckState(0, Qt.CheckState.Unchecked)
    assert tree.checked_files() == ()


def test_collapsible_sidebar_toggle_preserves_splitter() -> None:
    _ensure_qapp()
    splitter = QSplitter(Qt.Orientation.Horizontal)
    left = QLabel("Hlavný")
    sidebar = CollapsibleSidebar("Súbory", QLabel("Strom"), expanded_width=320, collapsed_width=34, parent=splitter)
    splitter.addWidget(left)
    splitter.addWidget(sidebar)
    splitter.setSizes([600, 320])
    states: list[bool] = []
    sidebar.toggled.connect(states.append)

    sidebar.collapse_btn.click()
    assert sidebar.is_expanded() is False
    assert sidebar.maximumWidth() == 34
    sidebar.expand_btn.click()
    assert sidebar.is_expanded() is True
    assert states == [False, True]


def test_prompt_editor_ctrl_v_image_and_urls(tmp_path: Path) -> None:
    _ensure_qapp()
    editor = PromptEditor()
    pasted: list[tuple[bytes, str]] = []
    removed: list[str] = []
    editor.screenshot_pasted.connect(lambda data, name: pasted.append((data, name)))
    editor.screenshot_removed.connect(removed.append)

    img = QImage(16, 16, QImage.Format.Format_RGBA8888)
    img.fill(Qt.GlobalColor.cyan)
    mime_img = QMimeData()
    mime_img.setImageData(img)
    editor.handle_mime_data(mime_img)
    assert len(pasted) == 1
    assert pasted[0][1].endswith(".png")
    assert len(pasted[0][0]) > 0

    img_file = tmp_path / "ukazka.png"
    img.save(str(img_file), "PNG")
    mime_url = QMimeData()
    mime_url.setUrls([QUrl.fromLocalFile(str(img_file))])
    editor.handle_mime_data(mime_url)
    assert len(pasted) == 2
    assert pasted[1][1] == "ukazka.png"

    editor.add_screenshot_preview(img_file)
    assert editor.screenshots() == (img_file,)
    assert editor.screenshot_strip.isHidden() is False
    editor.setPlainText("Ahoj")
    assert "4 znakov" in editor.stats_label.text()


def test_settings_dialog_and_config_repo_persistence(tmp_path: Path) -> None:
    _ensure_qapp()
    repo = ConfigRepository(tmp_path)
    profile = ProjectProfile(name="Demo", root_path=str(tmp_path))
    initial = StoredProjectConfig(profile=profile)
    dlg = SettingsDialog(initial)
    dlg.gemini_url_edit.setText("https://gemini.google.com/u/1/app")
    dlg.ai_studio_url_edit.setText("https://aistudio.google.com/prompts/new_chat")
    dlg.tooltips_check.setChecked(False)
    dlg.save_btn.click()

    payload = dlg.result_payload()
    assert payload is not None
    updated = StoredProjectConfig(
        profile=profile,
        show_tooltips=payload.show_tooltips,
        gemini_url=payload.gemini_url,
        ai_studio_url=payload.ai_studio_url,
    )
    assert repo.save_config(updated).is_ok
    loaded = repo.load_config().unwrap()
    assert loaded.gemini_url == "https://gemini.google.com/u/1/app"
    assert loaded.ai_studio_url == "https://aistudio.google.com/prompts/new_chat"
    assert loaded.show_tooltips is False


def test_instructions_dialog_has_two_tabs_and_saves_rules() -> None:
    _ensure_qapp()
    dlg = InstructionsDialog(
        rules_text="Pravidlo 1",
        instructions_text="Projektová inštrukcia",
        on_reset_rules=lambda: Result.ok("Resetované pravidlá"),
    )
    assert dlg.tabs.count() == 2
    assert dlg.tabs.tabText(0) == "Coding Rules"
    assert dlg.tabs.tabText(1) == "Inštrukcie"
    assert "Projektová inštrukcia" in dlg.instructions_edit.toPlainText()
    dlg.reset_btn.click()
    assert dlg.rules_edit.toPlainText() == "Resetované pravidlá"
    dlg.save_btn.click()
    payload = dlg.result_payload()
    assert payload is not None
    assert payload.rules_text == "Resetované pravidlá"
