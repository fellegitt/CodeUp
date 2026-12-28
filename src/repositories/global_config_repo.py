from __future__ import annotations
#FP: [V3|repo:C] | Repozitár globálnej konfigurácie (%LOCALAPPDATA%\CodeUp\global_config.json alebo ~/.codeup_app/global_config.json).

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.domain.constants import (
    APP_CONFIG_DIR_NAME,
    APP_CONFIG_FALLBACK_DIR_NAME,
    COMMAND_TIMEOUT_SEC,
    DEFAULT_GLOBAL_BLACKLIST,
    DEFAULT_GLOBAL_MANIFEST_EN,
    DEFAULT_MAX_ATTACHMENTS,
    DEFAULT_PASTE_DELAY_MS,
    DEFAULT_PASTE_TIMEOUT_SEC,
    DEFAULT_UNIVERSAL_RULES_EN,
    GLOBAL_CONFIG_FILENAME,
    MAX_FILES,
    MAX_TOKENS_PER_FILE,
    SCHEMA_VERSION,
)
from src.domain.enums import PromptTarget
from src.domain.models_project import (
    AiTargetProfile,
    AppearanceConfig,
    ContextLimits,
    GlobalConfig,
    InstructionSection,
    UiPreferences,
    build_ai_target_profile,
)
from src.domain.result import Result
from src.repositories.fs_atomic import atomic_write_json, read_json_object

UNIVERSAL_RULES_SECTION_ID = "universal_coding_rules"


def default_global_config_path() -> Path:
    # Vráti %LOCALAPPDATA%\CodeUp\global_config.json alebo fallback ~/.codeup_app/global_config.json.
    local_appdata = os.environ.get("LOCALAPPDATA", "").strip()
    if local_appdata:
        return Path(local_appdata) / APP_CONFIG_DIR_NAME / GLOBAL_CONFIG_FILENAME
    return Path.home() / APP_CONFIG_FALLBACK_DIR_NAME / GLOBAL_CONFIG_FILENAME


def default_global_config() -> GlobalConfig:
    # Vytvorí predvolenú globálnu konfiguráciu s Universal Coding Rules a Python+Flutter blacklistom.
    universal = InstructionSection(
        id=UNIVERSAL_RULES_SECTION_ID,
        title="Universal Coding Rules",
        priority=1,
        enabled=True,
        locked_priority=True,
        content=DEFAULT_UNIVERSAL_RULES_EN,
    )
    return GlobalConfig(
        global_manifest=DEFAULT_GLOBAL_MANIFEST_EN,
        global_sections=(universal,),
        ai_targets=(
            build_ai_target_profile(PromptTarget.GEMINI),
            build_ai_target_profile(PromptTarget.AI_STUDIO),
        ),
        limits=ContextLimits(),
        show_tooltips=True,
        blacklist_patterns=DEFAULT_GLOBAL_BLACKLIST,
        paste_delay_ms=DEFAULT_PASTE_DELAY_MS,
        schema_version=SCHEMA_VERSION,
    )


def _ensure_universal_first(sections: tuple[InstructionSection, ...]) -> tuple[InstructionSection, ...]:
    found = [sec for sec in sections if sec.id == UNIVERSAL_RULES_SECTION_ID]
    others = [sec for sec in sections if sec.id != UNIVERSAL_RULES_SECTION_ID]
    if found:
        first = InstructionSection(
            id=found[0].id,
            title=found[0].title,
            priority=1,
            enabled=found[0].enabled,
            locked_priority=True,
            content=found[0].content,
        )
    else:
        first = default_global_config().global_sections[0]
    ordered = sorted(others, key=lambda item: (item.priority, item.title))
    return (first, *ordered)


def serialize_section(sec: InstructionSection) -> dict[str, Any]:
    # Serializuje InstructionSection do JSON slovníka.
    return {
        "id": sec.id,
        "title": sec.title,
        "priority": sec.priority,
        "enabled": sec.enabled,
        "locked_priority": sec.locked_priority,
        "content": sec.content,
    }


def deserialize_section(raw: Any) -> InstructionSection:
    # Deserializuje jednu sekciu inštrukcií z JSON slovníka.
    if not isinstance(raw, dict):
        raise ValueError("Sekcia inštrukcií musí byť objekt.")
    sec_id = raw.get("id")
    title = raw.get("title")
    content = raw.get("content", "")
    priority = raw.get("priority", 10)
    enabled = raw.get("enabled", True)
    locked = raw.get("locked_priority", False)
    if not isinstance(sec_id, str) or not isinstance(title, str) or not isinstance(content, str):
        raise ValueError("Polia id, title a content sekcie musia byť reťazce.")
    if isinstance(priority, bool) or not isinstance(priority, int):
        raise ValueError("Pole priority sekcie musí byť celé číslo.")
    if not isinstance(enabled, bool) or not isinstance(locked, bool):
        raise ValueError("Polia enabled a locked_priority musia byť bool.")
    return InstructionSection(
        id=sec_id,
        title=title,
        priority=priority,
        enabled=enabled,
        locked_priority=locked,
        content=content,
    )


