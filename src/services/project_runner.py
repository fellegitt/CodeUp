from __future__ import annotations
#FP: [V3|svc:C] | Statická a headless kontrola importov + detekcia chýb behu projektu (Python, faulthandler, C++/Qt).
#FD: id=svc.project_runner | triggers=run_static_import_check,run_dynamic_import_check,detect_runtime_error,build_project_error_fix_prompt | inputs=project_root,output,exit_code | outputs=ImportCheckResult,str

import ast
from collections.abc import Sequence
from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
import sys
from typing import Final

from src.domain.constants import UTF8_ENCODING
from src.services.command_runner import compact_error_output
from src.services.repair_planner import extract_affected_files

_SKIP_DIRS: Final[frozenset[str]] = frozenset({".git", ".venv", "venv", "__pycache__", ".codeup"})
_FATAL_MARKERS: Final[tuple[tuple[str, str], ...]] = (
    ("fatal python error", "FatalPythonError"),
    ("segmentation fault", "SegmentationFault"),
    ("windows fatal exception", "WindowsFatalException"),
    ("assert failure", "QtAssertFailure"),
    ("qfatal", "QtFatalError"),
    ("terminate called after throwing", "CppException"),
    ("traceback (most recent call last)", "PythonTraceback"),
    ("modulenotfounderror", "ImportError"),
    ("importerror", "ImportError"),
    ("syntaxerror", "SyntaxError"),
)
_BENIGN_WIN_CODES: Final[tuple[str, ...]] = ("0x8001010d",)


@dataclass(frozen=True, slots=True)
class ImportCheckResult:
    """Výsledok statickej alebo dynamickej headless kontroly importov."""

    passed: bool
    stage: str
    summary: str
    error_output: str = ""
    affected_files: tuple[str, ...] = ()


def resolve_project_python(project_root: Path) -> str:
    """Vráti cestu k Python interpretu z .venv projektu alebo systémový fallback."""
    candidates = (
        project_root / ".venv" / "Scripts" / "python.exe",
        project_root / ".venv" / "bin" / "python",
    )
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return sys.executable


def _module_exists(project_root: Path, module_name: str) -> bool:
    rel = Path(*module_name.split("."))
    return (project_root / rel).with_suffix(".py").is_file() or (project_root / rel / "__init__.py").is_file()


def _iter_src_imports(node: ast.AST) -> list[tuple[int, str]]:
    if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module and node.module.startswith("src."):
        return [(node.lineno, node.module)]
    if isinstance(node, ast.Import):
        return [(node.lineno, alias.name) for alias in node.names if alias.name.startswith("src.")]
    return []


def _check_file_imports(project_root: Path, path: Path) -> list[str]:
    rel = path.relative_to(project_root).as_posix()
    try:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=rel)
    except (OSError, SyntaxError, UnicodeDecodeError) as exc:
        return [f"SYNTAX {rel}: {exc}"]
    return [
        f"MISSING_IMPORT {rel}:{lineno}: '{mod}' neexistuje"
        for node in ast.walk(tree)
        for lineno, mod in _iter_src_imports(node)
        if not _module_exists(project_root, mod)
    ]


def run_static_import_check(project_root: Path) -> ImportCheckResult:
    """Statická AST kontrola syntaxe a lokálnych src.* importov pred spustením."""
    root = Path(project_root).resolve()
    main_py = root / "src" / "main.py"
    if not main_py.is_file():
        return ImportCheckResult(False, "static", "Chýba vstupný súbor src/main.py.", "Súbor src/main.py neexistuje.", ("src/main.py",))
    src_dir = root / "src"
    issues: list[str] = []
    for py_file in sorted(src_dir.rglob("*.py")):
        if any(part in _SKIP_DIRS for part in py_file.relative_to(root).parts):
            continue
        issues.extend(_check_file_imports(root, py_file))
    if not issues:
        return ImportCheckResult(True, "static", "Statická kontrola importov prešla.")
    joined = "\n".join(issues[:40])
    return ImportCheckResult(False, "static", f"Statická kontrola našla {len(issues)} chýb.", joined, extract_affected_files(joined))


def run_dynamic_import_check(project_root: Path, timeout_sec: float = 15.0) -> ImportCheckResult:
    """Dynamický headless test importu src.main (offscreen + faulthandler)."""
    root = Path(project_root).resolve()
    py_exe = resolve_project_python(root)
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONFAULTHANDLER": "1", "PYTHONUNBUFFERED": "1"}
    cmd = [py_exe, "-X", "faulthandler", "-c", "import sys; sys.path.insert(0, '.'); import src.main"]
    try:
        proc = subprocess.run(
            cmd, cwd=root, env=env, capture_output=True, text=True,
            encoding=UTF8_ENCODING, errors="replace", timeout=timeout_sec,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except subprocess.TimeoutExpired:
        return ImportCheckResult(False, "dynamic", "Headless test importu vypršal.", f"Timeout po {timeout_sec}s pri importe src.main.", ("src/main.py",))
    except OSError as exc:
        return ImportCheckResult(False, "dynamic", "Nepodarilo sa spustiť headless kontrolu.", str(exc), ("src/main.py",))
    output = f"{proc.stdout or ''}\n{proc.stderr or ''}".strip()
    has_err, err_kind = detect_runtime_error(output, proc.returncode)
    if not has_err:
        return ImportCheckResult(True, "dynamic", "Dynamický headless test importov prešiel.")
    compact = compact_error_output(output, "") or f"Exit code {proc.returncode} ({err_kind})"
    return ImportCheckResult(False, "dynamic", f"Headless import zlyhal ({err_kind}).", compact, extract_affected_files(compact, ("src/main.py",)))


def detect_runtime_error(output: str, exit_code: int) -> tuple[bool, str]:
    """Rozpozná Python traceback, faulthandler crash, C++/Qt chybu alebo nenulový exit code."""
    lowered = output.lower()
    for marker, kind in _FATAL_MARKERS:
        if marker not in lowered:
            continue
        if marker == "windows fatal exception" and any(code in lowered for code in _BENIGN_WIN_CODES):
            continue
        return True, kind
    if exit_code != 0:
        return True, f"ExitCode({exit_code})"
    return False, ""


def build_project_error_fix_prompt(stage: str, error_output: str, affected_files: Sequence[str] = ()) -> str:
    """Zostaví stručný opravný prompt pre AI z zachytenej chyby importu alebo behu projektu."""
    compact = compact_error_output(error_output, "") or error_output.strip()[:1800]
    files_txt = ", ".join(affected_files) if affected_files else "src/main.py"
    return "\n".join([
        f"Oprav chybu zachytenú vo fáze '{stage}' pri kontrole/spustení projektu (src/main.py).",
        f"Dotknuté súbory: {files_txt}",
        "Výstup chyby:",
        compact,
        "Zachovaj funkčné časti a oprav príčinu minimálnou zmenou.",
    ])
