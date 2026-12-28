from __future__ import annotations
#FP: [V3|ui:C] | Generátor minimalistických SVG ikon, farebných guličiek a jednotných icon-only tlačidiel.
#FD: id=ui.theme.icons | triggers=get_icon,get_switch_icon,get_color_dot_icon,make_icon_button | inputs=icon_name,color,accent_color,size | outputs=QIcon,QToolButton

from pathlib import Path
from typing import Final

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QToolButton, QWidget

from src.domain.constants import DEFAULT_PROJECT_ACCENT
from src.domain.models_project import normalize_hex_color

_ICONS_DIR: Final[Path] = Path(__file__).resolve().parent.parent / "icons"

_SVG_PATHS: Final[dict[str, str]] = {
    "test_run": '<path d="M5 2h6v1H9.5v3.5l3.2 5.3A1.5 1.5 0 0 1 11.4 14H4.6a1.5 1.5 0 0 1-1.3-2.2L6.5 6.5V3H5V2zm2.5 1v3.8L4.3 12.2a.5.5 0 0 0 .4.8h6.6a.5.5 0 0 0 .4-.8L8.5 6.8V3h-1z"/>',
    "prompt": '<path d="M2 2h12v12H2V2zm1 1v10h10V3H3zm2 2h6v1H5V5zm0 2h6v1H5V7zm0 2h4v1H5V9z"/>',
    "wip": '<path d="M2 3h2v2H2V3zm4 0h8v2H6V3zM2 7h2v2H2V7zm4 0h8v2H6V7zm-4 4h2v2H2v-2zm4 0h8v2H6v-2z"/>',
    "questionnaire": '<path d="M8 1a7 7 0 1 0 0 14A7 7 0 0 0 8 1zm0 13a6 6 0 1 1 0-12 6 6 0 0 1 0 12zm-.5-3h1v1h-1v-1zm.5-7a2.5 2.5 0 0 0-2.5 2.5h1A1.5 1.5 0 1 1 8 8v1h1V8a2.5 2.5 0 0 0-1-4z"/>',
    "folder_open": '<path d="M1.5 2h5l1 1.5H14a1 1 0 0 1 1 1V6H1V3a1 1 0 0 1 .5-1zM1 7h14l-1.2 6.2a1 1 0 0 1-1 .8H3.2a1 1 0 0 1-1-.8L1 7z"/>',
    "refresh": '<path d="M13.5 8a5.5 5.5 0 1 1-1.6-3.9L10 6h4V2l-1.4 1.4A6.5 6.5 0 1 0 14.5 8h-1z"/>',
    "rules": '<path d="M8 1L2 3.5v4.3c0 3.7 2.5 6.6 6 7.7 3.5-1.1 6-4 6-7.7V3.5L8 1zm5 6.8c0 3.1-2 5.5-5 6.5-3-1-5-3.4-5-6.5V4.2l5-2.1 5 2.1v3.6z"/>',
    "overview": '<path d="M8 1a7 7 0 1 0 0 14A7 7 0 0 0 8 1zm0 13a6 6 0 1 1 0-12 6 6 0 0 1 0 12zm-.5-7h1v5h-1V7zm0-3h1v1.5h-1V4z"/>',
    "play": '<path d="M4 2.5v11l9-5.5-9-5.5z"/>',
    "settings": '<path d="M9.1 1.2l.4 1.5c.5.1.9.3 1.3.6l1.4-.6 1.2 2-1.1 1c.1.4.1.9 0 1.3l1.1 1-1.2 2-1.4-.6c-.4.3-.8.5-1.3.6l-.4 1.5H6.9l-.4-1.5c-.5-.1-.9-.3-1.3-.6l-1.4.6-1.2-2 1.1-1c-.1-.4-.1-.9 0-1.3l-1.1-1 1.2-2 1.4.6c.4-.3.8-.5 1.3-.6l.4-1.5h2.2zM8 5.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z"/>',
    "book": '<path d="M3 2h9a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1zm1 1v10h8V3H4zm1 2h6v1H5V5zm0 2h6v1H5V7zm0 2h4v1H5V9z"/>',
    "pack": '<path d="M4 2h6l2 2v8H4V2zm1 1v8h6V4.5L9.5 3H5zM2 5h1v8h7v1H2V5z"/>',
    "copy": '<path d="M4 2h8a1 1 0 0 1 1 1v8h-1V3H4V2zM2 5h8a1 1 0 0 1 1 1v8a1 1 0 0 1-1 1H2a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1zm0 1v8h8V6H2z"/>',
    "audit": '<path d="M6.5 1a5.5 5.5 0 1 0 3.5 9.7l3.6 3.6.7-.7-3.6-3.6A5.5 5.5 0 0 0 6.5 1zm0 1a4.5 4.5 0 1 1 0 9 4.5 4.5 0 0 1 0-9z"/>',
    "apply": '<path d="M5 2h6v1h2v11H3V3h2V2zm1 0v1h4V2H6zM4 4v9h8V4H4zm2.5 4.8l1.3 1.3 2.7-2.7.7.7-3.4 3.4-2-2 .7-.7z"/>',
    "undo": '<path d="M6 3L2 6.5 6 10V7.5h4.5a2.5 2.5 0 0 1 0 5H8v1h2.5a3.5 3.5 0 0 0 0-7H6V3z"/>',
    "fix": '<path d="M13.7 3.7l-2.1 2.1-1.4-1.4 2.1-2.1a3.5 3.5 0 0 0-4.6 4.6L2.5 12.1l1.4 1.4 5.2-5.2a3.5 3.5 0 0 0 4.6-4.6z"/>',
    "close": '<path d="M8 7.3l3.6-3.6.7.7L8.7 8l3.6 3.6-.7.7L8 8.7l-3.6 3.6-.7-.7L7.3 8 3.7 4.4l.7-.7L8 7.3z"/>',
    "chevron_left": '<path d="M10.3 3.3L5.6 8l4.7 4.7-.7.7L4.2 8l5.4-5.4.7.7z"/>',
    "chevron_right": '<path d="M5.7 3.3L10.4 8l-4.7 4.7.7.7L11.8 8 6.4 2.6l-.7.7z"/>',
    "add": '<path d="M7.5 3h1v4.5H13v1H8.5V13h-1V8.5H3v-1h4.5V3z"/>',
    "priority": '<path d="M8 2l1.8 3.6 4 .6-2.9 2.8.7 4L8 11.1 4.4 13l.7-4-2.9-2.8 4-.6L8 2z"/>',
    "trash": '<path d="M5 2h6v1h3v1H2V3h3V2zm-1 3h8v9H4V5zm2 2v5h1V7H6zm3 0v5h1V7H9z"/>',
    "clear": '<path d="M2 4h12v1H2V4zm2 3h8v1H4V7zm2 3h4v1H6v-1z"/>',
    "check": '<path d="M13.5 4.2L6.2 11.5 2.5 7.8l.7-.7 3 3 6.6-6.6.7.7z"/>',
    "git": '<path d="M5 3a2 2 0 1 0 1 3.7V9.3A2 2 0 1 0 7 9.3V6.7A2 2 0 0 0 5 3zm6 3a2 2 0 1 0-1 3.7V11a1 1 0 0 1-1 1H7.7a2 2 0 1 0 0 1H9a2 2 0 0 0 2-2V9.7A2 2 0 0 0 11 6z"/>',
    "reset": '<path d="M2.5 8a5.5 5.5 0 1 1 1.6 3.9L6 10H2v4l1.4-1.4A6.5 6.5 0 1 0 1.5 8h1z"/>',
    "cancel": '<path d="M8 1a7 7 0 1 0 0 14A7 7 0 0 0 8 1zm0 1a6 6 0 1 1 0 12A6 6 0 0 1 8 2zm-3 3l6 6-.7.7-6-6L5 5zm6 0l-6 6 .7.7 6-6L11 5z"/>',
    "lock": '<path d="M11 6V4.5a3 3 0 0 0-6 0V6H4a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1V7a1 1 0 0 0-1-1h-1zM6 4.5a2 2 0 1 1 4 0V6H6V4.5zM12 7v6H4V7h8z"/>',
    "search": '<path d="M11.7 10.3l2.6 2.6-.7.7-2.6-2.6a5 5 0 1 1 .7-.7zM7 3a4 4 0 1 0 0 8 4 4 0 0 0 0-8z"/>',
    "new_project": '<path d="M7.5 2H2v12h12V7h-1v6H3V3h4.5V2zm3.5 0h1v2.5H14v1h-2V8h-1V5.5H9v-1h2V2z"/>',
    "save": '<path d="M2 2h9l3 3v9H2V2zm1 1v10h10V5.4L10.6 3H3zm2 0h4v3H5V3zm1 6h4v3H6V9z"/>',
    "browser": '<path d="M8 1a7 7 0 1 0 0 14A7 7 0 0 0 8 1zm5.9 6.5h-2.5a11 11 0 0 0-1-4 6 6 0 0 1 3.5 4zM8 2.1c.9 1.1 1.6 3 1.8 5.4H6.2c.2-2.4.9-4.3 1.8-5.4zM2.1 8.5h2.5c.1 1.5.5 2.9 1 4a6 6 0 0 1-3.5-4zm2.5-1H2.1a6 6 0 0 1 3.5-4c-.5 1.1-.9 2.5-1 4zm3.4 6.4c-.9-1.1-1.6-3-1.8-5.4h3.6c-.2 2.4-.9 4.3-1.8 5.4zm2.4-1.4c.5-1.1.9-2.5 1-4h2.5a6 6 0 0 1-3.5 4z"/>',
    "switch_on": '<path d="M5 4h6a4 4 0 0 1 0 8H5a4 4 0 0 1 0-8zm6 6.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z"/>',
    "switch_off": '<path d="M5 4h6a4 4 0 0 1 0 8H5a4 4 0 0 1 0-8zm0 1a3 3 0 0 0 0 6h6a3 3 0 0 0 0-6H5zm0 5a2 2 0 1 1 0-4 2 2 0 0 1 0 4z"/>',
    "sidebar_right": '<path d="M2 2h12v12H2V2zm1 1v10h6.5V3H3zm7.5 0v10H13V3h-2.5z"/>',
    "arrow_up": '<path d="M8 3l4.5 4.5-.7.7L8.5 4.9V13h-1V4.9L4.2 8.2l-.7-.7L8 3z"/>',
    "arrow_down": '<path d="M8 13l-4.5-4.5.7-.7 3.3 3.3V3h1v8.1l3.3-3.3.7.7L8 13z"/>',
    "about": '<path d="M8 1a7 7 0 1 0 0 14A7 7 0 0 0 8 1zm0 13a6 6 0 1 1 0-12 6 6 0 0 1 0 12zm-.6-7h1.2v4.5H7.4V7zm0-2.5h1.2v1.3H7.4V4.5z"/>',
    "exclamation": '<path d="M7.2 2h1.6v8H7.2V2zm0 9.6h1.6V13.4H7.2v-1.8z"/>',
    "file": '<path d="M3 2h6.5L13 5.5V14H3V2zm1 1v10h8V6H9V3H4zm6 .7V5h1.3L10 3.7z"/>',
}

