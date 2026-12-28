from __future__ import annotations
#FP: [V3|svc:C] | Inštalátor aplikácie CodeUp do %LOCALAPPDATA%/CodeUp s prípravou .venv, ikonkou a skratkami.
#FD: id=svc.local_installer | triggers=install_local,uninstall_local,default_install_dir | inputs=InstallOptions | outputs=Result[InstallResult]

import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Final

from src.domain.constants import UTF8_ENCODING
from src.domain.result import Result

_LOG = logging.getLogger(__name__)
APP_DISPLAY_NAME: Final[str] = "CodeUp"
MANIFEST_FILENAME: Final[str] = "install_manifest.json"
VENV_TIMEOUT_SEC: Final[int] = 180
PIP_TIMEOUT_SEC: Final[int] = 300
SHORTCUT_TIMEOUT_SEC: Final[int] = 30

_COPY_FILES: Final[tuple[str, ...]] = ("start.pyw", "requirements.txt", "pyproject.toml")
_COPY_DIRS: Final[tuple[str, ...]] = ("src", "rules")
_IGNORE_NAMES: Final[frozenset[str]] = frozenset({
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".git",
    ".venv",
    ".codeup",
})


@dataclass(frozen=True, slots=True)
class InstallOptions:
    """Konfigurácia lokálnej inštalácie aplikácie CodeUp."""

    source_root: Path
    install_dir: Path
    create_desktop_shortcut: bool = True
    create_start_menu_shortcut: bool = True
    install_dependencies: bool = True


@dataclass(frozen=True, slots=True)
class InstallResult:
    """Výsledok úspešnej lokálnej inštalácie aplikácie CodeUp."""

    install_dir: Path
    venv_pythonw: Path
    launcher_path: Path
    icon_path: Path
    shortcuts: tuple[Path, ...] = ()


def default_install_dir() -> Path:
    """Vráti predvolený cieľový priečinok %LOCALAPPDATA%/CodeUp."""
    if os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
        base = Path(local_app_data) if local_app_data else (Path.home() / "AppData" / "Local")
        return base / APP_DISPLAY_NAME
    return Path.home() / ".local" / "share" / APP_DISPLAY_NAME


def _venv_executables(install_dir: Path) -> tuple[Path, Path]:
    if os.name == "nt":
        scripts = install_dir / ".venv" / "Scripts"
        return scripts / "python.exe", scripts / "pythonw.exe"
    bin_dir = install_dir / ".venv" / "bin"
    return bin_dir / "python", bin_dir / "python"


def _run_hidden(args: list[str], cwd: Path, timeout: int) -> Result[str]:
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        proc = subprocess.run(
            args,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding=UTF8_ENCODING,
            errors="replace",
            timeout=timeout,
            check=False,
            creationflags=creationflags,
        )
    except subprocess.TimeoutExpired:
        return Result.fail(f"Príkaz vypršal po {timeout}s: {' '.join(args)}", "INSTALL_TIMEOUT")
    except OSError as exc:
        return Result.fail(f"Nepodarilo sa spustiť príkaz: {exc}", "INSTALL_OS_ERROR")
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()[-800:]
        return Result.fail(f"Príkaz zlyhal (exit={proc.returncode}): {detail}", "INSTALL_CMD_FAILED")
    return Result.ok(proc.stdout)


def _ignore_filter(_directory: str, names: list[str]) -> set[str]:
    return {name for name in names if name in _IGNORE_NAMES or name.endswith(".pyc")}


def _copy_app_files(source_root: Path, install_dir: Path) -> Result[None]:
    try:
        install_dir.mkdir(parents=True, exist_ok=True)
        for rel_file in _COPY_FILES:
            src_file = source_root / rel_file
            if src_file.is_file():
                shutil.copy2(src_file, install_dir / rel_file)
        for rel_dir in _COPY_DIRS:
            src_dir = source_root / rel_dir
            dst_dir = install_dir / rel_dir
            if not src_dir.is_dir():
                return Result.fail(f"Chýba zdrojový priečinok: {src_dir}", "MISSING_SOURCE")
            if dst_dir.exists():
                shutil.rmtree(dst_dir)
            shutil.copytree(src_dir, dst_dir, ignore=_ignore_filter)
    except OSError as exc:
        return Result.fail(f"Kopírovanie súborov aplikácie zlyhalo: {exc}", "COPY_FAILED")
    return Result.ok(None)


