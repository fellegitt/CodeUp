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


def build_stylesheet() -> str:
    """Vráti QSS štýl v štýle VS Code s garantovaným kontrastom bez QPushButton rámikov."""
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
    QMenuBar {{
        background-color: {p['bg_panel']};
        color: {p['text_primary']};
        border-bottom: 1px solid {p['border']};
    }}
    QMenuBar::item {{
        background-color: transparent;
        padding: 4px 10px;
    }}
    QMenuBar::item:selected {{
        background-color: {p['bg_hover']};
    }}
    QMenu {{
        background-color: {p['bg_panel']};
        color: {p['text_primary']};
        border: 1px solid {p['border']};
    }}
    QMenu::item {{
        padding: 5px 22px 5px 12px;
    }}
    QMenu::item:selected {{
        background-color: {p['accent']};
        color: {p['accent_text']};
    }}
    QFrame#topBar {{
        background-color: {p['bg_panel']};
        border: none;
        border-bottom: 1px solid {p['border']};
        padding: 4px 8px;
    }}
    QFrame#navSidebar {{
        background-color: {p['bg_nav']};
        border: none;
        border-right: 1px solid {p['border']};
    }}
    QFrame#collapsibleSidebar, QFrame#collapsedStrip {{
        background-color: {p['bg_panel']};
        border: none;
        border-left: 1px solid {p['border']};
    }}
    QFrame#panelCard, QGroupBox {{
        background-color: {p['bg_panel']};
        border: 1px solid {p['border']};
        border-radius: 4px;
        padding: 6px;
    }}
    QFrame#screenshotStrip, QFrame#screenshotThumbCard {{
        background-color: {p['bg_main']};
        border: 1px solid {p['border']};
        border-radius: 4px;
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
        border-radius: 3px;
        padding: 2px 8px;
        font-weight: 600;
    }}
    QFrame#autoContinueBanner {{
        background-color: {p['badge_bg']};
        border: 1px solid {p['badge_border']};
        border-radius: 4px;
        padding: 4px 8px;
    }}
    QLabel#wipBadge {{
        background-color: {p['badge_bg']};
        color: {p['accent_teal']};
        border: 1px solid {p['badge_border']};
        border-radius: 8px;
        padding: 1px 6px;
        font-size: 11px;
        font-weight: 600;
    }}
    QLabel#wipBadge[failed="true"] {{
        background-color: #3B1F1F;
        color: {p['danger_text']};
        border: 1px solid {p['danger']};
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
        border-radius: 3px;
        padding: 4px 6px;
        selection-background-color: {p['accent']};
        selection-color: {p['accent_text']};
    }}
    QPlainTextEdit, QTextBrowser, QTreeWidget, QListWidget {{
        background-color: {p['bg_main']};
    }}
    QComboBox QAbstractItemView {{
        background-color: {p['bg_panel']};
        color: {p['text_primary']};
        border: 1px solid {p['border']};
        selection-background-color: {p['accent']};
        selection-color: {p['accent_text']};
    }}
    QTabWidget::pane {{
        border: 1px solid {p['border']};
        background-color: {p['bg_panel']};
    }}
    QTabBar::tab {{
        background-color: {p['bg_panel']};
        color: {p['text_muted']};
        border: 1px solid {p['border']};
        border-bottom: none;
        padding: 6px 14px;
    }}
    QTabBar::tab:selected {{
        background-color: {p['bg_main']};
        color: {p['text_primary']};
        border-top: 2px solid {p['accent']};
    }}
    QHeaderView::section {{
        background-color: {p['bg_panel']};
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
        color: {p['accent_text']};
    }}
    QToolButton {{
        background-color: transparent;
        color: {p['text_primary']};
        border: none;
        border-radius: 4px;
        padding: 5px 8px;
    }}
    QToolButton:hover {{
        background-color: {p['bg_hover']};
    }}
    QToolButton:disabled {{
        color: {p['text_muted']};
    }}
    QToolButton#iconActionBtn, QToolButton#sidebarToggleBtn, QToolButton#thumbRemoveBtn {{
        background-color: transparent;
        color: {p['text_primary']};
        border: none;
        border-radius: 4px;
        padding: 4px 6px;
    }}
    QToolButton#iconActionBtn:hover, QToolButton#sidebarToggleBtn:hover, QToolButton#thumbRemoveBtn:hover {{
        background-color: {p['bg_hover']};
    }}
    QToolButton#navButton {{
        background-color: transparent;
        color: {p['text_muted']};
        border: none;
        border-left: 2px solid transparent;
        border-radius: 0px;
        padding: 8px;
    }}
    QToolButton#navButton:hover {{
        background-color: {p['bg_hover']};
        color: {p['accent_text']};
    }}
    QToolButton#navButton[active="true"] {{
        background-color: transparent;
        color: {p['accent_text']};
        border-left: 2px solid {p['accent']};
    }}
    QToolButton#primaryButton {{
        background-color: {p['accent']};
        color: {p['accent_text']};
        border: none;
        border-radius: 4px;
        padding: 5px 10px;
        font-weight: 600;
    }}
    QToolButton#primaryButton:hover {{
        background-color: {p['accent_hover']};
    }}
    QToolButton#dangerButton {{
        background-color: {p['danger']};
        color: {p['accent_text']};
        border: none;
        border-radius: 4px;
        padding: 5px 10px;
    }}
    QToolButton#dangerButton:hover {{
        background-color: {p['danger_hover']};
    }}
    QSplitter::handle {{
        background-color: {p['border']};
        width: 1px;
    }}
    QScrollBar:vertical, QScrollBar:horizontal {{
        background-color: {p['bg_main']};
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
    """Aplikuje Fusion štýl a VS Code tému na inštanciu QApplication."""
    app.setStyle("Fusion")
    app.setStyleSheet(build_stylesheet())


def apply_tooltip(widget: QWidget, text: str, enabled: bool) -> None:
    """Nastaví alebo skryje slovenský tooltip podľa globálneho nastavenia."""
    widget.setToolTip(text if enabled else "")
