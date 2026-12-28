from __future__ import annotations
#FP: [V3|test:C] | Unit testy kontrastnej témy, globálnych tooltipov a schránkových operácií (QMimeData.setUrls).

import struct
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QToolButton

from src.gui.components.clipboard_io import (
    ClipboardScanner,
    copy_prompt_files_to_clipboard,
    copy_prompt_text_to_clipboard,
    extract_contract_summary,
    is_contract_payload,
    read_ai_response_from_clipboard,
)
from src.domain.constants import DEFAULT_PROJECT_ACCENT, PROJECT_ACCENT_PALETTE
from src.domain.models_project import (
    AppearanceConfig,
    GlobalConfig,
    ProjectProfile,
    deterministic_project_accent,
    normalize_hex_color,
)
from src.gui.dialogs.settings_appearance_tab import CUSTOM_COLOR_LABEL, SettingsAppearanceTab
from src.gui.theme.app_icon import generate_app_ico, load_app_icon, set_windows_app_id
from src.gui.theme.icons import (
    ICON_COLORS,
    SWITCH_OFF_COLOR,
    get_color_dot_icon,
    get_icon,
    get_switch_icon,
)
from src.gui.theme.stylesheet import (
    PALETTE,
    apply_tooltip,
    build_palette,
    build_stylesheet,
    readable_text_on_color,
)


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        return QApplication([])
    assert isinstance(app, QApplication)
    return app


def test_stylesheet_has_high_contrast_and_no_black_on_black() -> None:
    palette = build_palette()
    qss = build_stylesheet()
    assert palette["bg_main"] in qss
    assert palette["text_primary"] in qss
    assert "#000000" not in qss
    assert palette["bg_main"].lower() != palette["text_primary"].lower()
    # Predvolená téma je neutrálna tmavá bez podfarbenia podľa akcentu
    assert build_palette("#2563EB")["bg_main"] == PALETTE["bg_main"]
    assert build_palette("#5AA438")["bg_main"] == PALETTE["bg_main"]
    assert build_palette("#2563EB", surface_tint="tinted")["bg_main"] != build_palette("#5AA438", surface_tint="tinted")["bg_main"]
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
    scanner = ClipboardScanner(clipboard=clipboard, debounce_ms=1000)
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
    fallback_icon = load_app_icon(app_root=tmp_path)
    assert fallback_icon.isNull() is False
    assert fallback_icon.pixmap(32, 32).isNull() is False

    ico_path = generate_app_ico(app_root=tmp_path)
    assert ico_path == tmp_path / "src" / "gui" / "icons" / "codeup_app.ico"
    assert ico_path.is_file() is True
    ico_bytes = ico_path.read_bytes()
    reserved, ico_type, count = struct.unpack_from("<HHH", ico_bytes, 0)
    assert (reserved, ico_type) == (0, 1)
    assert count >= 4
    assert QIcon(str(ico_path)).isNull() is False
    set_windows_app_id("CodeUp.Test.App")


def test_project_accent_palette_and_fallback() -> None:
    expected = (
        "#1D94D2",
        "#2B62EA",
        "#592DEA",
        "#9E2EC4",
        "#C72C68",
        "#E53924",
        "#EC5E1A",
        "#F08A17",
        "#F4B41A",
        "#F5E227",
        "#B3CC33",
        "#5AA438",
    )
    assert expected == PROJECT_ACCENT_PALETTE
    assert DEFAULT_PROJECT_ACCENT == "#1D94D2"
    assert normalize_hex_color("ec5e1a") == "#EC5E1A"
    assert normalize_hex_color("neplatna") is None

    profile_default = ProjectProfile(name="Demo", root_path="D:/Dev/Demo")
    assert profile_default.accent_color in PROJECT_ACCENT_PALETTE
    assert profile_default.accent_color == deterministic_project_accent("D:/Dev/Demo")

    profile_custom = ProjectProfile(name="Demo", root_path="D:/Dev/Demo", accent_color="#f5e227")
    assert profile_custom.accent_color == "#F5E227"


def test_color_dot_icons_and_dynamic_accent_stylesheet() -> None:
    _ensure_qapp()
    for color_hex in PROJECT_ACCENT_PALETTE:
        dot = get_color_dot_icon(color_hex)
        assert dot.isNull() is False
        assert dot.pixmap(12, 12).isNull() is False

    accent_icon = get_icon("refresh", accent_color="#9E2EC4")
    assert accent_icon.isNull() is False

    qss = build_stylesheet(accent_color="#C72C68")
    assert "#C72C68" in qss
    assert "#000000" not in qss
    assert readable_text_on_color("#F5E227") == "#1B1C1E"
    assert readable_text_on_color("#1D94D2") == "#FFFFFF"
    palette = build_palette("#F5E227")
    assert palette["accent_text"] == "#1B1C1E"


def test_settings_appearance_tab_and_stylesheet_options() -> None:
    _ensure_qapp()
    cfg = AppearanceConfig(
        accent_color="#2B62EA",
        surface_tint="tinted",
        ui_font_size=14,
        editor_font_family="Consolas",
        editor_font_size=15,
        border_radius=6,
        density="compact",
        title_bar_tint=True,
    )
    tab = SettingsAppearanceTab(appearance=cfg)
    assert tab.accent_color_combo.count() == len(PROJECT_ACCENT_PALETTE) + 1
    assert tab.accent_color_combo.itemText(tab.accent_color_combo.count() - 1) == CUSTOM_COLOR_LABEL
    assert tab.selected_accent_color() == "#2B62EA"
    assert tab.collect_appearance() == cfg

    qss = build_stylesheet(appearance=cfg)
    assert "Consolas" in qss
    assert "font-size: 15px" in qss
    assert "border-radius: 6px" in qss
    assert "wipProgressBar" in qss
    assert "instructionsNavList" in qss

    tab.set_tooltips_enabled(True)
    assert tab.accent_color_combo.toolTip() != ""
    tab.set_tooltips_enabled(False)
    assert tab.accent_color_combo.toolTip() == ""

    tab.reset_defaults()
    assert tab.collect_appearance() == AppearanceConfig()