def _prepare_venv(install_dir: Path, install_deps: bool) -> Result[tuple[Path, Path]]:
    py_exe, pyw_exe = _venv_executables(install_dir)
    if not py_exe.is_file():
        res = _run_hidden([sys.executable, "-m", "venv", str(install_dir / ".venv")], install_dir, VENV_TIMEOUT_SEC)
        if res.is_fail:
            return Result.fail(res.error or "Vytvorenie .venv zlyhalo.", res.error_code or "VENV_FAILED")
    req_file = install_dir / "requirements.txt"
    if install_deps and req_file.is_file():
        pip_res = _run_hidden(
            [str(py_exe), "-m", "pip", "install", "--disable-pip-version-check", "-r", str(req_file)],
            install_dir,
            PIP_TIMEOUT_SEC,
        )
        if pip_res.is_fail:
            return Result.fail(pip_res.error or "Inštalácia závislostí zlyhala.", pip_res.error_code or "PIP_FAILED")
    return Result.ok((py_exe, pyw_exe if pyw_exe.is_file() else py_exe))


def _ps_escape(value: str) -> str:
    return value.replace("'", "''")


def _create_windows_shortcut(
    shortcut_path: Path,
    target_exe: Path,
    arguments: str,
    working_dir: Path,
    icon_path: Path,
) -> Result[Path]:
    if os.name != "nt":
        return Result.ok(shortcut_path)
    shortcut_path.parent.mkdir(parents=True, exist_ok=True)
    script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$sc = $ws.CreateShortcut('{_ps_escape(str(shortcut_path))}'); "
        f"$sc.TargetPath = '{_ps_escape(str(target_exe))}'; "
        f"$sc.Arguments = '{_ps_escape(arguments)}'; "
        f"$sc.WorkingDirectory = '{_ps_escape(str(working_dir))}'; "
        f"$sc.IconLocation = '{_ps_escape(str(icon_path))},0'; "
        "$sc.Description = 'CodeUp - lokálny pracovný nástroj pre AI vývoj'; "
        "$sc.Save()"
    )
    res = _run_hidden(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        working_dir,
        SHORTCUT_TIMEOUT_SEC,
    )
    if res.is_fail:
        return Result.fail(res.error or "Vytvorenie skratky zlyhalo.", res.error_code or "SHORTCUT_FAILED")
    return Result.ok(shortcut_path)


def _shortcut_targets(options: InstallOptions) -> list[Path]:
    targets: list[Path] = []
    if options.create_desktop_shortcut:
        targets.append(Path.home() / "Desktop" / f"{APP_DISPLAY_NAME}.lnk")
    if options.create_start_menu_shortcut:
        app_data = os.environ.get("APPDATA", "").strip()
        base = Path(app_data) if app_data else (Path.home() / "AppData" / "Roaming")
        targets.append(base / "Microsoft" / "Windows" / "Start Menu" / "Programs" / APP_DISPLAY_NAME / f"{APP_DISPLAY_NAME}.lnk")
    return targets


def _write_manifest(install_dir: Path, shortcuts: tuple[Path, ...]) -> Result[Path]:
    payload = {
        "app_name": APP_DISPLAY_NAME,
        "installed_at": datetime.now(timezone.utc).isoformat(),
        "install_dir": str(install_dir),
        "shortcuts": [str(path) for path in shortcuts],
    }
    manifest_path = install_dir / MANIFEST_FILENAME
    try:
        fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", suffix=".json", dir=str(install_dir))
        tmp_path = Path(tmp_name)
        with os.fdopen(fd, "w", encoding=UTF8_ENCODING, newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp_path, manifest_path)
    except OSError as exc:
        return Result.fail(f"Zápis manifestu inštalácie zlyhal: {exc}", "MANIFEST_ERROR")
    return Result.ok(manifest_path)


