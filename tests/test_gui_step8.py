from __future__ import annotations
#FP: [V3|test:C] | Offscreen GUI testy minimalistického okna, ScreenshotStrip, WipDialog, opt-in FileTreePanel a skratiek.

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QKeySequence
from PySide6.QtWidgets import QApplication, QPushButton, QShortcut

from src.gui.components.file_tree import FileTreePanel
from src.gui.components.prompt_editor import DEFAULT_PROMPT_PLACEHOLDER
from src.gui.components.screenshot_strip import ScreenshotStrip, save_screenshot_webp
from src.gui.dialogs.wip_dialog import WipDialog, WipDialogTask
from src.gui.main_window.signals import MainWindowSignals
from src.gui.main_window.view import MainWindowView


def _app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _png_bytes(width: int = 2400, height: int = 1200) -> bytes:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice

    img = QImage(width, height, QImage.Format.Format_ARGB32)
    img.fill(QColor("#007ACC"))
    arr = QByteArray()
    buf = QBuffer(arr)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(arr)


def test_main_window_minimalist_layout_and_shortcuts() -> None:
    _app()
    signals = MainWindowSignals()
    view = MainWindowView(signals)

    assert not view.right_sidebar.is_expanded()
    assert view.findChildren(QPushButton) == []
    assert view.prompt_edit.text_edit.placeholderText() == DEFAULT_PROMPT_PLACEHOLDER
    assert view.auto_continue_banner.isVisible() is False

    view.set_wip_badge(4, 2)
    assert "4" in view.wip_badge_label.text()
    assert "2!" in view.wip_badge_label.text()

    shortcut_texts = {sc.key().toString(QKeySequence.SequenceFormat.PortableText) for sc in view.findChildren(QShortcut)}
    for expected in ("Ctrl+Shift+C", "Ctrl+Shift+V", "Ctrl+T", "Ctrl+R", "Ctrl+F"):
        assert expected in shortcut_texts

    view.set_tooltips_enabled(False)
    assert view.pack_btn.toolTip() == ""
    view.set_tooltips_enabled(True)
    assert view.pack_btn.toolTip() != ""
    view.close()


def test_file_tree_opt_in_without_wip_or_git_buttons() -> None:
    _app()
    panel = FileTreePanel()
    assert not hasattr(panel, "auto_wip_btn")
    assert not hasattr(panel, "git_select_btn")
    panel.set_files(["src/a.py", "src/b.py"])
    panel.set_checked_files(["src/a.py"])
    assert panel.checked_files() == ("src/a.py",)
    panel.clear_selection()
    assert panel.checked_files() == ()


def test_screenshot_strip_webp_and_invalid_fallback(tmp_path: Path) -> None:
    _app()
    target_dir = tmp_path / ".codeup" / "screenshots"

    valid = save_screenshot_webp(_png_bytes(2400, 1200), "capture.png", target_dir)
    assert valid.saved_path.is_file()
    if valid.converted_to_webp:
        assert valid.saved_path.suffix.lower() == ".webp"
        saved_img = QImage(str(valid.saved_path))
        assert saved_img.width() <= 1920
    else:
        assert "WebP" in valid.error_message

    invalid_data = b"not-an-image-binary-payload"
    invalid = save_screenshot_webp(invalid_data, "broken.xyz", target_dir)
    assert not invalid.converted_to_webp
    assert invalid.saved_path.is_file()
    assert invalid.saved_path.read_bytes() == invalid_data
    assert "Nepodporovaný" in invalid.error_message

    strip = ScreenshotStrip()
    removed: list[str] = []
    strip.screenshot_removed.connect(removed.append)
    strip.add_screenshot_preview(valid.saved_path)
    assert strip.screenshots() == (valid.saved_path,)
    strip.clear_screenshots()
    assert strip.screenshots() == ()


def test_wip_dialog_highlights_and_awaiting_close() -> None:
    _app()
    tasks = (
        WipDialogTask("t-1", "Padnutá úloha", "test_failed", priority=True, done_criteria="pytest zelený"),
        WipDialogTask("t-2", "Čaká na test", "awaiting_test", priority=False, done_criteria="manuálne overiť"),
        WipDialogTask("t-3", "Hotovo", "done", priority=False, done_criteria="dokončené"),
    )
    dlg = WipDialog(tasks=tasks, show_tooltips=True)
    closed_ids: list[str] = []
    added: list[tuple[str, str]] = []
    dlg.close_awaiting_requested.connect(closed_ids.append)
    dlg.add_task_requested.connect(lambda t, c: added.append((t, c)))

    assert dlg.tree.topLevelItemCount() == 3
    first = dlg.tree.topLevelItem(0)
    assert first is not None and first.data(0, Qt.ItemDataRole.UserRole) == "t-1"
    assert not dlg.close_awaiting_btn.isEnabled()

    second = dlg.tree.topLevelItem(1)
    dlg.tree.setCurrentItem(second)
    assert dlg.close_awaiting_btn.isEnabled()
    dlg.close_awaiting_btn.click()
    assert closed_ids == ["t-2"]

    dlg.title_edit.setText("Nová úloha")
    dlg.criteria_edit.setText("prejde test")
    dlg.add_btn.click()
    assert added == [("Nová úloha", "prejde test")]
    dlg.close()
