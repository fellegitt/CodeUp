from __future__ import annotations
#FP: [V3|util:C] | Čistá normalizácia relatívnych ciest a ochrana proti path traversal bez I/O.

import os
import posixpath
import re
from pathlib import Path
from typing import Final

PROTECTED_PATH_SEGMENTS: Final[frozenset[str]] = frozenset({".git", ".codeup", ".venv", "venv"})
_ALLOWED_TEST_ROOTS: Final[frozenset[str]] = frozenset({"tests", "test"})
_FORBIDDEN_TEST_CHARS_RE: Final[re.Pattern[str]] = re.compile(r"[\s;&|`$><()*?\r\n\x00]")


def normalize_segment_for_security(segment: str) -> str:
    """Normalizuje segment cesty pre case-insensitive kontrolu vrátane Windows bodiek a medzier."""
    return segment.rstrip(" .").lower()


def is_protected_relative_path(rel_path: str) -> bool:
    """Vráti True, ak ľubovoľný komponent cesty mieri do chráneného priečinka."""
    normalized = normalize_slashes(rel_path)
    return any(
        normalize_segment_for_security(part) in PROTECTED_PATH_SEGMENTS
        for part in normalized.split("/")
        if part
    )


def normalize_slashes(path: str) -> str:
    """Nahradí spätné lomky doprednými a oreže okrajové medzery."""
    return path.strip().replace("\\", "/")


def _has_drive_or_unc_prefix(normalized: str) -> bool:
    if normalized.startswith("/"):
        return True
    return len(normalized) >= 2 and normalized[1] == ":" and normalized[0].isalpha()


def validate_relative_path(raw_path: str) -> str:
    """Zvaliduje a normalizuje bezpečnú relatívnu cestu s doprednými lomkami."""
    if not isinstance(raw_path, str):
        raise ValueError("Cesta musí byť reťazec.")
    if "\x00" in raw_path:
        raise ValueError("Cesta obsahuje zakázaný null znak.")
    normalized = normalize_slashes(raw_path)
    if not normalized:
        raise ValueError("Cesta nesmie byť prázdna.")
    if _has_drive_or_unc_prefix(normalized):
        raise ValueError(f"Absolútna cesta nie je povolená: {raw_path}")
    segments = [part for part in normalized.split("/") if part and part != "."]
    if not segments:
        raise ValueError(f"Cesta neodkazuje na platný relatívny cieľ: {raw_path}")
    if any(part == ".." for part in segments):
        raise ValueError(f"Path traversal ('..') nie je povolený: {raw_path}")
    cleaned = posixpath.normpath("/".join(segments))
    if cleaned in {"", "."} or cleaned.startswith("../") or cleaned == "..":
        raise ValueError(f"Neplatná relatívna cesta: {raw_path}")
    return cleaned


def is_safe_relative_path(raw_path: str) -> bool:
    """Vráti True, ak je cesta bezpečná relatívna cesta."""
    try:
        validate_relative_path(raw_path)
    except ValueError:
        return False
    return True


def validate_patch_relative_path(raw_path: str) -> str:
    """Zvaliduje relatívnu cestu patchu vrátane zákazu chránených priečinkov."""
    cleaned = validate_relative_path(raw_path)
    for part in cleaned.split("/"):
        norm = normalize_segment_for_security(part)
        if not norm or norm == ".." or norm in PROTECTED_PATH_SEGMENTS:
            raise ValueError(f"Chránená alebo nebezpečná cesta nie je povolená: {raw_path}")
    return cleaned


def validate_no_symlinks(project_root: Path, rel_path: str) -> Path:
    """Overí, že koreň projektu, žiadny nadradený komponent ani cieľ nie sú symlink a cieľ neuniká mimo koreňa."""
    abs_root = Path(os.path.abspath(str(project_root)))
    if os.path.islink(abs_root):
        raise ValueError(f"Koreň projektu nesmie byť symlink: {project_root}")
    for parent in abs_root.parents:
        if os.path.islink(parent):
            raise ValueError(f"Nadradená cesta projektu obsahuje symlink: {parent}")
    safe_rel = validate_relative_path(rel_path)
    current = abs_root
    for part in safe_rel.split("/"):
        current = current / part
        if os.path.islink(current):
            raise ValueError(f"Symlink komponent nie je povolený: {rel_path}")
    resolved_root = abs_root.resolve()
    resolved_target = current.resolve()
    if not resolved_target.is_relative_to(resolved_root):
        raise ValueError(f"Cesta uniká mimo koreňa projektu: {rel_path}")
    return resolved_target


def validate_test_target(raw_target: str, platform: str = "python") -> str:
    """Zvaliduje testovací cieľ z AI delty podľa kap. 5.7 (bez medzier, prepínačov, shell znakov a '..')."""
    if not isinstance(raw_target, str):
        raise ValueError("Testovací cieľ musí byť reťazec.")
    target = raw_target.strip()
    if not target:
        raise ValueError("Testovací cieľ nesmie byť prázdny.")
    if target.startswith("-"):
        raise ValueError(f"Prepínače v testovacom cieli nie sú povolené: {raw_target}")
    if _FORBIDDEN_TEST_CHARS_RE.search(target):
        raise ValueError(f"Testovací cieľ obsahuje zakázané znaky: {raw_target}")
    path_part = target
    selector = ""
    if "::" in target:
        if platform.lower() != "python":
            raise ValueError(f"Syntax ::meno_testu je povolená iba pre Python: {raw_target}")
        path_part, selector = target.split("::", 1)
        if not selector or "::" in selector:
            raise ValueError(f"Neplatný Python selektor testu: {raw_target}")
    safe_rel = validate_patch_relative_path(path_part)
    root_seg = normalize_segment_for_security(safe_rel.split("/", 1)[0])
    if root_seg not in _ALLOWED_TEST_ROOTS:
        raise ValueError(f"Testovací cieľ musí byť pod tests/ alebo test/: {raw_target}")
    return f"{safe_rel}::{selector}" if selector else safe_rel


def join_relative_paths(*parts: str) -> str:
    """Spojí a zvaliduje časti relatívnej cesty."""
    if not parts:
        raise ValueError("Aspoň jedna časť cesty je povinná.")
    validated = [validate_relative_path(part) for part in parts]
    return validate_relative_path("/".join(validated))
