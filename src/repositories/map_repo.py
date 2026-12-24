from __future__ import annotations
#FP: [V3|repo:C] | Perzistencia mapy projektu (.codeup/map.txt), mtime cache a docs/OVERVIEW.md.

from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from src.domain.constants import OVERVIEW_DOC_PATH
from src.domain.result import Result
from src.repositories.fs_atomic import atomic_write_json, atomic_write_text, read_json_object, read_text_safe

MAP_TXT_PATH: Final[str] = ".codeup/map.txt"
MAP_CACHE_PATH: Final[str] = ".codeup/map_cache.json"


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

    def load_cache(self) -> Result[dict[str, float]]:
        """Načíta mtime cache súborov z .codeup/map_cache.json."""
        raw_res = read_json_object(self.project_root / self.cache_rel_path)
        if raw_res.is_fail:
            return Result.fail(raw_res.error or "Chyba čítania cache", error_code=raw_res.error_code or "IO_ERROR")
        cache: dict[str, float] = {}
        for key, value in raw_res.unwrap().items():
            if not isinstance(key, str) or isinstance(value, bool) or not isinstance(value, (int, float)):
                return Result.fail("Neplatný záznam v map_cache.json.", error_code="CACHE_ERROR")
            cache[key] = float(value)
        return Result.ok(cache)

    def save_cache(self, cache: dict[str, float]) -> Result[Path]:
        """Atomicky uloží mtime cache súborov do .codeup/map_cache.json."""
        for key, value in cache.items():
            if not isinstance(key, str) or isinstance(value, bool) or not isinstance(value, (int, float)):
                return Result.fail("Cache musí mapovať reťazce na čísla.", error_code="VALIDATION_ERROR")
        return atomic_write_json(self.project_root / self.cache_rel_path, cache)

    def load_overview(self) -> Result[str]:
        """Načíta súbor docs/OVERVIEW.md."""
        return read_text_safe(self.project_root / self.overview_rel_path)

    def save_overview(self, content: str) -> Result[Path]:
        """Atomicky uloží súbor docs/OVERVIEW.md."""
        return atomic_write_text(self.project_root / self.overview_rel_path, content)