SWITCH_OFF_COLOR: Final[str] = "#858585"
_ACCENT_ICON_NAMES: Final[frozenset[str]] = frozenset({
    "prompt", "refresh", "overview", "pack", "copy", "reset", "search", "browser", "sidebar_right",
})

ICON_COLORS: Final[dict[str, str]] = {
    "prompt": DEFAULT_PROJECT_ACCENT, "wip": "#5AA438", "questionnaire": "#9E2EC4",
    "folder_open": "#F08A17", "new_project": "#5AA438", "refresh": DEFAULT_PROJECT_ACCENT,
    "rules": "#9E2EC4", "overview": DEFAULT_PROJECT_ACCENT, "test_run": "#4EC9B0",
    "play": "#5AA438", "settings": "#B8BEC8", "book": "#4EC9B0", "pack": DEFAULT_PROJECT_ACCENT,
    "copy": DEFAULT_PROJECT_ACCENT, "audit": "#EC5E1A", "apply": "#5AA438", "undo": "#E53924",
    "fix": "#F4B41A", "close": "#F48771", "add": "#5AA438", "priority": "#F4B41A",
    "trash": "#E53924", "clear": "#EC5E1A", "check": "#5AA438", "git": "#EC5E1A",
    "reset": DEFAULT_PROJECT_ACCENT, "cancel": "#E53924", "lock": "#F4B41A",
    "search": DEFAULT_PROJECT_ACCENT, "save": "#4EC9B0", "browser": DEFAULT_PROJECT_ACCENT,
    "sidebar_right": DEFAULT_PROJECT_ACCENT, "arrow_up": "#9AA4B2", "arrow_down": "#9AA4B2",
    "exclamation": "#F4B41A",
}


