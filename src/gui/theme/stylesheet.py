from __future__ import annotations
#FP: [V3|ui:C] | Moderná tmavá téma PySide6 s dynamickým akcentom, čistým icon-only UI a garantovaným kontrastom.
#FD: id=ui.theme | triggers=build_palette,build_stylesheet,apply_theme,apply_tooltip | inputs=accent_color,QApplication,QWidget | outputs=QSS

import ctypes
import logging
import os
from pathlib import Path
from typing import Final

from PySide6.QtWidgets import QApplication, QWidget

from src.domain.constants import DEFAULT_PROJECT_ACCENT
from src.domain.models_project import AppearanceConfig, normalize_hex_color

PALETTE: Final[dict[str, str]] = {
    "bg_main": "#1E1E1E",
    "bg_panel": "#252526",
    "bg_nav": "#252526",
    "bg_input": "#2D2D30",
    "bg_hover": "#323236",
    "border": "#3E3E42",
    "text_primary": "#E0E0E0",
    "text_muted": "#969696",
    "accent": DEFAULT_PROJECT_ACCENT,
    "accent_hover": "#35A4DD",
    "accent_teal": "#4EC9B0",
    "accent_text": "#FFFFFF",
    "badge_bg": "#243442",
    "badge_border": DEFAULT_PROJECT_ACCENT,
    "danger": "#D13438",
    "danger_hover": "#A8282C",
    "warning_text": "#F4B41A",
    "danger_text": "#F48771",
    "success_text": "#4EC9B0",
}


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    c = normalize_hex_color(hex_color) or DEFAULT_PROJECT_ACCENT
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


def _blend_hex(base: str, tint: str, factor: float) -> str:
    br, bg, bb = _hex_to_rgb(base)
    tr, tg, tb = _hex_to_rgb(tint)
    inv = 1.0 - factor
    r, g, b = (max(0, min(255, int(x * inv + y * factor))) for x, y in ((br, tr), (bg, tg), (bb, tb)))
    return f"#{r:02X}{g:02X}{b:02X}"


def readable_text_on_color(hex_color: str) -> str:
    r, g, b = _hex_to_rgb(hex_color)
    return "#1B1C1E" if (0.299 * r + 0.587 * g + 0.114 * b) / 255.0 > 0.62 else "#FFFFFF"


_TINT_SCALES: Final[dict[str, float]] = {
    "neutral": 0.0,
    "subtle": 1.0,
    "tinted": 1.8,
}

_DENSITY_PADDINGS: Final[dict[str, tuple[str, str, str]]] = {
    "compact": ("2px 7px", "4px 10px", "3px 12px 3px 8px"),
    "normal": ("4px 10px", "6px 14px", "5px 18px 5px 10px"),
    "comfortable": ("6px 12px", "8px 18px", "7px 22px 7px 12px"),
}


def build_palette(
    accent_color: str | None = None,
    *,
    surface_tint: str = "neutral",
    bg_color: str = "#1E1E1E",
    surface_color: str = "#252526",
) -> dict[str, str]:
    resolved = normalize_hex_color(accent_color) or DEFAULT_PROJECT_ACCENT
    base_bg = normalize_hex_color(bg_color) or PALETTE["bg_main"]
    base_surface = normalize_hex_color(surface_color) or PALETTE["bg_panel"]
    base_input = _blend_hex(base_surface, "#FFFFFF", 0.05)
    base_hover = _blend_hex(base_surface, "#FFFFFF", 0.10)
    base_border = _blend_hex(base_surface, "#FFFFFF", 0.16)
    scale = _TINT_SCALES.get(surface_tint, 0.0)
    p = dict(PALETTE)
    p["bg_main"] = _blend_hex(base_bg, resolved, 0.06 * scale)
    p["bg_nav"] = _blend_hex(base_surface, resolved, 0.08 * scale)
    p["bg_panel"] = _blend_hex(base_surface, resolved, 0.10 * scale)
    p["bg_input"] = _blend_hex(base_input, resolved, 0.08 * scale)
    p["bg_hover"] = _blend_hex(base_hover, resolved, 0.14 * scale)
    p["border"] = _blend_hex(base_border, resolved, 0.22 * scale)
    p["accent"] = resolved
    p["accent_hover"] = _blend_hex(resolved, "#FFFFFF", 0.14)
    p["accent_text"] = readable_text_on_color(resolved)
    p["badge_bg"] = _blend_hex(p["bg_panel"], resolved, max(0.16, 0.22 * scale))
    p["badge_border"] = resolved
    p["accent_teal"] = _blend_hex(resolved, "#FFFFFF", 0.25)
    return p


