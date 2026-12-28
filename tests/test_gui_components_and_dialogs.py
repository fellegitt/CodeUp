from __future__ import annotations
#FP: [V3|test:C] | Unit testy komponentov FileTreePanel, WipCardPanel, PromptEditor, CollapsibleSidebar a SettingsDialog.

from pathlib import Path

from PySide6.QtCore import QMimeData, Qt, QUrl
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QLabel, QSplitter

from src.domain.enums import WipStatus
from src.domain.models_project import ProjectProfile
from src.domain.models_wip import WipTask
from src.gui.components.collapsible_sidebar import CollapsibleSidebar
from src.gui.components.file_tree import FileTreePanel
from src.gui.components.prompt_editor import PromptEditor
from src.gui.components.wip_card_panel import WipCardPanel
from src.gui.dialogs.settings_dialog import SettingsDialog
from src.repositories.config_repo import ConfigRepository, StoredProjectConfig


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
    assert tree.clear_btn.toolTip() == ""
    tree.set_tooltips_enabled(True)
    assert tree.clear_btn.toolTip() != ""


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
    dlg.global_tab.gemini_url_edit.setText("https://gemini.google.com/u/1/app")
    dlg.global_tab.ai_studio_url_edit.setText("https://aistudio.google.com/prompts/new_chat")
    dlg.global_tab.tooltips_check.setChecked(False)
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
