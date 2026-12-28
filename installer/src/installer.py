from __future__ import annotations
#FP: [V3|app:C] | Lokálny inštalátor projektu do %LOCALAPPDATA% delegujúci ikonu a skratky na src/services/local_installer.py.

import logging
import os
import shutil
import sys
import winreg
from collections.abc import Callable
from pathlib import Path
from typing import Any

from installer.src.config import get_project_root, load_config
from src.services.local_installer import (
    APP_ICON_REL_PATH,
    create_windows_shortcut as _canonical_create_windows_shortcut,
    ensure_app_icon,
    get_desktop_shortcut_path,
    get_start_menu_programs_dir,
    get_start_menu_shortcut_path,
)

_LOG = logging.getLogger(__name__)
_PRESERVE_ITEMS = frozenset({"data", "db_config.json", ".env", "webview_profile", "browser_profile"})
_EXCLUDE_DIRS = frozenset({
    ".git", ".venv", "venv", "__pycache__", "build", "dist",
    "dist_installer", ".idea", ".vscode", ".env", "logs",
})
_EXCLUDE_FILES = frozenset({"codebase.zip", "codebase.zip.tmp", "patch.pyw", "map.zip", "docs.zip"})


def get_default_install_dir() -> Path:
    """Vráti predvolený cieľový priečinok lokálnej inštalácie."""
    cfg = load_config()
    local_app_data = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    return local_app_data / str(cfg.get("install_subdir", cfg.get("app_name", "App")))


def _resolve_local_source_root(cfg: dict[str, Any]) -> Path:
    entry_rel = str(cfg.get("entry_script", "src/main.py")).strip() or "src/main.py"
    candidates = [get_project_root()]
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.extend([exe_dir, exe_dir.parent, exe_dir.parent.parent])
    candidates.append(Path.cwd().resolve())
    for cand in candidates:
        if (cand / "config.json").is_file() or (cand / entry_rel).is_file() or (cand / "installer" / "run.pyw").is_file():
            return cand.resolve()
    raise RuntimeError("Koreňový priečinok zdrojových súborov aplikácie sa nenašiel.")


def create_windows_shortcut(
    target_path: Path,
    shortcut_path: Path,
    description: str,
    arguments: str = "",
    working_dir: Path | None = None,
    icon_path: Path | None = None,
) -> None:
    """Deleguje vytvorenie Windows .lnk zástupcu na kanonický modul local_installer."""
    res = _canonical_create_windows_shortcut(
        shortcut_path=shortcut_path,
        target_exe=target_path,
        arguments=arguments,
        working_dir=working_dir,
        icon_path=icon_path,
        description=description,
    )
    if res.is_fail:
        raise RuntimeError(res.error or f"Nepodarilo sa vytvoriť zástupcu '{shortcut_path.name}'.")


def register_uninstall_in_windows(app_dir: Path, version: str) -> None:
    """Zaregistruje odinštalátor a vytvorí uninstall.bat so zhodnými cestami skratiek."""
    cfg = load_config()
    app_name = str(cfg.get("app_name", "App"))
    author = str(cfg.get("app_author", ""))
    exe_name = str(cfg.get("executable_name", f"{app_name}.exe"))
    shortcut_name = str(cfg.get("shortcut_name", f"{app_name}.lnk"))
    reg_key = str(cfg.get("uninstall_reg_key", f"Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\{app_name}"))

    desktop_lnk = get_desktop_shortcut_path(shortcut_name)
    start_menu_lnk = get_start_menu_shortcut_path(shortcut_name)
    start_menu_cleanup = f'del /f /q "{start_menu_lnk}" >nul 2>&1\n'
    if start_menu_lnk.parent != get_start_menu_programs_dir():
        start_menu_cleanup += f'rd "{start_menu_lnk.parent}" >nul 2>&1\n'

    uninst_bat = app_dir / "uninstall.bat"
    uninst_content = (
        "@echo off\n"
        f"taskkill /F /IM {exe_name} >nul 2>&1\n"
        "timeout /t 1 >nul\n"
        f'del /f /q "{desktop_lnk}" >nul 2>&1\n'
        f"{start_menu_cleanup}"
        f'reg delete "HKCU\\{reg_key}" /f >nul 2>&1\n'
        f'rd /s /q "{app_dir!s}" >nul 2>&1\n'
        "exit\n"
    )
    uninst_bat.write_text(uninst_content, encoding="utf-8")

    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, reg_key) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, app_name)
            winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, version)
            if author:
                winreg.SetValueEx(key, "Publisher", 0, winreg.REG_SZ, author)
            winreg.SetValueEx(key, "InstallLocation", 0, winreg.REG_SZ, str(app_dir))
            winreg.SetValueEx(key, "UninstallString", 0, winreg.REG_SZ, f'cmd.exe /c "{uninst_bat!s}"')
            winreg.SetValueEx(key, "NoModify", 0, winreg.REG_DWORD, 1)
            winreg.SetValueEx(key, "NoRepair", 0, winreg.REG_DWORD, 1)
    except OSError as exc:
        _LOG.warning("Registrácia odinštalácie do Windows registrov zlyhala: %s", exc)