def _chevron_down_qss_url() -> str:
    return (Path(__file__).resolve().parent.parent / "icons" / "chevron_down.svg").as_posix()


def _build_controls_qss(p: dict[str, str], app_cfg: AppearanceConfig) -> str:
    # FUNCTION-EXCEPTION: declarative_qss_template
    chev_url = _chevron_down_qss_url()
    r = app_cfg.border_radius
    ctrl_pad, tab_pad, _menu_pad = _DENSITY_PADDINGS.get(app_cfg.density, _DENSITY_PADDINGS["normal"])
    ef = app_cfg.editor_font_family
    es = app_cfg.editor_font_size
    log_es = max(10, es - 1)
    return (
        f'QCheckBox {{ background: transparent; color: {p["text_primary"]}; spacing: 6px; }}\n'
        f'QCheckBox::indicator, QTreeWidget::indicator {{ width: 13px; height: 13px; border: 1px solid #5B6475; border-radius: {min(r, 4)}px; background-color: {p["bg_input"]}; }}\n'
        f'QCheckBox::indicator:hover, QTreeWidget::indicator:hover {{ border-color: {p["accent"]}; }}\n'
        f'QCheckBox::indicator:checked, QTreeWidget::indicator:checked {{ background-color: {p["accent"]}; border: 1px solid {p["accent"]}; }}\n'
        f'QTreeWidget::indicator:indeterminate {{ background-color: {p["badge_bg"]}; border: 1px solid {p["accent"]}; }}\n'
        f'QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {{ background-color: {p["bg_input"]}; color: {p["text_primary"]}; border: 1px solid {p["border"]}; border-radius: {r}px; padding: {ctrl_pad}; selection-background-color: {p["accent"]}; selection-color: {p["accent_text"]}; }}\n'
        f'QComboBox {{ padding-right: 26px; min-height: 20px; }}\n'
        f'QComboBox:hover, QLineEdit:hover {{ border-color: #4E5566; background-color: {p["bg_hover"]}; }}\n'
        f'QComboBox:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border: 1px solid {p["accent"]}; }}\n'
        f'QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: top right; width: 22px; border: none; background: transparent; }}\n'
        f'QComboBox::down-arrow {{ image: url("{chev_url}"); width: 12px; height: 12px; margin-right: 6px; }}\n'
        f'QComboBox QAbstractItemView {{ background-color: {p["bg_panel"]}; color: {p["text_primary"]}; border: 1px solid {p["border"]}; border-radius: {r}px; padding: 4px; selection-background-color: {p["badge_bg"]}; selection-color: {p["text_primary"]}; outline: none; }}\n'
        f'QComboBox QAbstractItemView::item {{ padding: 5px 10px; border-radius: {max(0, r - 2)}px; min-height: 22px; }}\n'
        f'QComboBox QAbstractItemView::item:hover {{ background-color: {p["bg_hover"]}; }}\n'
        f'QPlainTextEdit, QTextBrowser, QTreeWidget, QListWidget {{ background-color: {p["bg_main"]}; color: {p["text_primary"]}; border: none; border-radius: 0px; padding: 6px 8px; selection-background-color: {p["accent"]}; selection-color: {p["accent_text"]}; }}\n'
        f'QPlainTextEdit#promptTextEdit {{ background-color: {p["bg_main"]}; padding: 10px 14px; font-family: "{ef}", "Consolas", monospace; font-size: {es}px; }}\n'
        f'QPlainTextEdit#outputLogEdit {{ background-color: {p["bg_nav"]}; padding: 8px 12px; font-family: "{ef}", "Consolas", monospace; font-size: {log_es}px; }}\n'
        f'QTreeWidget#fileTreeWidget {{ background-color: {p["bg_panel"]}; padding: 2px 4px; }}\n'
        f'QProgressBar#taskProgressBar {{ background-color: transparent; border: none; max-height: 2px; min-height: 2px; }}\n'
        f'QProgressBar#taskProgressBar::chunk {{ background-color: {p["accent"]}; }}\n'
        f'QProgressBar#wipProgressBar {{ background-color: {p["bg_input"]}; border: 1px solid {p["border"]}; border-radius: {min(r, 6)}px; text-align: center; color: {p["text_primary"]}; min-height: 16px; max-height: 16px; font-size: 11px; }}\n'
        f'QProgressBar#wipProgressBar::chunk {{ background-color: {p["accent"]}; border-radius: {max(0, min(r, 6) - 1)}px; }}\n'
        f'QTabWidget::pane {{ border: 1px solid {p["border"]}; border-radius: {r}px; background-color: {p["bg_panel"]}; }}\n'
        f'QTabBar::tab {{ background-color: transparent; color: {p["text_muted"]}; border: none; border-bottom: 2px solid transparent; padding: {tab_pad}; margin-right: 2px; }}\n'
        f'QTabBar::tab:hover {{ color: {p["text_primary"]}; background-color: {p["bg_hover"]}; }}\n'
        f'QTabBar::tab:selected {{ color: {p["text_primary"]}; border-bottom: 2px solid {p["accent"]}; }}\n'
        f'QHeaderView::section {{ background-color: {p["bg_panel"]}; color: {p["text_muted"]}; border: none; border-bottom: 1px solid {p["border"]}; padding: 4px 6px; font-weight: 600; font-size: 11px; text-transform: uppercase; }}\n'
        f'QTreeWidget::item {{ padding: 2px 2px; border: none; }}\n'
        f'QTreeWidget::item:hover, QListWidget::item:hover {{ background-color: {p["bg_hover"]}; }}\n'
        f'QTreeWidget::item:selected, QListWidget::item:selected {{ background-color: {p["badge_bg"]}; color: {p["text_primary"]}; }}\n'
        f'QListWidget#instructionsNavList {{ background-color: {p["bg_nav"]}; border: 1px solid {p["border"]}; border-radius: {r}px; padding: 4px; outline: none; }}\n'
        f'QListWidget#instructionsNavList::item {{ padding: 6px 10px; border-radius: {max(0, r - 1)}px; margin-bottom: 2px; }}\n'
        f'QListWidget#instructionsNavList::item:selected {{ background-color: {p["badge_bg"]}; color: {p["text_primary"]}; border-left: 2px solid {p["accent"]}; }}\n'
        f'QToolButton {{ background: transparent; color: {p["text_primary"]}; border: 1px solid transparent; border-radius: {r}px; padding: 3px; min-width: 16px; min-height: 16px; }}\n'
        f'QToolButton:hover {{ background-color: {p["bg_hover"]}; }}\n'
        f'QToolButton:checked {{ background-color: {p["badge_bg"]}; border: 1px solid {p["accent"]}; }}\n'
        f'QToolButton:disabled {{ opacity: 0.35; color: {p["text_muted"]}; }}\n'
        f'QToolButton#navRailBtn {{ background: transparent; border: none; border-left: 2px solid transparent; border-radius: 0px; padding: 6px 4px; min-width: 28px; min-height: 24px; }}\n'
        f'QToolButton#navRailBtn:hover {{ background-color: {p["bg_hover"]}; }}\n'
        f'QToolButton#navRailBtn:checked {{ background-color: transparent; border: none; border-left: 2px solid {p["accent"]}; }}\n'
        f'QToolButton#primaryButton {{ background-color: {p["accent"]}; color: {p["accent_text"]}; border: none; border-radius: {r}px; padding: 4px; min-width: 16px; min-height: 16px; }}\n'
        f'QToolButton#primaryButton:hover {{ background-color: {p["accent_hover"]}; }}\n'
        f'QToolButton#dangerButton {{ background-color: {p["danger"]}; color: #FFFFFF; border: none; border-radius: {r}px; padding: 4px; min-width: 16px; min-height: 16px; }}\n'
        f'QToolButton#dangerButton:hover {{ background-color: {p["danger_hover"]}; }}\n'
        f'QToolButton#thumbRemoveBtn {{ min-width: 18px; min-height: 18px; padding: 1px; border-radius: {max(0, r - 1)}px; }}\n'
        f'QSplitter::handle {{ background-color: {p["border"]}; width: 3px; height: 3px; }} QSplitter::handle:hover {{ background-color: {p["accent"]}; }}\n'
        f'QScrollBar:vertical, QScrollBar:horizontal {{ background: transparent; border: none; width: 8px; height: 8px; }}\n'
        f'QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{ background-color: #3A3F4B; border-radius: 4px; min-height: 24px; min-width: 24px; }}\n'
        f'QScrollBar::handle:hover {{ background-color: {p["text_muted"]}; }}\n'
        f'QScrollBar::add-line, QScrollBar::sub-line {{ width: 0px; height: 0px; }}\n'
        f'QToolTip {{ background-color: {p["bg_panel"]}; color: {p["text_primary"]}; border: 1px solid {p["border"]}; border-radius: {r}px; padding: 4px 8px; }}\n'
    )


