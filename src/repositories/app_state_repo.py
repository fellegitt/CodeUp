from __future__ import annotations
#FP: [V3|repo:C] | Perzistencia používateľského stavu aplikácie (posledný a nedávne projekty) v AppData/Local.

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from src.domain.result import Result
from src.repositories.fs_atomic import atomic_write_json, read_json_object

MAX_RECENT_PROJECTS: Final[int] = 8
APP_STATE_DIR_NAME: Final[str] = "CodeUp"
APP_STATE_FILENAME: Final[str] = "app_state.json"


def _is_temp_test_project(path_str: str) -> bool:
    """Rozpozná dočasné pytest priečinky, ktoré nepatria do používateľského zoznamu projektov."""
    norm = path_str.replace("\\", "/").lower()
    return "/pytest-of-" in norm or "/pytest-" in norm


def default_app_state_path() -> Path:
    """Vráti kanonickú cestu k app_state.json v %LOCALAPPDATA%/CodeUp alebo ~/.codeup."""
    if os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
        base = Path(local_app_data) if local_app_data else (Path.home() / "AppData" / "Local")
        return base / APP_STATE_DIR_NAME / APP_STATE_FILENAME
    return Path.home() / ".codeup_app" / APP_STATE_FILENAME


_PRODUCTION_APP_STATE_PATH: Final[Path] = default_app_state_path()


@dataclass(frozen=True, slots=True)
class AppState:
    """Nemenný stav posledného otvoreného a nedávnych projektov."""

    last_project_path: str = ""
    recent_projects: tuple[str, ...] = ()


def deserialize_app_state(raw: dict[str, Any]) -> AppState:
    """Deserializuje a zvaliduje AppState z JSON slovníka."""
    last_path = raw.get("last_project_path", "")
    if not isinstance(last_path, str):
        raise ValueError("Pole 'last_project_path' musí byť reťazec.")
    raw_recent = raw.get("recent_projects", [])
    if not isinstance(raw_recent, list) or not all(isinstance(item, str) for item in raw_recent):
        raise ValueError("Pole 'recent_projects' musí byť zoznam reťazcov.")
    cleaned = tuple(dict.fromkeys(item.strip() for item in raw_recent if item.strip()))[:MAX_RECENT_PROJECTS]
    return AppState(last_project_path=last_path.strip(), recent_projects=cleaned)


def serialize_app_state(state: AppState) -> dict[str, Any]:
    """Serializuje AppState do JSON-kompatibilného slovníka."""
    return {
        "last_project_path": state.last_project_path,
        "recent_projects": list(state.recent_projects[:MAX_RECENT_PROJECTS]),
    }


@dataclass(frozen=True, slots=True)
class AppStateRepository:
    """Repozitár pre atomické ukladanie a čítanie app_state.json."""

    state_path: Path = field(default_factory=default_app_state_path)

    def load(self) -> Result[AppState]:
        """Načíta uložený stav aplikácie alebo prázdny stav, ak súbor ešte neexistuje."""
        if not self.state_path.exists():
            return Result.ok(AppState())
        raw_res = read_json_object(self.state_path)
        if raw_res.is_fail:
            return Result.fail(raw_res.error or "Chyba čítania app_state.json", raw_res.error_code or "IO_ERROR")
        try:
            return Result.ok(deserialize_app_state(raw_res.unwrap()))
        except ValueError as exc:
            return Result.fail(f"Neplatný app_state.json: {exc}", error_code="STATE_ERROR")

    def save(self, state: AppState) -> Result[Path]:
        """Atomicky uloží stav aplikácie do app_state.json."""
        return atomic_write_json(self.state_path, serialize_app_state(state))

    def record_project(self, project_root: Path) -> Result[AppState]:
        """Zaznamená otvorený projekt ako posledný a zaradí ho na začiatok histórie."""
        resolved = str(project_root.resolve())
        if self.state_path == _PRODUCTION_APP_STATE_PATH and _is_temp_test_project(resolved):
            return self.load()
        current = self.load().unwrap_or(AppState())
        recent = tuple(dict.fromkeys((resolved, *current.recent_projects)))[:MAX_RECENT_PROJECTS]
        updated = AppState(last_project_path=resolved, recent_projects=recent)
        save_res = self.save(updated)
        if save_res.is_fail:
            return Result.fail(save_res.error or "Chyba uloženia stavu aplikácie", save_res.error_code or "IO_ERROR")
        return Result.ok(updated)

    def list_recent_projects(self) -> Result[tuple[str, ...]]:
        """Vráti zoznam naposledy otvorených projektov."""
        return self.load().map(lambda state: state.recent_projects)

    def remove_recent_project(self, project_root: Path) -> Result[AppState]:
        """Odstráni projekt zo zoznamu nedávno otvorených projektov."""
        resolved = str(project_root.resolve())
        current = self.load().unwrap_or(AppState())
        filtered = tuple(item for item in current.recent_projects if item != resolved)
        last = "" if current.last_project_path == resolved else current.last_project_path
        if not last and filtered:
            last = filtered[0]
        updated = AppState(last_project_path=last, recent_projects=filtered)
        save_res = self.save(updated)
        if save_res.is_fail:
            return Result.fail(save_res.error or "Chyba uloženia stavu aplikácie", save_res.error_code or "IO_ERROR")
        return Result.ok(updated)

    def prune_missing_projects(self) -> Result[AppState]:
        """Odstráni zo zoznamu nedávnych projektov všetky neexistujúce a testovacie pytest priečinky."""
        current = self.load().unwrap_or(AppState())
        block_temp = self.state_path == _PRODUCTION_APP_STATE_PATH
        def _keep(item: str) -> bool:
            return bool(item) and Path(item).is_dir() and not (block_temp and _is_temp_test_project(item))
        existing = tuple(item for item in current.recent_projects if _keep(item))
        last = current.last_project_path if _keep(current.last_project_path) else ""
        if not last and existing:
            last = existing[0]
        updated = AppState(last_project_path=last, recent_projects=existing)
        if updated != current:
            save_res = self.save(updated)
            if save_res.is_fail:
                return Result.fail(save_res.error or "Chyba uloženia stavu aplikácie", save_res.error_code or "IO_ERROR")
        return Result.ok(updated)
