from __future__ import annotations
#FP: [V3|test:C] | Unit testy kontrastnej témy, globálnych tooltipov a schránkových operácií (QMimeData.setUrls).

from pathlib import Path

from PySide6.QtWidgets import QApplication, QToolButton

from src.gui.components.clipboard_io import (
    ClipboardScanner,
    copy_prompt_files_to_clipboard,
    copy_prompt_text_to_clipboard,
    extract_contract_summary,
    is_contract_payload,
    read_ai_response_from_clipboard,
)
from src.gui.theme.app_icon import load_app_icon, set_windows_app_id
from src.gui.theme.icons import ICON_COLORS, SWITCH_OFF_COLOR, get_icon, get_switch_icon
from src.gui.theme.stylesheet import PALETTE, apply_tooltip, build_stylesheet


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        return QApplication([])
    assert isinstance(app, QApplication)
    return app


def test_stylesheet_has_high_contrast_and_no_black_on_black() -> None:
    qss = build_stylesheet()
    assert PALETTE["bg_main"] in qss
    assert PALETTE["text_primary"] in qss
    assert "#000000" not in qss
    assert PALETTE["bg_main"].lower() != PALETTE["text_primary"].lower()
    assert "warningLabel" in qss
    assert "dangerLabel" in qss
    assert "successLabel" in qss
    assert "tokenBadge" in qss
    assert "collapsibleSidebar" in qss


def test_apply_tooltip_respects_global_setting() -> None:
    _ensure_qapp()
    btn = QToolButton()
    btn.setText("Akcia")
    apply_tooltip(btn, "Slovenský popis tlačidla", enabled=True)
    assert btn.toolTip() == "Slovenský popis tlačidla"
    apply_tooltip(btn, "Slovenský popis tlačidla", enabled=False)
    assert btn.toolTip() == ""


def test_svg_icons_render_non_null_pixmap() -> None:
    _ensure_qapp()
    icon = get_icon("settings")
    assert icon.isNull() is False
    assert icon.pixmap(20, 20).isNull() is False
    assert len(set(ICON_COLORS.values())) >= 4
    off_icon = get_switch_icon(False)
    on_icon = get_switch_icon(True)
    assert off_icon.isNull() is False
    assert on_icon.isNull() is False
    assert SWITCH_OFF_COLOR == "#858585"


def test_clipboard_copy_urls_and_read_text(tmp_path: Path) -> None:
    app = _ensure_qapp()
    p1 = tmp_path / "prompt_01.txt"
    p2 = tmp_path / "prompt_02.txt"
    shot = tmp_path / "shot.png"
    p1.write_text("časť 1", encoding="utf-8")
    p2.write_text("časť 2", encoding="utf-8")
    shot.write_bytes(b"PNG")

    clipboard = app.clipboard()
    res = copy_prompt_files_to_clipboard([p1, p2], clipboard=clipboard, extra_files=[shot])
    assert res.is_ok
    assert res.unwrap() == 3
    mime = clipboard.mimeData()
    assert mime.hasUrls()
    copied_names = [Path(u.toLocalFile()).name for u in mime.urls()]
    assert copied_names == ["prompt_01.txt", "prompt_02.txt", "shot.png"]

    clipboard.setText("   ")
    empty_res = read_ai_response_from_clipboard(clipboard=clipboard)
    assert empty_res.is_fail
    assert empty_res.error_code == "EMPTY_CLIPBOARD"

    clipboard.setText("AI odpoveď")
    ok_res = read_ai_response_from_clipboard(clipboard=clipboard)
    assert ok_res.is_ok
    assert ok_res.unwrap() == "AI odpoveď"

    text_res = copy_prompt_text_to_clipboard("Text promptu", clipboard=clipboard)
    assert text_res.is_ok
    assert text_res.unwrap() == len("Text promptu")
    assert clipboard.text() == "Text promptu"


def test_clipboard_scanner_detects_contract_once() -> None:
    app = _ensure_qapp()
    clipboard = app.clipboard()
    scanner = ClipboardScanner(clipboard=clipboard, interval_ms=1000)
    detected: list[str] = []
    scanner.contract_detected.connect(detected.append)

    clipboard.setText("Bežný text bez kontraktu")
    assert scanner.scan_once() is False
    assert detected == []

    payload = '{"project_name": "CodeUp", "ID": "CodeUp-1", "codev_task_status": "COMPLETED"}'
    assert is_contract_payload(payload) is True
    assert "COMPLETED" in extract_contract_summary(payload)
    clipboard.setText(payload)
    assert scanner.scan_once() is True
    assert scanner.scan_once() is False
    assert detected == [payload]


def test_app_icon_loader_and_windows_app_id(tmp_path: Path) -> None:
    _ensure_qapp()
    missing_icon = load_app_icon(app_root=tmp_path)
    assert missing_icon.isNull() is True
    set_windows_app_id("CodeUp.Test.App")
