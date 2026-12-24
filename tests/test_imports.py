from __future__ import annotations
#FP: [V3|test:C] | Dynamický import modulov v src/ s kontrolou nulových import-time vedľajších efektov.

import contextlib
import importlib
import io
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "src"


def _discover_src_modules() -> list[str]:
    modules: list[str] = []
    for path in sorted(SRC_DIR.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        rel = path.relative_to(ROOT).with_suffix("")
        parts = list(rel.parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
        if parts:
            modules.append(".".join(parts))
    return modules


def test_all_src_modules_import_without_side_effects() -> None:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    modules = _discover_src_modules()
    assert modules, "V priečinku src/ neboli nájdené žiadne Python moduly."
    cwd_before = Path.cwd()
    for module_name in modules:
        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()
        sys.modules.pop(module_name, None)
        with (
            contextlib.redirect_stdout(stdout_buf),
            contextlib.redirect_stderr(stderr_buf),
        ):
            importlib.import_module(module_name)
        assert stdout_buf.getvalue() == "", (
            f"Modul {module_name} vypísal pri importe na stdout."
        )
        assert stderr_buf.getvalue() == "", (
            f"Modul {module_name} vypísal pri importe na stderr."
        )
        assert Path.cwd() == cwd_before, (
            f"Modul {module_name} zmenil pracovný priečinok pri importe."
        )
