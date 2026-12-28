from __future__ import annotations
#FP: [V3|ui:C] | Tmavá téma PySide6 v štýle coDev s dynamickým akcentom aktívneho projektu a garantovaným kontrastom.
#FD: id=ui.theme | triggers=build_palette,build_stylesheet,apply_theme,apply_tooltip | inputs=accent_color,QApplication,QWidget | outputs=QSS

import ctypes
import logging
import os
from typing import Final

from PySide6.QtWidgets import QApplication, QWidget

from src.domain.constants import DEFAULT_PROJECT_ACCENT
from src.domain.models_project import normalize_hex_color

PALETTE: Final[dict[str, str]] = {
    "bg_main": "#1B1C1E",
    "bg_panel": "#212326",
    "bg_nav": "#1E2023",
    "bg_input": "#26282C",
    "bg_hover": "#2D3035",
    "border": "#32353A",
    "text_primary": "#E2E5E9",
    "text_muted": "#8E95A0",
    "accent": DEFAULT_PROJECT_ACCENT,
    "accent_hover": "#35A4DD",
    "accent_teal": "#4EC9B0",
    "accent_text": "#FFFFFF",
    "badge_bg": "#1F2E38",
    "badge_border": DEFAULT_PROJECT_ACCENT,
    "danger": "#C53030",
    "danger_hover": "#9B2C2C",
    "warning_text": "#F4B41A",
    "danger_text": "#F48771",
    "success_text": "#5AA438",
}


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    clean = normalize_hex_color(hex_color) or DEFAULT_PROJECT_ACCENT
    return int(clean[1:3], 16), int(clean[3:5], 16), int(clean[5:7], 16)


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    r, g, b = (max(0, min(255, ch)) for ch in rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


def _blend_hex(base: str, tint: str, factor: float) -> str:
    br, bg, bb = _hex_to_rgb(base)
    tr, tg, tb = _hex_to_rgb(tint)
    inv = 1.0 - factor
    return _rgb_to_hex((int(br * inv + tr * factor), int(bg * inv + tg * factor), int(bb * inv + tb * factor)))


def readable_text_on_color(hex_color: str) -> str:
    """Vráti svetlý alebo tmavý text s dobrým kontrastom voči zadanému pozadiu."""
    r, g, b = _hex_to_rgb(hex_color)
    luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
    return "#1B1C1E" if luminance > 0.62 else "#FFFFFF"


def build_palette(accent_color: str | None = None) -> dict[str, str]:
    """Vytvorí farebnú paletu coDev parametrizovanú aktívnym akcentom projektu."""
    resolved = normalize_hex_color(accent_color) or DEFAULT_PROJECT_ACCENT
    palette = dict(PALETTE)
    palette["accent"] = resolved
    palette["accent_hover"] = _blend_hex(resolved, "#FFFFFF", 0.14)
    palette["accent_text"] = readable_text_on_color(resolved)
    palette["badge_bg"] = _blend_hex(PALETTE["bg_panel"], resolved, 0.18)
    palette["badge_border"] = resolved
    palette["accent_teal"] = _blend_hex(resolved, "#FFFFFF", 0.25)
    return palette


def _qss_base_and_menus(p: dict[str, str]) -> str:
    return (
        f"QWidget {{ background-color: {p['bg_main']}; color: {p['text_primary']}; "
        'font-family: "Segoe UI", "Inter", sans-serif; font-size: 13px; }\n'
        f"QMainWindow, QDialog {{ background-color: {p['bg_main']}; }}\n"
        f"QMenuBar {{ background-color: {p['bg_panel']}; color: {p['text_primary']}; "
        f"border-bottom: 1px solid {p['border']}; }}\n"
        "QMenuBar::item { background-color: transparent; padding: 4px 10px; }\n"
        f"QMenuBar::item:selected {{ background-color: {p['bg_hover']}; }}\n"
        f"QMenu {{ background-color: {p['bg_panel']}; color: {p['text_primary']}; "
        f"border: 1px solid {p['border']}; }}\n"
        "QMenu::item { padding: 5px 22px 5px 12px; }\n"
        f"QMenu::item:selected {{ background-color: {p['accent']}; color: {p['accent_text']}; }}\n"
    )


def _qss_frames_and_cards(p: dict[str, str]) -> str:
    return (
        f"QFrame#topBar {{ background-color: {p['bg_panel']}; border: none; "
        f"border-bottom: 1px solid {p['border']}; padding: 4px 8px; }}\n"
        f"QFrame#navSidebar {{ background-color: {p['bg_nav']}; border: none; "
        f"border-right: 1px solid {p['border']}; }}\n"
        f"QFrame#collapsibleSidebar, QFrame#collapsedStrip {{ background-color: {p['bg_panel']}; "
        f"border: none; border-left: 1px solid {p['border']}; }}\n"
        f"QFrame#panelCard, QGroupBox {{ background-color: {p['bg_panel']}; "
        f"border: 1px solid {p['border']}; border-radius: 4px; padding: 6px; }}\n"
        f"QFrame#screenshotStrip, QFrame#screenshotThumbCard {{ background-color: {p['bg_main']}; "
        f"border: 1px solid {p['border']}; border-radius: 4px; }}\n"
        f"QFrame#autoContinueBanner {{ background-color: {p['badge_bg']}; "
        f"border: 1px solid {p['badge_border']}; border-radius: 4px; padding: 4px 8px; }}\n"
    )


def _qss_labels_and_badges(p: dict[str, str]) -> str:
    return (
        f"QLabel {{ background-color: transparent; color: {p['text_primary']}; }}\n"
        f"QLabel#mutedLabel {{ color: {p['text_muted']}; }}\n"
        f"QLabel#warningLabel {{ color: {p['warning_text']}; font-weight: 600; }}\n"
        f"QLabel#dangerLabel {{ color: {p['danger_text']}; font-weight: 600; }}\n"
        f"QLabel#successLabel {{ color: {p['success_text']}; }}\n"
        f"QLabel#tokenBadge {{ background-color: {p['badge_bg']}; color: {p['accent_teal']}; "
        f"border: 1px solid {p['badge_border']}; border-radius: 3px; padding: 2px 8px; font-weight: 600; }}\n"
        f"QLabel#wipBadge {{ background-color: {p['badge_bg']}; color: {p['accent_teal']}; "
        f"border: 1px solid {p['badge_border']}; border-radius: 8px; padding: 1px 6px; "
        "font-size: 11px; font-weight: 600; }\n"
        f'QLabel#wipBadge[failed="true"] {{ background-color: #3B1F1F; color: {p["danger_text"]}; '
        f"border: 1px solid {p['danger']}; }}\n"
    )


def _qss_inputs_and_views(p: dict[str, str]) -> str:
    return (
        f"QCheckBox {{ background-color: transparent; color: {p['text_primary']}; spacing: 6px; }}\n"
        "QComboBox, QLineEdit, QPlainTextEdit, QTextBrowser, QSpinBox, QTreeWidget, QListWidget { "
        f"background-color: {p['bg_input']}; color: {p['text_primary']}; border: 1px solid {p['border']}; "
        f"border-radius: 3px; padding: 4px 6px; selection-background-color: {p['accent']}; "
        f"selection-color: {p['accent_text']}; }}\n"
        f"QPlainTextEdit, QTextBrowser, QTreeWidget, QListWidget {{ background-color: {p['bg_main']}; }}\n"
        "QComboBox:focus, QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, "
        f"QTreeWidget:focus, QListWidget:focus {{ border: 1px solid {p['accent']}; }}\n"
        f"QComboBox QAbstractItemView {{ background-color: {p['bg_panel']}; color: {p['text_primary']}; "
        f"border: 1px solid {p['border']}; selection-background-color: {p['accent']}; "
        f"selection-color: {p['accent_text']}; }}\n"
        f"QTabWidget::pane {{ border: 1px solid {p['border']}; background-color: {p['bg_panel']}; }}\n"
        f"QTabBar::tab {{ background-color: {p['bg_panel']}; color: {p['text_muted']}; "
        f"border: 1px solid {p['border']}; border-bottom: none; padding: 6px 14px; }}\n"
        f"QTabBar::tab:selected {{ background-color: {p['bg_main']}; color: {p['text_primary']}; "
        f"border-top: 2px solid {p['accent']}; }}\n"
        f"QHeaderView::section {{ background-color: {p['bg_panel']}; color: {p['text_muted']}; "
        f"border: none; border-bottom: 1px solid {p['border']}; padding: 4px 6px; font-weight: 600; }}\n"
        f"QTreeWidget::item:hover, QListWidget::item:hover {{ background-color: {p['bg_hover']}; }}\n"
        f"QTreeWidget::item:selected, QListWidget::item:selected {{ background-color: {p['badge_bg']}; "
        f"color: {p['text_primary']}; }}\n"
    )


def _qss_buttons(p: dict[str, str]) -> str:
    return (
        f"QToolButton {{ background-color: transparent; color: {p['text_primary']}; border: none; "
        "border-radius: 4px; padding: 5px 8px; }\n"
        f"QToolButton:hover {{ background-color: {p['bg_hover']}; }}\n"
        f"QToolButton:disabled {{ color: {p['text_muted']}; }}\n"
        "QToolButton#iconActionBtn, QToolButton#sidebarToggleBtn, QToolButton#thumbRemoveBtn { "
        f"background-color: transparent; color: {p['text_primary']}; border: none; border-radius: 4px; "
        "padding: 4px 6px; }\n"
        "QToolButton#iconActionBtn:hover, QToolButton#sidebarToggleBtn:hover, "
        f"QToolButton#thumbRemoveBtn:hover {{ background-color: {p['bg_hover']}; }}\n"
        f"QToolButton#navButton {{ background-color: transparent; color: {p['text_muted']}; border: none; "
        "border-left: 2px solid transparent; border-radius: 0px; padding: 8px; }\n"
        f"QToolButton#navButton:hover {{ background-color: {p['bg_hover']}; color: {p['text_primary']}; }}\n"
        f'QToolButton#navButton[active="true"] {{ background-color: {p["badge_bg"]}; color: {p["accent_teal"]}; '
        f"border-left: 2px solid {p['accent']}; }}\n"
        f"QToolButton#primaryButton {{ background-color: {p['accent']}; color: {p['accent_text']}; "
        "border: none; border-radius: 4px; padding: 5px 10px; font-weight: 600; }\n"
        f"QToolButton#primaryButton:hover {{ background-color: {p['accent_hover']}; }}\n"
        f"QToolButton#dangerButton {{ background-color: {p['danger']}; color: #FFFFFF; "
        "border: none; border-radius: 4px; padding: 5px 10px; }\n"
        f"QToolButton#dangerButton:hover {{ background-color: {p['danger_hover']}; }}\n"
    )


def _qss_chrome(p: dict[str, str]) -> str:
    return (
        f"QSplitter::handle {{ background-color: {p['border']}; width: 1px; }}\n"
        f"QScrollBar:vertical, QScrollBar:horizontal {{ background-color: {p['bg_main']}; border: none; "
        "width: 9px; height: 9px; }\n"
        f"QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{ background-color: {p['border']}; "
        "border-radius: 4px; min-height: 24px; min-width: 24px; }\n"
        f"QScrollBar::handle:hover {{ background-color: {p['text_muted']}; }}\n"
        "QScrollBar::add-line, QScrollBar::sub-line { width: 0px; height: 0px; }\n"
        f"QToolTip {{ background-color: {p['bg_panel']}; color: {p['text_primary']}; "
        f"border: 1px solid {p['accent']}; padding: 4px; }}\n"
    )


def build_stylesheet(accent_color: str | None = None) -> str:
    """Vráti QSS štýl v tmavej schéme coDev s dynamickým akcentom aktívneho projektu."""
    p = build_palette(accent_color)
    return "".join(
        (
            _qss_base_and_menus(p),
            _qss_frames_and_cards(p),
            _qss_labels_and_badges(p),
            _qss_inputs_and_views(p),
            _qss_buttons(p),
            _qss_chrome(p),
        )
    )


def apply_theme(app: QApplication, accent_color: str | None = None) -> None:
    """Aplikuje Fusion štýl a coDev tému na inštanciu QApplication."""
    app.setStyle("Fusion")
    app.setStyleSheet(build_stylesheet(accent_color))


def apply_tooltip(widget: QWidget, text: str, enabled: bool) -> None:
    """Nastaví alebo skryje slovenský tooltip podľa globálneho nastavenia."""
    widget.setToolTip(text if enabled else "")


def apply_dark_title_bar(widget: QWidget, color_hex: str = "#000000") -> None:
    """Nastaví čierny (tmavý) Windows DWM title bar hlavného okna a dialógov."""
    if os.name != "nt":
        return
    try:
        hwnd = int(widget.winId())
        if hwnd == 0:
            return
        dwmapi = ctypes.windll.dwmapi
        dark_val = ctypes.c_int(1)
        for attr in (20, 19):
            dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(dark_val), ctypes.sizeof(dark_val))
        r, g, b = _hex_to_rgb(color_hex)
        caption_color = ctypes.c_int((b << 16) | (g << 8) | r)
        dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption_color), ctypes.sizeof(caption_color))
        text_color = ctypes.c_int(0x00E9E5E2)
        dwmapi.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(text_color), ctypes.sizeof(text_color))
    except (AttributeError, OSError, ValueError) as exc:
        logging.getLogger(__name__).debug("Nepodarilo sa nastaviť čierny title bar: %s", exc)
