from __future__ import annotations
#FP: [V3|app:C] | Koreňový spúšťač aplikácie CodeUp bez konzolového okna s automatickým výberom .venv.

import ctypes
import os
import subprocess
import sys
import traceback
from pathlib import Path


def _app_root() -> Path:
    return Path(__file__).resolve().parent


def _venv_launcher(root: Path) -> Path | None:
    if os.name == "nt":
        for name in ("pythonw.exe", "python.exe"):
            candidate = root / ".venv" / "Scripts" / name
            if candidate.is_file():
                return candidate
        return None
    candidate = root / ".venv" / "bin" / "python"
    return candidate if candidate.is_file() else None


def _is_running_in_venv(root: Path) -> bool:
    venv_dir = (root / ".venv").resolve()
    try:
        return Path(sys.executable).resolve().is_relative_to(venv_dir)
    except ValueError:
        return False


def _relaunch_in_venv(root: Path, launcher: Path) -> int:
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    subprocess.Popen(
        [str(launcher), str(Path(__file__).resolve()), *sys.argv[1:]],
        cwd=str(root),
        creationflags=creationflags,
    )
    return 0


def _report_startup_error(root: Path, exc: BaseException) -> None:
    log_dir = root / ".codeup" / "logs"
    details = traceback.format_exc()
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / "startup_error.log").write_text(details, encoding="utf-8")
    except OSError:
        pass
    if os.name == "nt":
        msg = f"Nepodarilo sa spustiť CodeUp:\n{exc}\n\nPodrobnosti boli uložené do startup_error.log."
        try:
            ctypes.windll.user32.MessageBoxW(0, msg, "CodeUp - Chyba štartu", 0x10)
        except (AttributeError, OSError):
            pass


def launch() -> int:
    """Spustí CodeUp v jeho virtuálnom prostredí .venv bez konzolového okna."""
    root = _app_root()
    if not _is_running_in_venv(root):
        venv_exe = _venv_launcher(root)
        if venv_exe is not None:
            return _relaunch_in_venv(root, venv_exe)
    root_str = str(root)
    if root_str not in sys.path:
        sys.path.insert(0, root_str)
    try:
        from src.main import main
        return int(main(sys.argv))
    except Exception as exc:  # noqa: BLE001
        _report_startup_error(root, exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(launch())
