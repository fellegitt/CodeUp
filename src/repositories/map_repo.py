from __future__ import annotations
#FP: [V3|repo:C] | Perzistencia mapy projektu (.codeup/map.txt), mtime cache a docs/OVERVIEW.md.

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from src.domain.constants import OVERVIEW_DOC_PATH
from src.domain.result import Result
from src.repositories.fs_atomic import atomic_write_json, atomic_write_text, read_json_object, read_text_safe

MAP_TXT_PATH: Final[str] = ".codeup/map.txt"
MAP_CACHE_PATH: Final[str] = ".codeup/map_cache.json"


def _is_valid_cache_entry(value: object) -> bool:
    if not isinstance(value, Mapping):
        return False
    mtime = value.get("mtime_ns")
    size = value.get("size_bytes")
    if isinstance(mtime, bool) or not isinstance(mtime, int):
        return False
    if isinstance(size, bool) or not isinstance(size, int):
        return False
    symbols = value.get("symbols", ())
    return isinstance(symbols, (list, tuple)) and all(isinstance(s, str) for s in symbols)


def deserialize_map_cache(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Deserializuje a zvaliduje cache mapy súborov z JSON slovníka."""
    cache: dict[str, Any] = {}
    for key, value in raw.items():
        if not isinstance(key, str):
            raise ValueError("Neplatný kľúč v map_cache.json.")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            cache[key] = float(value)
        elif _is_valid_cache_entry(value):
            cache[key] = dict(value)
        else:
            raise ValueError("Neplatný záznam v map_cache.json.")
    return cache


def serialize_map_cache(cache: Mapping[str, Any]) -> dict[str, Any]:
    """Zvaliduje a serializuje cache mapy súborov do JSON slovníka."""
    out: dict[str, Any] = {}
    for key, value in cache.items():
        if not isinstance(key, str):
            raise ValueError("Cache musí mať reťazcové kľúče.")
        is_num = isinstance(value, (int, float)) and not isinstance(value, bool)
        if not is_num and not _is_valid_cache_entry(value):
            raise ValueError("Cache musí mapovať cesty na čísla alebo FileMapEntry.")
        out[key] = float(value) if is_num else dict(value)
    return out


@dataclass(frozen=True, slots=True)
class MapRepository:
    """Repozitár pre mapu projektu, mtime cache a dokument docs/OVERVIEW.md."""

    project_root: Path
    map_rel_path: str = field(default=MAP_TXT_PATH)
    cache_rel_path: str = field(default=MAP_CACHE_PATH)
    overview_rel_path: str = field(default=OVERVIEW_DOC_PATH)

    def load_map(self) -> Result[str]:
        """Načíta textovú mapu projektu."""
        return read_text_safe(self.project_root / self.map_rel_path)

    def save_map(self, content: str) -> Result[Path]:
        """Atomicky uloží textovú mapu projektu."""
        return atomic_write_text(self.project_root / self.map_rel_path, content)

    def load_cache(self) -> Result[dict[str, Any]]:
        """Načíta mtime/FileMapEntry cache súborov s podporou starého float formátu."""
        raw_res = read_json_object(self.project_root / self.cache_rel_path)
        if raw_res.is_fail:
            return Result.fail(raw_res.error or "Chyba čítania cache", error_code=raw_res.error_code or "IO_ERROR")
        try:
            return Result.ok(deserialize_map_cache(raw_res.unwrap()))
        except ValueError as exc:
            return Result.fail(str(exc), error_code="CACHE_ERROR")

    def save_cache(self, cache: Mapping[str, Any]) -> Result[Path]:
        """Atomicky uloží mtime alebo plnú FileMapEntry cache do .codeup/map_cache.json."""
        try:
            payload = serialize_map_cache(cache)
        except ValueError as exc:
            return Result.fail(str(exc), error_code="VALIDATION_ERROR")
        return atomic_write_json(self.project_root / self.cache_rel_path, payload)

    def load_overview(self) -> Result[str]:
        """Načíta súbor docs/OVERVIEW.md."""
        return read_text_safe(self.project_root / self.overview_rel_path)

    def save_overview(self, content: str) -> Result[Path]:
        """Atomicky uloží súbor docs/OVERVIEW.md."""
        return atomic_write_text(self.project_root / self.overview_rel_path, content)