def install_local(
    options: InstallOptions,
    on_progress: Callable[[str], None] | None = None,
) -> Result[InstallResult]:
    """Nainštaluje CodeUp do cieľového priečinka v AppData/Local vrátane .venv a skratiek."""
    report = on_progress or (lambda _msg: None)
    if not (options.source_root / "src").is_dir():
        return Result.fail("Zdrojový priečinok neobsahuje adresár src/.", "INVALID_SOURCE")
    report("Kopírujem súbory aplikácie CodeUp...")
    copy_res = _copy_app_files(options.source_root, options.install_dir)
    if copy_res.is_fail:
        return Result.fail(copy_res.error or "Kopírovanie zlyhalo.", copy_res.error_code or "COPY_FAILED")
    report("Pripravujem virtuálne prostredie .venv a závislosti...")
    venv_res = _prepare_venv(options.install_dir, options.install_dependencies)
    if venv_res.is_fail:
        return Result.fail(venv_res.error or "Príprava .venv zlyhala.", venv_res.error_code or "VENV_FAILED")
    py_exe, pyw_exe = venv_res.unwrap()
    launcher = options.install_dir / "start.pyw"
    icon_path = options.install_dir / "src" / "gui" / "icons" / "codeup_app.ico"
    if not icon_path.is_file() and py_exe.is_file():
        ico_cmd = "from pathlib import Path; from src.gui.theme.app_icon import generate_app_ico; generate_app_ico(Path('.'))"
        ico_res = _run_hidden([str(py_exe), "-c", ico_cmd], options.install_dir, SHORTCUT_TIMEOUT_SEC)
        if ico_res.is_fail:
            _LOG.debug("Generovanie codeup_app.ico počas inštalácie preskočené: %s", ico_res.error)
    created_shortcuts: list[Path] = []
    if os.name == "nt":
        report("Vytváram skratky s ikonkou CodeUp...")
        for target_lnk in _shortcut_targets(options):
            sc_res = _create_windows_shortcut(target_lnk, pyw_exe, f'"{launcher}"', options.install_dir, icon_path)
            if sc_res.is_fail:
                return Result.fail(sc_res.error or "Chyba skratky.", sc_res.error_code or "SHORTCUT_FAILED")
            created_shortcuts.append(sc_res.unwrap())
    manifest_res = _write_manifest(options.install_dir, tuple(created_shortcuts))
    if manifest_res.is_fail:
        return Result.fail(manifest_res.error or "Chyba manifestu.", manifest_res.error_code or "MANIFEST_ERROR")
    report("Inštalácia aplikácie CodeUp bola dokončená.")
    return Result.ok(
        InstallResult(
            install_dir=options.install_dir,
            venv_pythonw=pyw_exe,
            launcher_path=launcher,
            icon_path=icon_path,
            shortcuts=tuple(created_shortcuts),
        )
    )


def _remove_manifest_shortcuts(manifest_path: Path) -> None:
    if not manifest_path.is_file():
        return
    try:
        data = json.loads(manifest_path.read_text(encoding=UTF8_ENCODING))
    except (OSError, json.JSONDecodeError) as exc:
        _LOG.warning("Manifest inštalácie '%s' sa nepodarilo načítať: %s", manifest_path, exc)
        return
    shortcuts = data.get("shortcuts", []) if isinstance(data, dict) else []
    for raw_sc in shortcuts:
        sc_path = Path(str(raw_sc))
        if sc_path.is_file():
            sc_path.unlink(missing_ok=True)


def uninstall_local(install_dir: Path) -> Result[bool]:
    """Odstráni lokálnu inštaláciu CodeUp a jej vytvorené skratky podľa manifestu."""
    if not install_dir.exists():
        return Result.ok(False)
    _remove_manifest_shortcuts(install_dir / MANIFEST_FILENAME)
    try:
        shutil.rmtree(install_dir)
    except OSError as exc:
        return Result.fail(f"Nepodarilo sa odstrániť priečinok {install_dir}: {exc}", "UNINSTALL_FAILED")
    return Result.ok(True)
