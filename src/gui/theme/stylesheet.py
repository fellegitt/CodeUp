from __future__ import annotations
#FP: [V3|ui:C] | Kontrastná tmavá téma PySide6 v štýle coDev bez čierneho textu na tmavom pozadí a správa tooltipov.
#FD: id=ui.theme | triggers=build_stylesheet,apply_theme,apply_tooltip | inputs=QApplication,QWidget,tooltip_text | outputs=QSS

from typing import Final

from PySide6.QtWidgets import QApplication, QWidget

PALETTE: Final[dict[str, str]] = {
    "bg_main": "#0F1419",
    "bg_panel": "#161D24",
    "bg_nav": "#121820",
    "bg_input": "#0C1014",
    "bg_hover": "#1F2935",
    "border": "#263241",
    "text_primary": "#E6EDF3",
    "text_muted": "#8B98A5",
    "accent": "#00B8D4",
    "accent_hover": "#009BB5",
    "accent_teal": "#10B981",
    "accent_text": "#FFFFFF",
    "badge_bg": "#112E37",
    "badge_border": "#0E7490",
    "danger": "#DC2626",
    "danger_hover": "#B91C1C",
    "warning_text": "#FBBF24",
    "danger_text": "#F87171",
    "success_text": "#34D399",
}


def build_stylesheet() -> str:
    """Vráti QSS štýl v štýle coDev s garantovaným kontrastom bez čierneho textu."""
    p = PALETTE
    return f"""
    QWidget {{
        background-color: {p['bg_main']};
        color: {p['text_primary']};
        font-family: "Segoe UI", "Inter", sans-serif;
        font-size: 13px;
    }}
    QMainWindow, QDialog {{
        background-color: {p['bg_main']};
    }}
    QFrame#topBar {{
        background-color: {p['bg_nav']};
        border: 1px solid {p['border']};
        border-radius: 6px;
        padding: 4px 8px;
    }}
    QFrame#navSidebar, QFrame#collapsibleSidebar, QFrame#collapsedStrip {{
        background-color: {p['bg_nav']};
        border: 1px solid {p['border']};
        border-radius: 6px;
    }}
    QFrame#panelCard, QGroupBox {{
        background-color: {p['bg_panel']};
        border: 1px solid {p['border']};
        border-radius: 6px;
        padding: 6px;
    }}
    QFrame#screenshotStrip, QFrame#screenshotThumbCard {{
        background-color: {p['bg_input']};
        border: 1px solid {p['border']};
        border-radius: 5px;
    }}
    QLabel {{
        background-color: transparent;
        color: {p['text_primary']};
    }}
    QLabel#mutedLabel {{
        color: {p['text_muted']};
    }}
    QLabel#warningLabel {{
        color: {p['warning_text']};
        font-weight: 600;
    }}
    QLabel#dangerLabel {{
        color: {p['danger_text']};
        font-weight: 600;
    }}
    QLabel#successLabel {{
        color: {p['success_text']};
    }}
    QLabel#tokenBadge {{
        background-color: {p['badge_bg']};
        color: {p['accent_teal']};
        border: 1px solid {p['badge_border']};
        border-radius: 4px;
        padding: 3px 8px;
        font-weight: 600;
    }}
    QCheckBox {{
        background-color: transparent;
        color: {p['text_primary']};
        spacing: 6px;
    }}
    QComboBox, QLineEdit, QPlainTextEdit, QTextBrowser, QSpinBox, QTreeWidget, QListWidget {{
        background-color: {p['bg_input']};
        color: {p['text_primary']};
        border: 1px solid {p['border']};
        border-radius: 4px;
        padding: 4px 6px;
        selection-background-color: {p['accent']};
        selection-color: {p['accent_text']};
    }}
    QComboBox QAbstractItemView {{
        background-color: {p['bg_panel']};
        color: {p['text_primary']};
        border: 1px solid {p['border']};
        selection-background-color: {p['bg_hover']};
    }}
    QHeaderView::section {{
        background-color: {p['bg_nav']};
        color: {p['text_muted']};
        border: none;
        border-bottom: 1px solid {p['border']};
        padding: 4px 6px;
        font-weight: 600;
    }}
    QTreeWidget::item:hover, QListWidget::item:hover {{
        background-color: {p['bg_hover']};
    }}
    QTreeWidget::item:selected, QListWidget::item:selected {{
        background-color: {p['badge_bg']};
        color: {p['text_primary']};
    }}
    QPushButton {{
        background-color: {p['bg_panel']};
        color: {p['text_primary']};
        border: 1px solid {p['border']};
        border-radius: 4px;
        padding: 5px 10px;
    }}
    QPushButton:hover {{
        background-color: {p['bg_hover']};
        border-color: {p['accent']};
    }}
    QPushButton#iconActionBtn, QPushButton#sidebarToggleBtn, QPushButton#thumbRemoveBtn {{
        background-color: {p['bg_panel']};
        color: {p['text_primary']};
        border: 1px solid {p['border']};
        border-radius: 4px;
        padding: 4px 6px;
    }}
    QPushButton#iconActionBtn:hover, QPushButton#sidebarToggleBtn:hover {{
        background-color: {p['bg_hover']};
        border-color: {p['accent']};
    }}
    QPushButton#navButton {{
        background-color: transparent;
        color: {p['text_muted']};
        border: none;
        border-left: 3px solid transparent;
        border-radius: 4px;
        padding: 8px 10px;
        text-align: left;
    }}
    QPushButton#navButton:hover {{
        background-color: {p['bg_hover']};
        color: {p['text_primary']};
    }}
    QPushButton#navButton[active="true"] {{
        background-color: {p['bg_hover']};
        color: {p['text_primary']};
        border-left: 3px solid {p['accent']};
        font-weight: 600;
    }}
    QPushButton#primaryButton {{
        background-color: {p['accent']};
        color: {p['accent_text']};
        border: 1px solid {p['accent']};
        font-weight: 600;
    }}
    QPushButton#primaryButton:hover {{
        background-color: {p['accent_hover']};
    }}
    QPushButton#dangerButton {{
        background-color: {p['danger']};
        color: {p['accent_text']};
        border: 1px solid {p['danger']};
    }}
    QPushButton#dangerButton:hover {{
        background-color: {p['danger_hover']};
    }}
    QSplitter::handle {{
        background-color: {p['border']};
        width: 2px;
    }}
    QScrollBar:vertical, QScrollBar:horizontal {{
        background-color: {p['bg_input']};
        border: none;
        width: 9px;
        height: 9px;
    }}
    QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{
        background-color: {p['border']};
        border-radius: 4px;
        min-height: 24px;
        min-width: 24px;
    }}
    QScrollBar::handle:hover {{
        background-color: {p['text_muted']};
    }}
    QScrollBar::add-line, QScrollBar::sub-line {{
        width: 0px;
        height: 0px;
    }}
    QToolTip {{
        background-color: {p['bg_panel']};
        color: {p['text_primary']};
        border: 1px solid {p['accent']};
        padding: 4px;
    }}
    """


def apply_theme(app: QApplication) -> None:
    """Aplikuje Fusion štýl a kontrastnú tému na inštanciu QApplication."""
    app.setStyle("Fusion")
    app.setStyleSheet(build_stylesheet())


def apply_tooltip(widget: QWidget, text: str, enabled: bool) -> None:
    """Nastaví alebo skryje slovenský tooltip podľa globálneho nastavenia."""
    widget.setToolTip(text if enabled else "")
