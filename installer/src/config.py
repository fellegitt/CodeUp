# Centralizované načítanie a zápis konfigurácie z koreňového config.json.
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

DEFAULT_CONFIG: dict[str, Any] = {
    "app_name": "CodeUp",
    "app_title": "CodeUp",
    "app_description": "Lokálna aplikácia CodeUp",
    "app_version": "0.1.0",
    "app_author": "",
    "entry_script": "src/main.py",
    "executable_name": "CodeUp.exe",
    "icon_path": "assets/icon.ico",
    "install_subdir": "CodeUp",
    "shortcut_name": "CodeUp.lnk",
    "uninstall_reg_key": (
        "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\CodeUp"
    ),
}


def get_project_root() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        meipass = Path(getattr(sys, "_MEIPASS"))
        if (meipass / "config.json").is_file():
            return meipass
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent.parent


def get_config_path() -> Path:
    root = get_project_root()
    cand = root / "config.json"
    if cand.is_file():
        return cand
    fallback = root / "installer" / "config.json"
    if fallback.is_file():
        return fallback
    return cand


def load_config() -> dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    cfg_path = get_config_path()
    if cfg_path.is_file():
        try:
            loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception:
            pass
    return cfg


def save_config(updates: dict[str, Any]) -> dict[str, Any]:
    cfg = load_config()
    cfg.update(updates)
    cfg_path = get_project_root() / "config.json"
    cfg_path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return cfg
