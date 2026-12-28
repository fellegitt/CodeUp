from __future__ import annotations
#FP: [V3|repo:C] | Perzistencia a typová validácia konfigurácie projektu (.codeup/project.json).

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from src.domain.constants import (
    COMMAND_TIMEOUT_SEC,
    DEFAULT_AI_STUDIO_URL,
    DEFAULT_GEMINI_URL,
    DEFAULT_PYTHON_VERSION,
    MAX_FILES,
    MAX_TOKENS_PER_FILE,
    PROJECT_PROFILE_PATH,
    RULES_PATH,
    SCHEMA_VERSION,
)
from src.domain.enums import PlatformType
from src.domain.models_project import (
    BlacklistConfig,
    CommandConfig,
    ContextLimits,
    InstructionSection,
    ProjectOverrides,
    ProjectProfile,
)
from src.domain.result import Result
from src.repositories.fs_atomic import atomic_write_json, read_json_object


@dataclass(frozen=True, slots=True)
class StoredProjectConfig:
    """Konfigurácia projektu uložená v .codeup/project.json vrátane tooltipov a URL odkazov."""

    profile: ProjectProfile
    show_tooltips: bool = True
    gemini_url: str = DEFAULT_GEMINI_URL
    ai_studio_url: str = DEFAULT_AI_STUDIO_URL


def _require_str(data: dict[str, Any], key: str, default: str | None = None) -> str:
    if key not in data and default is not None:
        return default
    value = data.get(key)
    if not isinstance(value, str):
        raise ValueError(f"Pole '{key}' musí byť reťazec.")
    return value


def _require_int(data: dict[str, Any], key: str, default: int) -> int:
    value = data.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Pole '{key}' musí byť celé číslo.")
    return value


def _require_bool(data: dict[str, Any], key: str, default: bool) -> bool:
    value = data.get(key, default)
    if not isinstance(value, bool):
        raise ValueError(f"Pole '{key}' musí byť bool.")
    return value


def _require_str_tuple(data: dict[str, Any], key: str) -> tuple[str, ...]:
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"Pole '{key}' musí byť zoznam reťazcov.")
    return tuple(value)


def _deserialize_limits(raw: Any) -> ContextLimits:
    if raw is None:
        return ContextLimits()
    if not isinstance(raw, dict):
        raise ValueError("Sekcia 'limits' musí byť objekt.")
    return ContextLimits(
        max_tokens_per_file=_require_int(raw, "max_tokens_per_file", MAX_TOKENS_PER_FILE),
        max_files=_require_int(raw, "max_files", MAX_FILES),
        command_timeout_sec=_require_int(raw, "command_timeout_sec", COMMAND_TIMEOUT_SEC),
    )


def _deserialize_commands(raw: Any) -> CommandConfig:
    if raw is None:
        return CommandConfig()
    if not isinstance(raw, dict):
        raise ValueError("Sekcia 'commands' musí byť objekt.")
    return CommandConfig(
        test_command=_require_str_tuple(raw, "test_command"),
        lint_command=_require_str_tuple(raw, "lint_command"),
        build_command=_require_str_tuple(raw, "build_command"),
        timeout_sec=_require_int(raw, "timeout_sec", COMMAND_TIMEOUT_SEC),
    )


def _deserialize_blacklist(raw: Any) -> BlacklistConfig:
    if raw is None:
        return BlacklistConfig()
    if not isinstance(raw, dict):
        raise ValueError("Sekcia 'blacklist' musí byť objekt.")
    return BlacklistConfig(
        files=_require_str_tuple(raw, "files"),
        dirs=_require_str_tuple(raw, "dirs"),
        extensions=_require_str_tuple(raw, "extensions"),
    )


def _optional_int(data: dict[str, Any], key: str) -> int | None:
    value = data.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Pole '{key}' musí byť celé číslo alebo null.")
    return value


def _deserialize_overrides(raw: Any) -> ProjectOverrides:
    if raw is None:
        return ProjectOverrides()
    if not isinstance(raw, dict):
        raise ValueError("Sekcia 'overrides' musí byť objekt.")
    raw_bl = raw.get("blacklist_patterns")
    if raw_bl is not None and (not isinstance(raw_bl, list) or not all(isinstance(x, str) for x in raw_bl)):
        raise ValueError("Pole 'blacklist_patterns' musí byť zoznam reťazcov alebo null.")
    return ProjectOverrides(
        max_tokens_per_file=_optional_int(raw, "max_tokens_per_file"),
        max_files=_optional_int(raw, "max_files"),
        command_timeout_sec=_optional_int(raw, "command_timeout_sec"),
        blacklist_patterns=tuple(raw_bl) if raw_bl is not None else None,
    )