def build_stylesheet(accent_color: str | None = None, *, appearance: AppearanceConfig | None = None) -> str:
    """Vráti moderný plochý tmavý QSS štýl s globálnym nastavením vzhľadu."""
    # FUNCTION-EXCEPTION: declarative_qss_template
    app_cfg = appearance if appearance is not None else AppearanceConfig(accent_color=accent_color or DEFAULT_PROJECT_ACCENT)
    p = build_palette(app_cfg.accent_color, surface_tint=app_cfg.surface_tint, bg_color=app_cfg.bg_color, surface_color=app_cfg.surface_color)
    r = app_cfg.border_radius
    _ctrl_pad, _tab_pad, menu_pad = _DENSITY_PADDINGS.get(app_cfg.density, _DENSITY_PADDINGS["normal"])
    ui_size = app_cfg.ui_font_size
    muted_size = max(10, ui_size - 1)
    base = (
        f'QWidget {{ background-color: {p["bg_main"]}; color: {p["text_primary"]}; font-family: "Segoe UI", "Inter", sans-serif; font-size: {ui_size}px; }}\n'
        f'QMainWindow, QDialog {{ background-color: {p["bg_main"]}; }}\n'
        f'QMenuBar {{ background-color: {p["bg_nav"]}; color: {p["text_primary"]}; border: none; border-bottom: 1px solid {p["border"]}; padding: 1px 6px; font-size: {muted_size}px; }}\n'
        f'QMenuBar::item {{ background: transparent; padding: 4px 9px; border-radius: {r}px; }}\n'
        f'QMenuBar::item:selected {{ background-color: {p["bg_hover"]}; }}\n'
        f'QMenu {{ background-color: {p["bg_panel"]}; color: {p["text_primary"]}; border: 1px solid {p["border"]}; border-radius: {r}px; padding: 4px; }}\n'
        f'QMenu::item {{ padding: {menu_pad}; border-radius: {max(0, r - 1)}px; }}\n'
        f'QMenu::item:selected {{ background-color: {p["accent"]}; color: {p["accent_text"]}; }}\n'
        f'QFrame#topBar {{ background-color: {p["bg_panel"]}; border: none; border-bottom: 1px solid {p["border"]}; }}\n'
        f'QFrame#leftNavBar {{ background-color: {p["bg_nav"]}; border: none; border-right: 1px solid {p["border"]}; }}\n'
        f'QFrame#statusBarFrame {{ background-color: {p["bg_nav"]}; border: none; border-top: 1px solid {p["border"]}; }}\n'
        f'QFrame#collapsibleSidebar, QFrame#collapsedStrip {{ background-color: {p["bg_panel"]}; border: none; border-left: 1px solid {p["border"]}; }}\n'
        f'QFrame#panelCard {{ background-color: {p["bg_main"]}; border: none; border-radius: 0px; }}\n'
        f'QGroupBox {{ background-color: {p["bg_panel"]}; border: 1px solid {p["border"]}; border-radius: {r}px; }}\n'
        f'QFrame#commandBar {{ background-color: {p["bg_panel"]}; border: none; border-top: 1px solid {p["border"]}; border-bottom: 1px solid {p["border"]}; border-radius: 0px; }}\n'
        f'QFrame#screenshotStrip {{ background-color: {p["bg_nav"]}; border: none; border-top: 1px solid {p["border"]}; border-radius: 0px; }}\n'
        f'QFrame#screenshotThumbCard {{ background-color: {p["bg_panel"]}; border: 1px solid {p["border"]}; border-radius: {r}px; }}\n'
        f'QFrame#autoContinueBanner {{ background-color: {p["badge_bg"]}; border: none; border-bottom: 1px solid {p["badge_border"]}; border-radius: 0px; }}\n'
        f'QLabel {{ background: transparent; color: {p["text_primary"]}; }}\n'
        f'QLabel#mutedLabel {{ color: {p["text_muted"]}; font-size: {muted_size}px; }}\n'
        f'QLabel#sidebarTitleLabel {{ color: {p["text_muted"]}; font-size: 11px; font-weight: 600; letter-spacing: 0.6px; }}\n'
        f'QLabel#warningLabel {{ color: {p["warning_text"]}; font-weight: 600; }}\n'
        f'QLabel#dangerLabel {{ color: {p["danger_text"]}; font-weight: 600; }}\n'
        f'QLabel#successLabel {{ color: {p["success_text"]}; font-weight: 600; }}\n'
        f'QLabel#tokenBadge {{ background-color: {p["badge_bg"]}; color: {p["accent_teal"]}; border: 1px solid {p["badge_border"]}; border-radius: 10px; padding: 1px 8px; font-size: 11px; font-weight: 600; }}\n'
        f'QLabel#wipBadge {{ background: transparent; color: {p["text_muted"]}; border: none; padding: 0px 2px; font-size: 10px; font-weight: 600; }}\n'
        f'QLabel#wipBadge[failed="true"] {{ color: {p["danger_text"]}; }}\n'
        f'QToolButton#cmdActionBtn {{ background: transparent; border: 1px solid transparent; border-radius: {max(0, r - 1)}px; padding: 2px; min-width: 20px; min-height: 20px; }}\n'
        f'QToolButton#cmdActionBtn:hover {{ background-color: {p["bg_hover"]}; border-color: transparent; }}\n'
        f'QToolButton#cmdActionBtn:checked {{ background-color: {p["badge_bg"]}; border: 1px solid {p["accent"]}; }}\n'
    )
    return base + _build_controls_qss(p, app_cfg)


def apply_theme(app: QApplication, accent_color: str | None = None, *, appearance: AppearanceConfig | None = None) -> None:
    app.setStyle("Fusion")
    app.setStyleSheet(build_stylesheet(accent_color, appearance=appearance))


def apply_tooltip(widget: QWidget, text: str, enabled: bool) -> None:
    widget.setToolTip(text if enabled else "")


def apply_dark_title_bar(widget: QWidget, color_hex: str = "#1F1F1F") -> None:
    if os.name != "nt":
        return
    try:
        hwnd = int(widget.winId())
        if hwnd == 0:
            return
        dwm = ctypes.windll.dwmapi
        dark = ctypes.c_int(1)
        for attr in (20, 19):
            dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(dark), ctypes.sizeof(dark))
        r, g, b = _hex_to_rgb(color_hex)
        dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(ctypes.c_int((b << 16) | (g << 8) | r)), 4)
        dwm.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(ctypes.c_int(0x00F2EAE6)), 4)
    except (AttributeError, OSError, ValueError) as exc:
        logging.getLogger(__name__).debug("Nepodarilo sa nastaviť tmavý title bar: %s", exc)
