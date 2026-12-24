from __future__ import annotations
#FP: [V3|ui:C] | Načítanie ikonky aplikácie CodeUp a nastavenie Windows AppUserModelID pre správnu ikonu na paneli úloh.
#FD: id=ui.theme.app_icon | triggers=load_app_icon,get_icon_path,set_windows_app_id | inputs=app_id | outputs=QIcon,Path

import ctypes
import logging
import os
from pathlib import Path
from typing import Final

from PySide6.QtGui import QIcon

_LOG = logging.getLogger(__name__)
DEFAULT_APP_USER_MODEL_ID: Final[str] = "CodeUp.Desktop.App"
_ICONS_DIR: Final[Path] = Path(__file__).resolve().parent.parent / "icons"
_ICO_FILENAME: Final[str] = "codeup_app.ico"
_SVG_FILENAME: Final[str] = "codeup_app.svg"


def get_icon_path(app_root: Path | None = None) -> Path:
    """Vráti cestu ku kanonickej ikonke aplikácie (.ico s fallbackom na .svg)."""
    icons_dir = (app_root / "src" / "gui" / "icons") if app_root is not None else _ICONS_DIR
    ico_path = icons_dir / _ICO_FILENAME
    if ico_path.is_file():
        return ico_path
    return icons_dir / _SVG_FILENAME


def load_app_icon(app_root: Path | None = None) -> QIcon:
    """Načíta QIcon aplikácie CodeUp z priečinka src/gui/icons."""
    icon_path = get_icon_path(app_root=app_root)
    if not icon_path.is_file():
        _LOG.warning("Ikonka aplikácie nebola nájdená: %s", icon_path)
        return QIcon()
    return QIcon(str(icon_path))


def set_windows_app_id(app_id: str = DEFAULT_APP_USER_MODEL_ID) -> None:
    """Nastaví AppUserModelID na Windows, aby taskbar zobrazoval ikonu CodeUp."""
    if os.name != "nt":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except (AttributeError, OSError) as exc:
        _LOG.debug("Nepodarilo sa nastaviť AppUserModelID: %s", exc)
