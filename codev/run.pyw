# Spúšťač projektu v codev/ delegujúci beh do koreňového priečinka projektu.
from __future__ import annotations

import json
import os
import runpy
import subprocess
import sys
from pathlib import Path

CODEV_DIR = Path(__file__).resolve().parent
PROJECT_DIR = CODEV_DIR.parent
SRC_DIR = PROJECT_DIR / "src"

for _p in (str(SRC_DIR), str(PROJECT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _find_venv_pythonw() -> Path | None:
    for rel in (
        Path(".venv") / "Scripts" / "pythonw.exe",
        Path("venv") / "Scripts" / "pythonw.exe",
        Path(".venv") / "Scripts" / "python.exe",
        Path("venv") / "Scripts" / "python.exe",
        Path(".venv") / "bin" / "python",
        Path("venv") / "bin" / "python",
    ):
        cand = PROJECT_DIR / rel
        if cand.is_file():
            return cand
    return None


def _detect_entry() -> Path | None:
    for rel in ("src/main.pyw", "src/main.py"):
        cand = PROJECT_DIR / rel
        if cand.is_file():
            return cand
    cfg_path = PROJECT_DIR / "config.json"
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            es = str(cfg.get("entry_script") or "").strip()
            if es and (PROJECT_DIR / es).is_file():
                return PROJECT_DIR / es
        except Exception:
            pass
    for rel in ("main.py", "app.py", "run.pyw"):
        cand = PROJECT_DIR / rel
        if cand.is_file():
            return cand
    return None


def main() -> None:
    if PROJECT_DIR.is_dir():
        os.chdir(str(PROJECT_DIR))

    venv_py = _find_venv_pythonw()
    in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
    if venv_py is not None and not in_venv and Path(sys.executable).resolve() != venv_py.resolve():
        subprocess.Popen([str(venv_py), str(Path(__file__).resolve()), *sys.argv[1:]], cwd=str(PROJECT_DIR))
        return

    entry = _detect_entry()
    if entry is None:
        return
    if entry.name == "main.py" and entry.parent.name == "src" and (SRC_DIR / "__init__.py").is_file():
        runpy.run_module("src.main", run_name="__main__", alter_sys=True)
    else:
        runpy.run_path(str(entry), run_name="__main__")


if __name__ == "__main__":
    main()
