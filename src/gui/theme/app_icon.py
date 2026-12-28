from __future__ import annotations
#FP: [V3|ui:C] | Načítanie ikonky aplikácie CodeUp a nastavenie Windows AppUserModelID pre správnu ikonu na paneli úloh.
#FD: id=ui.theme.app_icon | triggers=load_app_icon,get_icon_path,set_windows_app_id | inputs=app_id | outputs=QIcon,Path

import ctypes
import logging
import os
from pathlib import Path
from typing import Final

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_LOG = logging.getLogger(__name__)
DEFAULT_APP_USER_MODEL_ID: Final[str] = "CodeUp.Desktop.App"
_ICONS_DIR: Final[Path] = Path(__file__).resolve().parent.parent / "icons"
_SVG_FILENAME: Final[str] = "codeup_app.svg"
_ICO_FILENAME: Final[str] = "codeup_app.ico"
CODEUP_APP_SVG: Final[str] = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
    '<defs>'
    '<linearGradient id="cuBg" x1="0%" y1="0%" x2="100%" y2="100%">'
    '<stop offset="0%" stop-color="#143D2B"/>'
    '<stop offset="55%" stop-color="#1E6B45"/>'
    '<stop offset="100%" stop-color="#2EA043"/>'
    '</linearGradient>'
    '<linearGradient id="cuBorder" x1="0%" y1="0%" x2="100%" y2="100%">'
    '<stop offset="0%" stop-color="#6EE7B7"/>'
    '<stop offset="100%" stop-color="#22C55E"/>'
    '</linearGradient>'
    '</defs>'
    '<rect x="4" y="4" width="56" height="56" rx="14" fill="url(#cuBg)" stroke="url(#cuBorder)" stroke-width="2.5"/>'
    '<text x="32" y="41" text-anchor="middle" font-family="Segoe UI, Inter, Arial, sans-serif" '
    'font-size="28" font-weight="800" letter-spacing="-1" fill="#ECFDF5">Cu</text>'
    '</svg>'
)


def get_icon_path(app_root: Path | None = None) -> Path:
    """Vráti cestu ku kanonickej ikonke aplikácie (.svg s fallbackom na .ico)."""
    icons_dir = (app_root / "src" / "gui" / "icons") if app_root is not None else _ICONS_DIR
    svg_path = icons_dir / _SVG_FILENAME
    if svg_path.is_file():
        return svg_path
    return icons_dir / _ICO_FILENAME


def _render_svg_multi_size(svg_bytes: bytes) -> QIcon:
    renderer = QSvgRenderer(QByteArray(svg_bytes))
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()
        icon.addPixmap(pixmap)
    return icon


def load_app_icon(app_root: Path | None = None) -> QIcon:
    """Načíta zelenú ikonu CodeUp s písmenami Cu z src/gui/icons/codeup_app.svg."""
    icon_path = get_icon_path(app_root=app_root)
    if icon_path.is_file() and icon_path.suffix.lower() == ".svg":
        return _render_svg_multi_size(icon_path.read_bytes())
    if icon_path.is_file():
        return QIcon(str(icon_path))
    _LOG.debug("Používam vstavanú Cu SVG ikonu (súbor nebol nájdený: %s)", icon_path)
    return _render_svg_multi_size(CODEUP_APP_SVG.encode("utf-8"))


def set_windows_app_id(app_id: str = DEFAULT_APP_USER_MODEL_ID) -> None:
    """Nastaví AppUserModelID na Windows, aby taskbar zobrazoval ikonu CodeUp."""
    if os.name != "nt":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except (AttributeError, OSError) as exc:
        _LOG.debug("Nepodarilo sa nastaviť AppUserModelID: %s", exc)
