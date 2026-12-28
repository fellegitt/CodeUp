from __future__ import annotations
#FP: [V3|svc:C] | Vytvorenie nového projektu s voliteľným .venv a GIT repozitárom.
#FD: id=svc.project_creator | triggers=create_new_project | inputs=parent_dir,name,create_venv,create_git | outputs=Result[Path]

import subprocess
import sys
from pathlib import Path

from src.domain.result import Result

_DEFAULT_GITIGNORE = (
    ".venv/\n"
    "venv/\n"
    "__pycache__/\n"
    "*.py[cod]\n"
    ".pytest_cache/\n"
    ".ruff_cache/\n"
    ".codeup/\n"
    ".env\n"
)


def _validate_project_name(name: str) -> str:
    clean = name.strip()
    if not clean:
        raise ValueError("Názov projektu nesmie byť prázdny.")
    if any(sep in clean for sep in ("/", "\\", ":", "*", "?", '"', "<", ">", "|")):
        raise ValueError("Názov projektu obsahuje nepovolené znaky.")
    if clean in (".", ".."):
        raise ValueError("Neplatný názov projektu.")
    return clean


def _init_venv(target_dir: Path) -> Result[None]:
    venv_dir = target_dir / ".venv"
    if venv_dir.is_dir():
        return Result.ok(None)
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "venv", str(venv_dir)],
            cwd=target_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return Result.fail(f"Vytvorenie .venv zlyhalo: {exc}", error_code="VENV_ERROR")
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        return Result.fail(f"Vytvorenie .venv zlyhalo: {detail or proc.returncode}", error_code="VENV_ERROR")
    return Result.ok(None)


def _init_git(target_dir: Path) -> Result[None]:
    gitignore = target_dir / ".gitignore"
    if not gitignore.exists():
        gitignore.write_text(_DEFAULT_GITIGNORE, encoding="utf-8")
    if (target_dir / ".git").is_dir():
        return Result.ok(None)
    try:
        proc = subprocess.run(
            ["git", "init"],
            cwd=target_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return Result.fail(f"Inicializácia GIT zlyhala: {exc}", error_code="GIT_ERROR")
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        return Result.fail(f"Inicializácia GIT zlyhala: {detail or proc.returncode}", error_code="GIT_ERROR")
    return Result.ok(None)


def create_new_project(
    parent_dir: Path,
    name: str,
    *,
    create_venv: bool = True,
    create_git: bool = True,
) -> Result[Path]:
    """Vytvorí priečinok projektu a voliteľne inicializuje .venv a GIT."""
    try:
        clean_name = _validate_project_name(name)
    except ValueError as exc:
        return Result.fail(str(exc), error_code="INVALID_PROJECT_NAME")
    if not str(parent_dir).strip():
        return Result.fail("Vyberte cieľový priečinok.", error_code="INVALID_DIR")
    target = parent_dir.resolve() / clean_name
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return Result.fail(f"Vytvorenie priečinka zlyhalo: {exc}", error_code="IO_ERROR")
    if create_venv and (venv_res := _init_venv(target)).is_fail:
        return Result.fail(venv_res.error or "Chyba pri vytváraní .venv.", venv_res.error_code or "VENV_ERROR")
    if create_git and (git_res := _init_git(target)).is_fail:
        return Result.fail(git_res.error or "Chyba pri inicializácii GIT.", git_res.error_code or "GIT_ERROR")
    return Result.ok(target)