def _serialize_target(target: AiTargetProfile) -> dict[str, Any]:
    return {
        "name": target.name,
        "url": target.url,
        "window_title_match": target.window_title_match,
        "paste_delay_ms": target.paste_delay_ms,
        "timeout_sec": target.timeout_sec,
        "max_attachments": target.max_attachments,
    }


def _deserialize_target(raw: Any) -> AiTargetProfile:
    if not isinstance(raw, dict):
        raise ValueError("Profil cieľa AI musí byť objekt.")
    return AiTargetProfile(
        name=str(raw.get("name", "")),
        url=str(raw.get("url", "")),
        window_title_match=str(raw.get("window_title_match", "")),
        paste_delay_ms=int(raw.get("paste_delay_ms", DEFAULT_PASTE_DELAY_MS)),
        timeout_sec=int(raw.get("timeout_sec", DEFAULT_PASTE_TIMEOUT_SEC)),
        max_attachments=int(raw.get("max_attachments", DEFAULT_MAX_ATTACHMENTS)),
    )


def _serialize_appearance(app: AppearanceConfig) -> dict[str, Any]:
    return {
        "accent_color": app.accent_color,
        "bg_color": app.bg_color,
        "surface_color": app.surface_color,
        "surface_tint": app.surface_tint,
        "ui_font_size": app.ui_font_size,
        "editor_font_family": app.editor_font_family,
        "editor_font_size": app.editor_font_size,
        "border_radius": app.border_radius,
        "density": app.density,
        "title_bar_tint": app.title_bar_tint,
    }


def _deserialize_appearance(raw: Any) -> AppearanceConfig:
    if not isinstance(raw, dict):
        return AppearanceConfig()
    return AppearanceConfig(
        accent_color=str(raw.get("accent_color", "")),
        bg_color=str(raw.get("bg_color", "#1E1E1E")),
        surface_color=str(raw.get("surface_color", "#252526")),
        surface_tint=str(raw.get("surface_tint", "neutral")),
        ui_font_size=int(raw.get("ui_font_size", 13)),
        editor_font_family=str(raw.get("editor_font_family", "Cascadia Code")),
        editor_font_size=int(raw.get("editor_font_size", 13)),
        border_radius=int(raw.get("border_radius", 4)),
        density=str(raw.get("density", "normal")),
        title_bar_tint=bool(raw.get("title_bar_tint", False)),
    )


def _serialize_ui_prefs(prefs: UiPreferences) -> dict[str, Any]:
    return {
        "prompt_target": prefs.prompt_target,
        "copy_as_text": prefs.copy_as_text,
        "right_sidebar_expanded": prefs.right_sidebar_expanded,
        "active_nav_index": prefs.active_nav_index,
        "main_splitter_sizes": list(prefs.main_splitter_sizes),
        "center_splitter_sizes": list(prefs.center_splitter_sizes),
    }


def _parse_int_tuple(raw: Any) -> tuple[int, ...]:
    if not isinstance(raw, list):
        return ()
    return tuple(int(x) for x in raw if isinstance(x, int) and not isinstance(x, bool) and x >= 0)


def _deserialize_ui_prefs(raw: Any) -> UiPreferences:
    if not isinstance(raw, dict):
        return UiPreferences()
    return UiPreferences(
        prompt_target=str(raw.get("prompt_target", PromptTarget.GEMINI.value)),
        copy_as_text=bool(raw.get("copy_as_text", False)),
        right_sidebar_expanded=bool(raw.get("right_sidebar_expanded", False)),
        active_nav_index=int(raw.get("active_nav_index", 0)),
        main_splitter_sizes=_parse_int_tuple(raw.get("main_splitter_sizes")),
        center_splitter_sizes=_parse_int_tuple(raw.get("center_splitter_sizes")),
    )


def serialize_global_config(config: GlobalConfig) -> dict[str, Any]:
    # Serializuje GlobalConfig do JSON slovníka pre global_config.json.
    sections = _ensure_universal_first(config.global_sections)
    return {
        "schema_version": config.schema_version,
        "global_manifest": config.global_manifest,
        "global_sections": [serialize_section(sec) for sec in sections],
        "ai_targets": [_serialize_target(item) for item in config.ai_targets],
        "limits": {
            "max_tokens_per_file": config.limits.max_tokens_per_file,
            "max_files": config.limits.max_files,
            "command_timeout_sec": config.limits.command_timeout_sec,
        },
        "show_tooltips": config.show_tooltips,
        "blacklist_patterns": list(config.blacklist_patterns),
        "paste_delay_ms": config.paste_delay_ms,
        "appearance": _serialize_appearance(config.appearance),
        "ui_prefs": _serialize_ui_prefs(config.ui_prefs),
        "github_token": config.github_token,
        "github_auto_publish_enabled": config.github_auto_publish_enabled,
        "github_auto_publish_interval_sec": config.github_auto_publish_interval_sec,
    }