def resolve_icon_color(name: str, accent_color: str | None = None) -> str:
    if name in _ACCENT_ICON_NAMES and (norm := normalize_hex_color(accent_color)) is not None:
        return norm
    return ICON_COLORS.get(name, "#E2E5E9")


def _render_svg_icon(svg: str, size: int) -> QIcon:
    renderer = QSvgRenderer(QByteArray(svg.encode()))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return QIcon(pixmap)


def get_icon(name: str, color: str | None = None, size: int = 16, accent_color: str | None = None) -> QIcon:
    """Načíta SVG ikonu z src/gui/icons (s fallbackom) a vykreslí ju v cieľovej farbe."""
    resolved = color if color is not None else resolve_icon_color(name, accent_color)
    svg_file = _ICONS_DIR / f"{name}.svg"
    if svg_file.is_file():
        return _render_svg_icon(svg_file.read_text(encoding="utf-8").replace("currentColor", resolved), size)
    body = _SVG_PATHS.get(name, _SVG_PATHS["overview"])
    return _render_svg_icon(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" fill="{resolved}">{body}</svg>', size)


def get_switch_icon(checked: bool, active_color: str = DEFAULT_PROJECT_ACCENT, size: int = 24) -> QIcon:
    color = (normalize_hex_color(active_color) or DEFAULT_PROJECT_ACCENT) if checked else SWITCH_OFF_COLOR
    return get_icon("switch_on" if checked else "switch_off", color=color, size=size)


def get_color_dot_icon(hex_color: str, size: int = 12) -> QIcon:
    resolved = normalize_hex_color(hex_color) or DEFAULT_PROJECT_ACCENT
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6" fill="{resolved}" stroke="rgba(255,255,255,0.22)" stroke-width="0.9"/></svg>'
    return _render_svg_icon(svg, size)


_FILE_TYPE_ICONS: Final[dict[str, tuple[str, str]]] = {
    ".py": ("file", "#4B8BBE"), ".pyw": ("file", "#4B8BBE"),
    ".json": ("file", "#F4B41A"), ".toml": ("file", "#F08A17"),
    ".yaml": ("file", "#F08A17"), ".yml": ("file", "#F08A17"),
    ".ini": ("file", "#F08A17"), ".cfg": ("file", "#F08A17"),
    ".md": ("book", "#9AA4B2"), ".txt": ("prompt", "#9AA4B2"),
    ".svg": ("overview", "#B388FF"), ".png": ("overview", "#B388FF"),
    ".jpg": ("overview", "#B388FF"), ".jpeg": ("overview", "#B388FF"),
    ".webp": ("overview", "#B388FF"), ".ico": ("overview", "#B388FF"),
    ".dart": ("file", "#4EC9B0"), ".js": ("file", "#F4B41A"),
    ".ts": ("file", "#3178C6"), ".tsx": ("file", "#3178C6"), ".jsx": ("file", "#F4B41A"),
    ".html": ("file", "#EC5E1A"), ".css": ("file", "#4B8BBE"),
    ".sql": ("file", "#4EC9B0"), ".xml": ("file", "#F08A17"), ".csv": ("file", "#5AA438"),
    ".sh": ("file", "#5AA438"), ".ps1": ("file", "#4B8BBE"), ".bat": ("file", "#5AA438"),
    ".gitignore": ("git", "#EC5E1A"), ".env": ("lock", "#F4B41A"),
}
_FILE_ICON_CACHE: dict[tuple[str, str, int], QIcon] = {}


def get_file_type_icon(rel_path: str, *, is_dir: bool = False, size: int = 16) -> QIcon:
    """Vráti kešovanú ikonu priečinka alebo typu súboru podľa prípony."""
    if is_dir:
        icon_name, color = "folder_open", "#F08A17"
    else:
        p = Path(rel_path)
        key = p.suffix.lower() or p.name.lower()
        icon_name, color = _FILE_TYPE_ICONS.get(key, ("file", "#9AA4B2"))
    cache_key = (icon_name, color, size)
    if (cached := _FILE_ICON_CACHE.get(cache_key)) is not None:
        return cached
    icon = get_icon(icon_name, color=color, size=size)
    _FILE_ICON_CACHE[cache_key] = icon
    return icon


def make_icon_button(
    parent: QWidget,
    icon_name: str,
    *,
    obj_name: str = "iconActionBtn",
    icon_color: str | None = None,
    accent_color: str | None = None,
    icon_size: int = 16,
    checkable: bool = False,
) -> QToolButton:
    """Vytvorí moderné icon-only QToolButton bez textu (čisté UI podľa Coding Rules)."""
    btn = QToolButton(parent)
    btn.setObjectName(obj_name)
    btn.setIcon(get_icon(icon_name, color=icon_color, size=icon_size, accent_color=accent_color))
    btn.setIconSize(QSize(icon_size, icon_size))
    btn.setAutoRaise(True)
    btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
    btn.setCheckable(checkable)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    return btn