def _resolve_pythonw(root_dir: Path) -> str:
    for rel in (Path(".venv") / "Scripts" / "pythonw.exe", Path("venv") / "Scripts" / "pythonw.exe"):
        cand = root_dir / rel
        if cand.is_file():
            return str(cand)
    pythonw_cand = Path(sys.executable).parent / "pythonw.exe"
    if pythonw_cand.is_file():
        return str(pythonw_cand)
    return shutil.which("pythonw.exe") or sys.executable


def _clean_install_dir(app_dir: Path) -> None:
    if app_dir.exists():
        for item in app_dir.iterdir():
            if item.name in _PRESERVE_ITEMS:
                continue
            if item.is_dir():
                shutil.rmtree(item, ignore_errors=True)
            else:
                try:
                    item.unlink(missing_ok=True)
                except PermissionError as exc:
                    _LOG.debug("Súbor '%s' nebolo možné odstrániť: %s", item, exc)
    app_dir.mkdir(parents=True, exist_ok=True)


def _copy_project_tree(root_dir: Path, app_dir: Path) -> None:
    for item in root_dir.iterdir():
        if item.name in _EXCLUDE_DIRS or item.name in _EXCLUDE_FILES:
            continue
        if item.name == "data" and (app_dir / "data").exists():
            continue
        dest = app_dir / item.name
        if item.is_dir():
            shutil.copytree(item, dest, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".env"))
        elif item.is_file():
            shutil.copy2(item, dest)


def _write_run_wrapper(app_dir: Path, entry_script: str) -> Path:
    run_script = app_dir / "run.pyw"
    if entry_script == "run.pyw" and run_script.is_file():
        return run_script
    run_lines = [
        "from __future__ import annotations",
        "",
        "import runpy",
        "import sys",
        "from pathlib import Path",
        "",
        "ROOT_DIR = Path(__file__).resolve().parent",
        "if str(ROOT_DIR) not in sys.path:",
        "    sys.path.insert(0, str(ROOT_DIR))",
        "",
        "_LOGS_DIR = ROOT_DIR / 'logs'",
        "try:",
        "    _LOGS_DIR.mkdir(parents=True, exist_ok=True)",
        "    for _txt in list(_LOGS_DIR.glob('*.txt')):",
        "        _txt.unlink(missing_ok=True)",
        "    (_LOGS_DIR / 'errors.json').write_text('[]' + chr(10), encoding='utf-8')",
        "except OSError:",
        "    pass",
        "",
        f"ENTRY_PATH = ROOT_DIR / {entry_script!r}",
        "if ENTRY_PATH.is_file():",
        "    runpy.run_path(str(ENTRY_PATH), run_name='__main__')",
    ]
    run_script.write_text("\n".join(run_lines) + "\n", encoding="utf-8")
    return run_script


def execute_local_installation(
    progress_cb: Callable[[str, int], None] | None = None,
) -> tuple[str, Path]:
    """Vykoná lokálnu inštaláciu projektu a vytvorí zástupcov cez kanonický local_installer."""
    cfg = load_config()
    root_dir = _resolve_local_source_root(cfg)
    app_name = str(cfg.get("app_name", root_dir.name))
    ver = str(cfg.get("app_version", "0.1.0"))
    entry_script = str(cfg.get("entry_script", "src/main.py")).strip() or "src/main.py"
    shortcut_name = str(cfg.get("shortcut_name", f"{app_name}.lnk"))
    app_dir = get_default_install_dir()

    if progress_cb:
        progress_cb("Čistím cieľový adresár...", 25)
    _clean_install_dir(app_dir)

    if progress_cb:
        progress_cb("Kopírujem súbory aplikácie...", 55)
    _copy_project_tree(root_dir, app_dir)
    run_script = _write_run_wrapper(app_dir, entry_script)

    if progress_cb:
        progress_cb("Vytváram zástupcov...", 85)
    pythonw_exe = _resolve_pythonw(root_dir)
    ico_file = ensure_app_icon(app_dir, custom_rel_path=str(cfg.get("icon_path", APP_ICON_REL_PATH)))
    desktop_lnk = get_desktop_shortcut_path(shortcut_name)
    start_menu_lnk = get_start_menu_shortcut_path(shortcut_name)
    create_windows_shortcut(Path(pythonw_exe), desktop_lnk, app_name, f'"{run_script}"', app_dir, ico_file)
    create_windows_shortcut(Path(pythonw_exe), start_menu_lnk, app_name, f'"{run_script}"', app_dir, ico_file)
    register_uninstall_in_windows(app_dir, ver)
    if progress_cb:
        progress_cb("Lokálna inštalácia dokončená!", 100)
    return pythonw_exe, run_script
