from __future__ import annotations
#FP: [V3|test:C] | Deterministické unit testy pre GlobalConfigRepository a null-inherit overrides.

from pathlib import Path

from src.domain.constants import DEFAULT_GLOBAL_BLACKLIST, DEFAULT_PASTE_DELAY_MS
from src.domain.models_project import (
    AppearanceConfig,
    GlobalConfig,
    InstructionSection,
    ProjectOverrides,
    ProjectProfile,
    UiPreferences,
    format_enabled_sections,
    resolve_effective_blacklist,
    resolve_effective_limits,
)
from src.repositories.config_repo import ConfigRepository, StoredProjectConfig
from src.repositories.global_config_repo import (
    GlobalConfigRepository,
    UNIVERSAL_RULES_SECTION_ID,
    default_global_config,
)


def test_global_config_defaults_and_roundtrip(tmp_path: Path) -> None:
    repo = GlobalConfigRepository(config_path=tmp_path / "global_config.json")
    loaded = repo.load().unwrap()
    assert loaded.global_sections[0].id == UNIVERSAL_RULES_SECTION_ID
    assert loaded.global_sections[0].locked_priority is True
    assert loaded.global_sections[0].priority == 1
    for pattern in (".git/", ".venv/", ".dart_tool/", "*.g.dart", "*.freezed.dart"):
        assert pattern in loaded.blacklist_patterns
    assert loaded.blacklist_patterns == DEFAULT_GLOBAL_BLACKLIST
    assert loaded.paste_delay_ms == DEFAULT_PASTE_DELAY_MS

    custom = GlobalConfig(
        global_manifest="Keep UX ultra simple.",
        global_sections=(
            InstructionSection(id="extra", title="Extra", priority=5, enabled=True, content="Be explicit."),
        ),
        show_tooltips=False,
        paste_delay_ms=2500,
        appearance=AppearanceConfig(
            accent_color="#5AA438",
            surface_tint="neutral",
            ui_font_size=14,
            editor_font_family="Consolas",
            editor_font_size=12,
            border_radius=6,
            density="comfortable",
            title_bar_tint=True,
        ),
        ui_prefs=UiPreferences(
            prompt_target="ai_studio",
            copy_as_text=True,
            right_sidebar_expanded=True,
            active_nav_index=1,
        ),
    )
    assert repo.save(custom).is_ok
    reloaded = repo.load().unwrap()
    assert reloaded.global_manifest == "Keep UX ultra simple."
    assert reloaded.show_tooltips is False
    assert reloaded.paste_delay_ms == 2500
    assert reloaded.appearance == custom.appearance
    assert reloaded.ui_prefs == custom.ui_prefs
    assert reloaded.global_sections[0].id == UNIVERSAL_RULES_SECTION_ID
    assert reloaded.global_sections[1].id == "extra"


def test_null_inherit_overrides_and_project_roundtrip(tmp_path: Path) -> None:
    global_cfg = default_global_config()
    inherit = ProjectOverrides()
    assert resolve_effective_limits(global_cfg, inherit) == global_cfg.limits
    assert resolve_effective_blacklist(global_cfg, inherit) == global_cfg.blacklist_patterns

    override = ProjectOverrides(max_tokens_per_file=12345, max_files=None, blacklist_patterns=("custom/",))
    eff_limits = resolve_effective_limits(global_cfg, override)
    assert eff_limits.max_tokens_per_file == 12345
    assert eff_limits.max_files == global_cfg.limits.max_files
    assert resolve_effective_blacklist(global_cfg, override) == ("custom/",)

    cfg_repo = ConfigRepository(project_root=tmp_path)
    profile = ProjectProfile(
        name="Demo",
        root_path=str(tmp_path),
        project_manifest="Project manifest EN.",
        project_sections=(
            InstructionSection(id="p1", title="P1", priority=2, enabled=True, content="Rule A."),
            InstructionSection(id="p2", title="P2", priority=3, enabled=False, content="Rule B."),
        ),
        overrides=override,
    )
    assert cfg_repo.save_config(StoredProjectConfig(profile=profile)).is_ok
    reloaded = cfg_repo.load_profile().unwrap()
    assert reloaded.project_manifest == "Project manifest EN."
    assert reloaded.overrides == override
    formatted = format_enabled_sections(reloaded.project_sections)
    assert len(formatted) == 1
    assert "Rule A." in formatted[0]
