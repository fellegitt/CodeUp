from __future__ import annotations
#FP: [V3|ui:C] | Kontrastná minimalistická tmavá téma PySide6 bez čierneho textu na čiernom pozadí a správa tooltipov.
#FD: id=ui.theme | triggers=build_stylesheet,apply_theme,apply_tooltip | inputs=QApplication,QWidget,tooltip_text | outputs=QSS

from typing import Final

from PySide6.QtWidgets import QApplication, QWidget

PALETTE: Final[dict[str, str]] = {
    "bg_main": "#1E222A",
    "bg_panel": "#252A34",
    "bg_input": "#171A21",
    "bg_hover": "#2E3543",
    "border": "#363E4E",
    "text_primary": "#E6EAF2",
    "text_muted": "#9AA4B2",
    "accent": "#3B82F6",
    "accent_hover": "#2563EB",
    "accent_text": "#FFFFFF",
    "danger": "#DC2626",
    "danger_hover": "#B91C1C",
}


def build_stylesheet() -> str:
    """Vráti QSS štýl s garantovaným kontrastom bez čierneho textu na tmavom pozadí."""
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
    QFrame#panelCard, QGroupBox {{
        background-color: {p['bg_panel']};
        border: 1px solid {p['border']};
        border-radius: 6px;
        padding: 6px;
    }}
    QLabel {{
        background-color: transparent;
        color: {p['text_primary']};
    }}
    QLabel#mutedLabel {{
        color: {p['text_muted']};
    }}
    QLineEdit, QPlainTextEdit, QTextBrowser, QSpinBox, QTreeWidget, QListWidget {{
        background-color: {p['bg_input']};
        color: {p['text_primary']};
        border: 1px solid {p['border']};
        border-radius: 4px;
        padding: 4px 6px;
        selection-background-color: {p['accent']};
        selection-color: {p['accent_text']};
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
    QTabWidget::pane {{
        border: 1px solid {p['border']};
        background-color: {p['bg_panel']};
        border-radius: 4px;
    }}
    QTabBar::tab {{
        background-color: {p['bg_main']};
        color: {p['text_muted']};
        border: 1px solid {p['border']};
        padding: 6px 12px;
        border-top-left-radius: 4px;
        border-top-right-radius: 4px;
    }}
    QTabBar::tab:selected {{
        background-color: {p['bg_panel']};
        color: {p['text_primary']};
    }}
    QToolTip {{
        background-color: {p['bg_input']};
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
