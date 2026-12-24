from __future__ import annotations
#FP: [V3|wf:C] | Hraničné Protocol rozhrania pre repozitáre, spúšťač príkazov a úlohy na pozadí.

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from src.domain.models_patch import TestResult
from src.domain.models_project import ProjectProfile
from src.domain.result import Result

if TYPE_CHECKING:
    from src.background.task_runner import CancelToken, TaskHandle
    from src.repositories.app_state_repo import AppState
    from src.repositories.config_repo import StoredProjectConfig
    from src.repositories.project_fs_repo import UndoSnapshot
    from src.repositories.wip_repo import WipState


class AppStateRepoProtocol(Protocol):
    """Kontrakt repozitára globálneho stavu aplikácie (nedávne projekty)."""

    @property
    def state_path(self) -> Path: ...
    def load(self) -> Result[AppState]: ...
    def record_project(self, project_root: Path | str) -> Result[AppState]: ...


class ConfigRepoProtocol(Protocol):
    """Kontrakt repozitára konfigurácie projektu."""

    def load_config(self) -> Result[StoredProjectConfig]: ...
    def save_config(self, config: StoredProjectConfig) -> Result[Path]: ...
    def load_profile(self) -> Result[ProjectProfile]: ...
    def save_profile(self, profile: ProjectProfile, show_tooltips: bool = True) -> Result[Path]: ...


class MapRepoProtocol(Protocol):
    """Kontrakt repozitára mapy kódu a prehľadu projektu."""

    def load_map(self) -> Result[str]: ...
    def save_map(self, content: str) -> Result[Path]: ...
    def load_cache(self) -> Result[dict[str, Any]]: ...
    def save_cache(self, cache: Mapping[str, Any]) -> Result[Path]: ...
    def load_overview(self) -> Result[str]: ...
    def save_overview(self, content: str) -> Result[Path]: ...


class RulesRepoProtocol(Protocol):
    """Kontrakt repozitára Coding Rules."""

    def load_rules(self) -> Result[str]: ...
    def save_rules(self, content: str) -> Result[Path]: ...
    def reset_to_default(self) -> Result[str]: ...


class WipRepoProtocol(Protocol):
    """Kontrakt repozitára WIP stavu."""

    def load(self) -> Result[WipState]: ...
    def save(self, state: WipState) -> Result[Path]: ...


class ProjectFsRepoProtocol(Protocol):
    """Kontrakt repozitára zdrojových súborov, undo snapshotov a promptov."""

    def read_file(self, rel_path: str) -> Result[str]: ...
    def write_file(self, rel_path: str, content: str) -> Result[Path]: ...
    def delete_file(self, rel_path: str) -> Result[bool]: ...
    def create_undo_snapshot(self, rel_paths: Sequence[str]) -> Result[UndoSnapshot]: ...
    def count_undo_snapshots(self) -> int: ...
    def load_undo_snapshot(self) -> Result[UndoSnapshot]: ...
    def restore_undo_snapshot(self, snapshot: UndoSnapshot | None = None) -> Result[tuple[str, ...]]: ...
    def write_prompt_pack(self, parts: Sequence[str]) -> Result[tuple[Path, ...]]: ...


class CommandRunnerProtocol(Protocol):
    """Kontrakt spúšťača lokálnych testovacích a lint príkazov."""

    def __call__(
        self,
        commands: Sequence[str],
        cwd: Path | str | None = None,
        timeout_sec: int | float = 120,
        env: Mapping[str, str] | None = None,
    ) -> Result[tuple[TestResult, ...]]: ...


class TaskRunnerProtocol(Protocol):
    """Kontrakt spúšťača úloh na pozadí."""

    def submit[T](
        self,
        fn: Callable[[CancelToken], Result[T]],
        on_done: Callable[[Result[T]], None] | None = None,
        task_id: str | None = None,
    ) -> TaskHandle[T]: ...
    def cancel_all(self) -> None: ...
