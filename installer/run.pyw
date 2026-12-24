# Primárny spúšťač lokálneho inštalátora aplikácie do %LOCALAPPDATA%.
from __future__ import annotations

import sys
from pathlib import Path

INSTALLER_DIR = Path(__file__).resolve().parent
ROOT_DIR = INSTALLER_DIR.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from installer.src.installer import execute_local_installation
from installer.src.installer_gui import main as run_installer_gui


def main() -> None:
    args = sys.argv[1:]
    if "--silent" in args:
        execute_local_installation()
    else:
        run_installer_gui()


if __name__ == "__main__":
    main()