def _deserialize_sections(raw: Any) -> tuple[InstructionSection, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ValueError("Pole 'project_sections' musí byť zoznam.")
    items: list[InstructionSection] = []
    for entry in raw:
        if not isinstance(entry, dict):
            raise ValueError("Položka project_sections musí byť objekt.")
        items.append(
            InstructionSection(
                id=_require_str(entry, "id"),
                title=_require_str(entry, "title"),
                priority=_require_int(entry, "priority", 10),
                enabled=_require_bool(entry, "enabled", True),
                locked_priority=_require_bool(entry, "locked_priority", False),
                content=_require_str(entry, "content", ""),
            )
        )
    return tuple(items)


def serialize_project_config(config: StoredProjectConfig) -> dict[str, Any]:
    """Serializuje StoredProjectConfig a ProjectProfile do JSON slovníka."""
    # FUNCTION-EXCEPTION: explicit_json_schema
    profile = config.profile
    return {
        "schema_version": profile.schema_version,
        "name": profile.name,
        "root_path": profile.root_path,
        "platform": profile.platform.value,
        "python_version": profile.python_version,
        "rules_path": profile.rules_path,
        "overview_path": profile.overview_path,
        "accent_color": profile.accent_color,
        "ignore_patterns": list(profile.ignore_patterns),
        "blacklist": {
            "files": list(profile.blacklist.files),
            "dirs": list(profile.blacklist.dirs),
            "extensions": list(profile.blacklist.extensions),
        },
        "show_tooltips": config.show_tooltips and profile.show_tooltips,
        "gemini_url": config.gemini_url,
        "ai_studio_url": config.ai_studio_url,
        "limits": {
            "max_tokens_per_file": profile.limits.max_tokens_per_file,
            "max_files": profile.limits.max_files,
            "command_timeout_sec": profile.limits.command_timeout_sec,
        },
        "commands": {
            "test_command": list(profile.commands.test_command),
            "lint_command": list(profile.commands.lint_command),
            "build_command": list(profile.commands.build_command),
            "timeout_sec": profile.commands.timeout_sec,
        },
        "project_manifest": profile.project_manifest,
        "project_sections": [
            {
                "id": sec.id,
                "title": sec.title,
                "priority": sec.priority,
                "enabled": sec.enabled,
                "locked_priority": sec.locked_priority,
                "content": sec.content,
            }
            for sec in profile.project_sections
        ],
        "overrides": {
            "max_tokens_per_file": profile.overrides.max_tokens_per_file,
            "max_files": profile.overrides.max_files,
            "command_timeout_sec": profile.overrides.command_timeout_sec,
            "blacklist_patterns": (
                list(profile.overrides.blacklist_patterns)
                if profile.overrides.blacklist_patterns is not None
                else None
            ),
        },
    }


def deserialize_project_config(raw: dict[str, Any]) -> StoredProjectConfig:
    """Deserializuje a validuje JSON slovník na StoredProjectConfig."""
    platform = PlatformType(_require_str(raw, "platform", PlatformType.PYTHON.value))
    show_tooltips = _require_bool(raw, "show_tooltips", True)
    raw_accent = raw.get("accent_color")
    if raw_accent is not None and not isinstance(raw_accent, str):
        raise ValueError("Pole 'accent_color' musí byť reťazec.")
    accent_color = raw_accent.strip() if isinstance(raw_accent, str) else ""
    profile = ProjectProfile(
        name=_require_str(raw, "name"),
        root_path=_require_str(raw, "root_path"),
        platform=platform,
        python_version=_require_str(raw, "python_version", DEFAULT_PYTHON_VERSION),
        rules_path=_require_str(raw, "rules_path", RULES_PATH),
        overview_path=_require_str(raw, "overview_path", ""),
        accent_color=accent_color,
        ignore_patterns=_require_str_tuple(raw, "ignore_patterns"),
        blacklist=_deserialize_blacklist(raw.get("blacklist")),
        limits=_deserialize_limits(raw.get("limits")),
        commands=_deserialize_commands(raw.get("commands")),
        schema_version=_require_int(raw, "schema_version", SCHEMA_VERSION),
        show_tooltips=show_tooltips,
        project_manifest=_require_str(raw, "project_manifest", ""),
        project_sections=_deserialize_sections(raw.get("project_sections")),
        overrides=_deserialize_overrides(raw.get("overrides")),
    )
    gemini_url = _require_str(raw, "gemini_url", DEFAULT_GEMINI_URL)
    ai_studio_url = _require_str(raw, "ai_studio_url", DEFAULT_AI_STUDIO_URL)
    return StoredProjectConfig(
        profile=profile,
        show_tooltips=show_tooltips,
        gemini_url=gemini_url,
        ai_studio_url=ai_studio_url,
    )


@dataclass(frozen=True, slots=True)
class ConfigRepository:
    """Repozitár pre načítanie a ukladanie .codeup/project.json."""

    project_root: Path
    config_rel_path: str = field(default=PROJECT_PROFILE_PATH)

    @property
    def config_path(self) -> Path:
        """Úplná cesta ku konfiguračnému súboru projektu."""
        return self.project_root / self.config_rel_path

    def load_config(self) -> Result[StoredProjectConfig]:
        """Načíta a validuje konfiguráciu projektu vrátane tooltip nastavenia."""
        raw_res = read_json_object(self.config_path)
        if raw_res.is_fail:
            return Result.fail(
                raw_res.error or "Chyba čítania konfigurácie",
                error_code=raw_res.error_code or "IO_ERROR",
            )
        try:
            return Result.ok(deserialize_project_config(raw_res.unwrap()))
        except ValueError as exc:
            return Result.fail(f"Neplatná konfigurácia projektu: {exc}", error_code="CONFIG_ERROR")

    def save_config(self, config: StoredProjectConfig) -> Result[Path]:
        """Atomicky uloží konfiguráciu projektu vrátane tooltip nastavenia."""
        return atomic_write_json(self.config_path, serialize_project_config(config))

    def load_profile(self) -> Result[ProjectProfile]:
        """Načíta iba profil projektu ProjectProfile."""
        return self.load_config().map(lambda cfg: cfg.profile)

    def save_profile(
        self,
        profile: ProjectProfile,
        show_tooltips: bool | None = None,
    ) -> Result[Path]:
        """Uloží profil projektu s voliteľným globálnym nastavením tooltipov."""
        effective = profile.show_tooltips if show_tooltips is None else show_tooltips
        synced = profile if profile.show_tooltips == effective else replace(profile, show_tooltips=effective)
        return self.save_config(StoredProjectConfig(profile=synced, show_tooltips=effective))
