from __future__ import annotations
#FP: [V3|ui:C] | Profesionálna tmavá téma PySide6 v štýle VS Code bez čierneho textu a s podporou QToolButton.
#FD: id=ui.theme | triggers=build_stylesheet,apply_theme,apply_tooltip | inputs=QApplication,QWidget,tooltip_text | outputs=QSS

from typing import Final

from PySide6.QtWidgets import QApplication, QWidget

PALETTE: Final[dict[str, str]] = {
    "bg_main": "#1E1E1E",
    "bg_panel": "#252526",
    "bg_nav": "#333333",
    "bg_input": "#3C3C3C",
    "bg_hover": "#2A2D2E",
    "border": "#3E3E42",
    "text_primary": "#CCCCCC",
    "text_muted": "#858585",
    "accent": "#007ACC",
    "accent_hover": "#1C97EA",
    "accent_teal": "#4EC9B0",
    "accent_text": "#FFFFFF",
    "badge_bg": "#1F3640",
    "badge_border": "#007ACC",
    "danger": "#C53030",
    "danger_hover": "#9B2C2C",
    "warning_text": "#CCA700",
    "danger_text": "#F48771",
    "success_text": "#89D185",
}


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
        f"color: {p['accent_text']}; }}\n"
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
        f"QToolButton#navButton:hover {{ background-color: {p['bg_hover']}; color: {p['accent_text']}; }}\n"
        f'QToolButton#navButton[active="true"] {{ background-color: transparent; color: {p["accent_text"]}; '
        f"border-left: 2px solid {p['accent']}; }}\n"
        f"QToolButton#primaryButton {{ background-color: {p['accent']}; color: {p['accent_text']}; "
        "border: none; border-radius: 4px; padding: 5px 10px; font-weight: 600; }\n"
        f"QToolButton#primaryButton:hover {{ background-color: {p['accent_hover']}; }}\n"
        f"QToolButton#dangerButton {{ background-color: {p['danger']}; color: {p['accent_text']}; "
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


def build_stylesheet() -> str:
    """Vráti QSS štýl v štýle VS Code s garantovaným kontrastom bez QPushButton rámikov."""
    p = PALETTE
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


def apply_theme(app: QApplication) -> None:
    """Aplikuje Fusion štýl a VS Code tému na inštanciu QApplication."""
    app.setStyle("Fusion")
    app.setStyleSheet(build_stylesheet())


def apply_tooltip(widget: QWidget, text: str, enabled: bool) -> None:
    """Nastaví alebo skryje slovenský tooltip podľa globálneho nastavenia."""
    widget.setToolTip(text if enabled else "")
