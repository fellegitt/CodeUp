from __future__ import annotations
#FP: [V3|app:C] | Primárny spúšťač lokálneho inštalátora aplikácie do %LOCALAPPDATA%.

import sys
from pathlib import Path

INSTALLER_DIR = Path(__file__).resolve().parent
ROOT_DIR = INSTALLER_DIR.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from installer.src.installer_gui import main as run_installer_gui
from src.services.local_installer import InstallOptions, default_install_dir, install_local


def main() -> None:
    args = sys.argv[1:]
    if "--silent" in args:
        options = InstallOptions(source_root=ROOT_DIR, install_dir=default_install_dir())
        res = install_local(options)
        if res.is_fail:
            raise SystemExit(res.error or "Lokálna inštalácia zlyhala.")
    else:
        run_installer_gui()


if __name__ == "__main__":
    main()
