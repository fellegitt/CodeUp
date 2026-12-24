from __future__ import annotations
#FP: [V3|util:C] | Čistá normalizácia relatívnych ciest a ochrana proti path traversal bez I/O.

import posixpath


def normalize_slashes(path: str) -> str:
    """Nahradí spätné lomky doprednými a oreže okrajové medzery."""
    return path.strip().replace("\\", "/")


def _has_drive_or_unc_prefix(normalized: str) -> bool:
    if normalized.startswith("/"):
        return True
    if len(normalized) >= 2 and normalized[1] == ":" and normalized[0].isalpha():
        return True
    return False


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


def join_relative_paths(*parts: str) -> str:
    """Spojí a zvaliduje časti relatívnej cesty."""
    if not parts:
        raise ValueError("Aspoň jedna časť cesty je povinná.")
    validated = [validate_relative_path(part) for part in parts]
    return validate_relative_path("/".join(validated))
