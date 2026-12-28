from __future__ import annotations
#FP: [V3|app:C] | Lokálny inštalátor projektu do %LOCALAPPDATA% vrátane ikony, zástupcov a registrácie odinštalácie.

import os
import shutil
import subprocess
import sys
import tempfile
import time
import winreg
from collections.abc import Callable
from pathlib import Path

from installer.src.config import get_project_root, load_config


def get_default_install_dir() -> Path:
    cfg = load_config()
    local_app_data = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    return local_app_data / str(cfg.get("install_subdir", cfg.get("app_name", "App")))


def _vbs_escape(val: str) -> str:
    return str(val).replace('"', '""')


def _get_windows_special_folder(reg_value_name: str, fallback: Path) -> Path:
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
        ) as key:
            raw, _ = winreg.QueryValueEx(key, reg_value_name)
            if raw:
                expanded = os.path.expandvars(str(raw))
                if expanded:
                    return Path(expanded)
    except Exception:
        pass
    return fallback


def _resolve_local_source_root(cfg: dict) -> Path:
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
    shortcut_path.parent.mkdir(parents=True, exist_ok=True)
    w_dir = working_dir or target_path.parent
    icon_line = (
        f'oLink.IconLocation = "{_vbs_escape(str(icon_path))}, 0"'
        if icon_path and icon_path.is_file()
        else ""
    )
    args_line = f'oLink.Arguments = "{_vbs_escape(arguments)}"' if arguments else ""
    vbs = (
        'Set oWS = WScript.CreateObject("WScript.Shell")\n'
        f'Set oLink = oWS.CreateShortcut("{_vbs_escape(str(shortcut_path))}")\n'
        f'oLink.TargetPath = "{_vbs_escape(str(target_path))}"\n'
        f"{args_line}\n"
        f'oLink.WorkingDirectory = "{_vbs_escape(str(w_dir))}"\n'
        f'oLink.Description = "{_vbs_escape(description)}"\n'
        f"{icon_line}\n"
        "oLink.Save\n"
    )
    tmp_vbs = Path(tempfile.gettempdir()) / f"shortcut_{int(time.time() * 1000)}.vbs"
    tmp_vbs.write_text(vbs, encoding="utf-16")
    try:
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = subprocess.SW_HIDE
        res = subprocess.run(
            ["cscript", "//Nologo", str(tmp_vbs)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            creationflags=0x08000000,
            startupinfo=si,
        )
        if res.returncode != 0:
            err = (res.stderr or res.stdout or f"exit code {res.returncode}").strip()
            raise RuntimeError(f"Nepodarilo sa vytvoriť zástupcu '{shortcut_path.name}': {err}")
    finally:
        if tmp_vbs.exists():
            tmp_vbs.unlink(missing_ok=True)


def register_uninstall_in_windows(app_dir: Path, version: str) -> None:
    cfg = load_config()
    app_name = str(cfg.get("app_name", "App"))
    author = str(cfg.get("app_author", ""))
    exe_name = str(cfg.get("executable_name", f"{app_name}.exe"))
    shortcut_name = str(cfg.get("shortcut_name", f"{app_name}.lnk"))
    reg_key = str(cfg.get("uninstall_reg_key", f"Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\{app_name}"))

    uninst_bat = app_dir / "uninstall.bat"
    uninst_content = (
        "@echo off\n"
        f"taskkill /F /IM {exe_name} >nul 2>&1\n"
        "timeout /t 1 >nul\n"
        f'del /f /q "{os.path.expanduser("~")}\\Desktop\\{shortcut_name}" >nul 2>&1\n'
        f'del /f /q "{os.environ.get("APPDATA", "")}\\Microsoft\\Windows\\Start Menu\\Programs\\{shortcut_name}" >nul 2>&1\n'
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
    except Exception:
        pass


def _resolve_pythonw(root_dir: Path) -> str:
    for rel in (Path(".venv") / "Scripts" / "pythonw.exe", Path("venv") / "Scripts" / "pythonw.exe"):
        cand = root_dir / rel
        if cand.is_file():
            return str(cand)
    python_exe = Path(sys.executable)
    pythonw_cand = python_exe.parent / "pythonw.exe"
    if pythonw_cand.is_file():
        return str(pythonw_cand)
    return shutil.which("pythonw.exe") or sys.executable


def execute_local_installation(
    progress_cb: Callable[[str, int], None] | None = None,
) -> tuple[str, Path]:
    cfg = load_config()
    root_dir = _resolve_local_source_root(cfg)
    app_name = str(cfg.get("app_name", root_dir.name))
    ver = str(cfg.get("app_version", "0.1.0"))
    entry_script = str(cfg.get("entry_script", "src/main.py")).strip() or "src/main.py"
    shortcut_name = str(cfg.get("shortcut_name", f"{app_name}.lnk"))
    app_dir = get_default_install_dir()

    if progress_cb:
        progress_cb("Čistím cieľový adresár...", 25)
    if app_dir.exists():
        for item in app_dir.iterdir():
            if item.name in ("data", "db_config.json", ".env", "webview_profile", "browser_profile"):
                continue
            if item.is_dir():
                shutil.rmtree(item, ignore_errors=True)
            else:
                try:
                    item.unlink(missing_ok=True)
                except PermissionError:
                    pass
    app_dir.mkdir(parents=True, exist_ok=True)

    if progress_cb:
        progress_cb("Kopírujem súbory aplikácie...", 55)
    exclude_dirs = {
        ".git", ".venv", "venv", "__pycache__", "build", "dist",
        "dist_installer", ".idea", ".vscode", ".env", "logs",
    }
    exclude_files = {"codebase.zip", "codebase.zip.tmp", "patch.pyw", "map.zip", "docs.zip"}
    for item in root_dir.iterdir():
        if item.name in exclude_dirs or item.name in exclude_files:
            continue
        if item.name == "data" and (app_dir / "data").exists():
            continue
        dest = app_dir / item.name
        if item.is_dir():
            shutil.copytree(item, dest, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".env"))
        elif item.is_file():
            shutil.copy2(item, dest)

    run_script = app_dir / "run.pyw"
    if entry_script != "run.pyw" or not run_script.is_file():
        entry_literal = repr(entry_script)
        nl = chr(10)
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
            "except Exception:",
            "    pass",
            "",
            f"ENTRY_PATH = ROOT_DIR / {entry_literal}",
            "if ENTRY_PATH.is_file():",
            "    runpy.run_path(str(ENTRY_PATH), run_name='__main__')",
        ]
        run_script.write_text(nl.join(run_lines) + nl, encoding="utf-8")

    if progress_cb:
        progress_cb("Vytváram zástupcov...", 85)
    pythonw_exe = _resolve_pythonw(root_dir)
    default_ico = app_dir / "src" / "gui" / "icons" / "codeup_app.ico"
    if not default_ico.is_file():
        try:
            from src.gui.theme.app_icon import generate_app_ico

            generate_app_ico(app_dir)
        except (ImportError, OSError, RuntimeError, ValueError):
            pass
    configured_ico = app_dir / str(cfg.get("icon_path", "src/gui/icons/codeup_app.ico"))
    ico_file = configured_ico if configured_ico.is_file() else default_ico

    desktop = _get_windows_special_folder("Desktop", Path.home() / "Desktop")
    start_menu = _get_windows_special_folder(
        "Programs",
        Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
        / "Microsoft"
        / "Windows"
        / "Start Menu"
        / "Programs",
    )
    create_windows_shortcut(Path(pythonw_exe), desktop / shortcut_name, app_name, f'"{run_script}"', app_dir, ico_file)
    create_windows_shortcut(Path(pythonw_exe), start_menu / shortcut_name, app_name, f'"{run_script}"', app_dir, ico_file)
    register_uninstall_in_windows(app_dir, ver)
    if progress_cb:
        progress_cb("Lokálna inštalácia dokončená!", 100)
    return pythonw_exe, run_script
