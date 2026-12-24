from __future__ import annotations
#FP: [V3|ui:C] | Generátor jednotných MS/VS Code SVG ikon pre QToolButton a QAction bez externých závislostí.
#FD: id=ui.theme.icons | triggers=get_icon | inputs=icon_name,color,size | outputs=QIcon

from typing import Final

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_SVG_PATHS: Final[dict[str, str]] = {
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
}


def get_icon(name: str, color: str = "#CCCCCC", size: int = 20) -> QIcon:
    """Vykreslí jednotnú MS/VS Code vektorovú SVG ikonu pre daný kľúč."""
    body = _SVG_PATHS.get(name, _SVG_PATHS["overview"])
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" fill="{color}">'
        f"{body}</svg>"
    )
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return QIcon(pixmap)