def deserialize_global_config(raw: dict[str, Any]) -> GlobalConfig:
    # Deserializuje a validuje JSON slovník na GlobalConfig.
    # FUNCTION-EXCEPTION: explicit_json_schema
    defaults = default_global_config()
    manifest = raw.get("global_manifest", defaults.global_manifest)
    if not isinstance(manifest, str):
        raise ValueError("Pole 'global_manifest' musí byť reťazec.")
    raw_sections = raw.get("global_sections", [])
    if not isinstance(raw_sections, list):
        raise ValueError("Pole 'global_sections' musí byť zoznam.")
    sections = _ensure_universal_first(tuple(deserialize_section(item) for item in raw_sections))
    raw_targets = raw.get("ai_targets")
    targets = (
        tuple(_deserialize_target(item) for item in raw_targets)
        if isinstance(raw_targets, list) and raw_targets
        else defaults.ai_targets
    )
    raw_limits = raw.get("limits")
    limits = (
        ContextLimits(
            max_tokens_per_file=int(raw_limits.get("max_tokens_per_file", MAX_TOKENS_PER_FILE)),
            max_files=int(raw_limits.get("max_files", MAX_FILES)),
            command_timeout_sec=int(raw_limits.get("command_timeout_sec", COMMAND_TIMEOUT_SEC)),
        )
        if isinstance(raw_limits, dict)
        else defaults.limits
    )
    show_tooltips = raw.get("show_tooltips", True)
    if not isinstance(show_tooltips, bool):
        raise ValueError("Pole 'show_tooltips' musí byť bool.")
    raw_bl = raw.get("blacklist_patterns", list(DEFAULT_GLOBAL_BLACKLIST))
    if not isinstance(raw_bl, list) or not all(isinstance(x, str) for x in raw_bl):
        raise ValueError("Pole 'blacklist_patterns' musí byť zoznam reťazcov.")
    raw_delay = raw.get("paste_delay_ms", DEFAULT_PASTE_DELAY_MS)
    if isinstance(raw_delay, bool) or not isinstance(raw_delay, int) or raw_delay < 0:
        raise ValueError("Pole 'paste_delay_ms' musí byť nezáporné celé číslo.")
    raw_gh_token = raw.get("github_token", "")
    gh_token = raw_gh_token if isinstance(raw_gh_token, str) else ""
    gh_auto = bool(raw.get("github_auto_publish_enabled", False))
    raw_gh_interval = raw.get("github_auto_publish_interval_sec", 300)
    gh_interval = int(raw_gh_interval) if isinstance(raw_gh_interval, int) and not isinstance(raw_gh_interval, bool) else 300
    return GlobalConfig(
        global_manifest=manifest,
        global_sections=sections,
        ai_targets=targets,
        limits=limits,
        show_tooltips=show_tooltips,
        blacklist_patterns=tuple(raw_bl),
        paste_delay_ms=raw_delay,
        appearance=_deserialize_appearance(raw.get("appearance")),
        ui_prefs=_deserialize_ui_prefs(raw.get("ui_prefs")),
        github_token=gh_token,
        github_auto_publish_enabled=gh_auto,
        github_auto_publish_interval_sec=gh_interval,
        schema_version=int(raw.get("schema_version", SCHEMA_VERSION)),
    )


@dataclass(frozen=True, slots=True)
class GlobalConfigRepository:
    # Atomická perzistencia globálnej konfigurácie pre všetky projekty.
    config_path: Path = field(default_factory=default_global_config_path)

    def load(self) -> Result[GlobalConfig]:
        # Načíta global_config.json alebo vráti predvolenú konfiguráciu ak ešte neexistuje.
        if not self.config_path.is_file():
            return Result.ok(default_global_config())
        raw_res = read_json_object(self.config_path)
        if raw_res.is_fail:
            return Result.fail(
                raw_res.error or "Chyba čítania globálnej konfigurácie.",
                error_code=raw_res.error_code or "IO_ERROR",
            )
        try:
            return Result.ok(deserialize_global_config(raw_res.unwrap()))
        except (TypeError, ValueError) as exc:
            return Result.fail(f"Neplatná globálna konfigurácia: {exc}", error_code="CONFIG_ERROR")

    def save(self, config: GlobalConfig) -> Result[Path]:
        # Atomicky uloží global_config.json.
        return atomic_write_json(self.config_path, serialize_global_config(config))
