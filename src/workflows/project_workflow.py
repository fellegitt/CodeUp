from __future__ import annotations
#FP: [V3|wf:C] | Orchestrátor otvorenia projektu, auto-detekcie profilu, map.txt, docs/OVERVIEW.md a pravidiel.
#FD: id=wf.project | triggers=open_project,refresh_map_and_overview,update_config,update_rules | inputs=project_root,name,config | outputs=Result[OpenProjectResult]
#FD: id=wf.project.rules | triggers=load_rules,reset_rules | inputs=rules_content | outputs=Result[str],Result[Path]

import logging
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from src.domain.enums import PlatformType
from src.domain.models_project import (
    BlacklistConfig,
    CommandConfig,
    ContextLimits,
    GlobalConfig,
    InstructionSection,
    ProjectOverrides,
    ProjectProfile,
)
from src.domain.result import Result
from src.repositories.config_repo import StoredProjectConfig
from src.repositories.global_config_repo import GlobalConfigRepository, default_global_config
from src.services.overview_generator import generate_overview_markdown
from src.services.project_detector import DetectedProject, build_project_profile, detect_project
from src.services.project_mapper import (
    ProjectMapSnapshot,
    deserialize_cache,
    list_git_modified_files,
    scan_project_map,
    serialize_cache,
)
from src.workflows.protocols import (
    AppStateRepoProtocol,
    ConfigRepoProtocol,
    MapRepoProtocol,
    RulesRepoProtocol,
)

if TYPE_CHECKING:
    from src.repositories.app_state_repo import AppState

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class MapAndOverviewResult:
    """Výsledok regenerácie mapy projektu a prehľadu OVERVIEW.md."""

    map_snapshot: ProjectMapSnapshot
    overview_markdown: str


@dataclass(frozen=True, slots=True)
class OpenProjectResult:
    """Výsledok otvorenia projektu vrátane profilu, detekcie a mapy."""

    config: StoredProjectConfig
    detected: DetectedProject
    map_snapshot: ProjectMapSnapshot
    overview_markdown: str
    created_new: bool


def _resolve_profile_and_detected(
    project_root: Path,
    config_repo: ConfigRepoProtocol,
    profile: ProjectProfile | None,
    detected: DetectedProject | None,
) -> Result[tuple[ProjectProfile, DetectedProject]]:
    active_profile = profile
    if active_profile is None:
        prof_res = config_repo.load_profile()
        if prof_res.is_fail:
            return Result.fail(prof_res.error or "Chýba profil projektu.", prof_res.error_code or "CONFIG_ERROR")
        active_profile = prof_res.unwrap()
    active_detected = detected
    if active_detected is None:
        det_res = detect_project(project_root, custom_commands=active_profile.commands)
        if det_res.is_fail:
            return Result.fail(det_res.error or "Detekcia zlyhala.", det_res.error_code or "DETECT_ERROR")
        active_detected = det_res.unwrap()
    return Result.ok((active_profile, active_detected))


def _save_map_and_overview(
    map_repo: MapRepoProtocol,
    profile: ProjectProfile,
    detected: DetectedProject,
    snapshot: ProjectMapSnapshot,
    overview_tldr: str | None,
) -> Result[str]:
    save_map = map_repo.save_map(snapshot.map_text)
    if save_map.is_fail:
        return Result.fail(save_map.error or "Zápis map.txt zlyhal.", save_map.error_code or "IO_ERROR")
    cache_res = map_repo.save_cache(serialize_cache(snapshot.cache))
    if cache_res.is_fail:
        _LOG.warning("Uloženie map cache zlyhalo: %s", cache_res.error)
    existing_overview = map_repo.load_overview().unwrap_or("")
    ov_res = generate_overview_markdown(
        project_name=profile.name,
        detected=detected,
        entries=snapshot.entries,
        overview_tldr=overview_tldr,
        existing_markdown=existing_overview or None,
    )
    if ov_res.is_fail:
        return Result.fail(ov_res.error or "Generovanie OVERVIEW zlyhalo.", ov_res.error_code or "OVERVIEW_ERROR")
    overview_md = ov_res.unwrap()
    save_ov = map_repo.save_overview(overview_md)
    if save_ov.is_fail:
        return Result.fail(save_ov.error or "Zápis OVERVIEW zlyhal.", save_ov.error_code or "IO_ERROR")
    return Result.ok(overview_md)


def regenerate_map_and_overview(
    project_root: Path,
    config_repo: ConfigRepoProtocol,
    map_repo: MapRepoProtocol,
    profile: ProjectProfile | None = None,
    detected: DetectedProject | None = None,
    overview_tldr: str | None = None,
) -> Result[MapAndOverviewResult]:
    """Jednotná inkrementálna regenerácia mapy projektu, plnej cache a docs/OVERVIEW.md."""
    resolved = _resolve_profile_and_detected(project_root, config_repo, profile, detected)
    if resolved.is_fail:
        return Result.fail(resolved.error or "Príprava projektu zlyhala.", resolved.error_code or "CONFIG_ERROR")
    active_profile, active_detected = resolved.unwrap()
    parsed_cache = deserialize_cache(map_repo.load_cache().unwrap_or({}))
    snap_res = scan_project_map(
        project_root,
        cache=parsed_cache,
        ignore_patterns=active_profile.ignore_patterns,
        blacklist=active_profile.blacklist,
    )
    if snap_res.is_fail:
        return Result.fail(snap_res.error or "Sken mapy zlyhal.", snap_res.error_code or "MAP_ERROR")
    snapshot = snap_res.unwrap()
    ov_res = _save_map_and_overview(map_repo, active_profile, active_detected, snapshot, overview_tldr)
    if ov_res.is_fail:
        return Result.fail(ov_res.error or "Zápis prehľadu zlyhal.", ov_res.error_code or "IO_ERROR")
    return Result.ok(MapAndOverviewResult(map_snapshot=snapshot, overview_markdown=ov_res.unwrap()))


@dataclass(frozen=True, slots=True)
class ProjectWorkflow:
    """Workflow pre otvorenie projektu, správu konfigurácie, pravidiel a prehľadu."""

    project_root: Path
    config_repo: ConfigRepoProtocol
    map_repo: MapRepoProtocol
    rules_repo: RulesRepoProtocol
    app_state_repo: AppStateRepoProtocol | None = None
    global_config_repo: GlobalConfigRepository | None = None

    def open_project(
        self,
        name: str | None = None,
        custom_commands: CommandConfig | None = None,
        show_tooltips: bool = True,
    ) -> Result[OpenProjectResult]:
        """Otvorí projekt, prípadne auto-detekuje profil a zregeneruje mapu s OVERVIEW.md."""
        cfg_res, created_new = self._load_or_create_config(name, custom_commands, show_tooltips)
        if cfg_res.is_fail:
            return Result.fail(cfg_res.error or "Chyba konfigurácie.", cfg_res.error_code or "CONFIG_ERROR")
        stored = cfg_res.unwrap()
        detected_res = detect_project(self.project_root, custom_commands=stored.profile.commands)
        if detected_res.is_fail:
            return Result.fail(detected_res.error or "Detekcia zlyhala.", detected_res.error_code or "DETECT_ERROR")
        detected = detected_res.unwrap()
        refresh_res = self.refresh_map_and_overview(profile=stored.profile, detected=detected)
        if refresh_res.is_fail:
            return Result.fail(refresh_res.error or "Generovanie mapy zlyhalo.", refresh_res.error_code or "MAP_ERROR")
        refreshed = refresh_res.unwrap()
        _LOG.info("Otvorený projekt %s (%s).", stored.profile.name, stored.profile.platform.value)
        return Result.ok(
            OpenProjectResult(
                config=stored,
                detected=detected,
                map_snapshot=refreshed.map_snapshot,
                overview_markdown=refreshed.overview_markdown,
                created_new=created_new,
            )
        )

    def refresh_map_and_overview(
        self,
        profile: ProjectProfile | None = None,
        detected: DetectedProject | None = None,
        overview_tldr: str | None = None,
    ) -> Result[MapAndOverviewResult]:
        """Inkrementálne aktualizuje .codeup/map.txt, plnú cache a docs/OVERVIEW.md."""
        return regenerate_map_and_overview(
            project_root=self.project_root,
            config_repo=self.config_repo,
            map_repo=self.map_repo,
            profile=profile,
            detected=detected,
            overview_tldr=overview_tldr,
        )

    def load_config(self) -> Result[StoredProjectConfig]:
        """Načíta konfiguráciu projektu bez priameho volania repozitára v GUI."""
        return self.config_repo.load_config()

    def load_global_config(self) -> Result[GlobalConfig]:
        """Načíta globálnu konfiguráciu (alebo predvolenú, ak repozitár nie je zapojený)."""
        if self.global_config_repo is None:
            return Result.ok(default_global_config())
        return self.global_config_repo.load()

    def save_global_config(self, config: GlobalConfig) -> Result[Path]:
        """Uloží globálnu konfiguráciu do global_config.json."""
        if self.global_config_repo is None:
            return Result.fail("GlobalConfigRepository nie je zapojený.", "CONFIG_ERROR")
        return self.global_config_repo.save(config)

    def load_overview(self) -> Result[str]:
        """Načíta obsah docs/OVERVIEW.md bez priameho volania repozitára v GUI."""
        return self.map_repo.load_overview()

    def update_config(self, profile: ProjectProfile, show_tooltips: bool = True) -> Result[StoredProjectConfig]:
        """Uloží upravenú konfiguráciu projektu."""
        synced = profile if profile.show_tooltips == show_tooltips else replace(profile, show_tooltips=show_tooltips)
        stored = StoredProjectConfig(profile=synced, show_tooltips=show_tooltips)
        res = self.config_repo.save_config(stored)
        if res.is_fail:
            return Result.fail(res.error or "Uloženie konfigurácie zlyhalo.", res.error_code or "IO_ERROR")
        return Result.ok(stored)

    def load_rules(self) -> Result[str]:
        """Načíta aktuálne Coding Rules projektu."""
        return self.rules_repo.load_rules()

    def update_rules(self, content: str) -> Result[Path]:
        """Uloží upravené Coding Rules projektu."""
        return self.rules_repo.save_rules(content)

    def reset_rules(self) -> Result[str]:
        """Obnoví predvolené Coding Rules."""
        return self.rules_repo.reset_to_default()

    def get_git_modified_files(self) -> Result[tuple[str, ...]]:
        """Vráti zoznam lokálne upravených súborov projektu cez git status."""
        return list_git_modified_files(self.project_root)

    def app_state_path(self) -> Path | None:
        """Vráti cestu k súboru globálneho stavu aplikácie, ak je zapojený."""
        return self.app_state_repo.state_path if self.app_state_repo is not None else None

    def record_recent_project(self) -> Result[AppState | None]:
        """Zaznamená aktuálny projekt do histórie nedávno otvorených projektov."""
        if self.app_state_repo is None:
            return Result.ok(None)
        res = self.app_state_repo.record_project(self.project_root)
        if res.is_fail:
            _LOG.warning("Zaznamenanie nedávneho projektu zlyhalo: %s", res.error)
            return Result.fail(res.error or "Uloženie nedávnych projektov zlyhalo.", res.error_code or "IO_ERROR")
        return Result.ok(res.unwrap())

    def save_settings(
        self,
        profile: ProjectProfile,
        max_tokens_per_file: int,
        max_files: int,
        test_command: tuple[str, ...],
        lint_command: tuple[str, ...],
        show_tooltips: bool,
        blacklist: BlacklistConfig,
        gemini_url: str,
        ai_studio_url: str,
        platform: PlatformType | None = None,
        project_manifest: str | None = None,
        project_sections: tuple[InstructionSection, ...] | None = None,
        overrides: ProjectOverrides | None = None,
        global_config: GlobalConfig | None = None,
    ) -> Result[StoredProjectConfig]:
        """Uloží nastavenia projektu vrátane limitov, príkazov, blacklistu a URL odkazov."""
        if global_config is not None and self.global_config_repo is not None:
            g_res = self.global_config_repo.save(global_config)
            if g_res.is_fail:
                return Result.fail(g_res.error or "Uloženie globálnej konfigurácie zlyhalo.", g_res.error_code or "IO_ERROR")
        updated = replace(
            profile,
            platform=platform if platform is not None else profile.platform,
            blacklist=blacklist,
            limits=replace(profile.limits, max_tokens_per_file=max_tokens_per_file, max_files=max_files),
            commands=replace(profile.commands, test_command=test_command, lint_command=lint_command),
            show_tooltips=show_tooltips,
            project_manifest=project_manifest if project_manifest is not None else profile.project_manifest,
            project_sections=project_sections if project_sections is not None else profile.project_sections,
            overrides=overrides if overrides is not None else profile.overrides,
        )
        stored = StoredProjectConfig(
            profile=updated,
            show_tooltips=show_tooltips,
            gemini_url=gemini_url,
            ai_studio_url=ai_studio_url,
        )
        res = self.config_repo.save_config(stored)
        if res.is_fail:
            return Result.fail(res.error or "Uloženie nastavení zlyhalo.", res.error_code or "IO_ERROR")
        return Result.ok(stored)

    def save_rules_and_settings(
        self,
        profile: ProjectProfile,
        rules_text: str,
        max_tokens_per_file: int,
        max_files: int,
        test_command: tuple[str, ...],
        lint_command: tuple[str, ...],
        show_tooltips: bool,
        blacklist: BlacklistConfig | None = None,
    ) -> Result[StoredProjectConfig]:
        """Uloží Coding Rules a upravený profil projektu vrátane blacklistu v jednom workflow kroku."""
        rules_res = self.update_rules(rules_text)
        if rules_res.is_fail:
            return Result.fail(rules_res.error or "Uloženie pravidiel zlyhalo.", rules_res.error_code or "IO_ERROR")
        updated = replace(
            profile,
            blacklist=blacklist if blacklist is not None else profile.blacklist,
            limits=ContextLimits(max_tokens_per_file, max_files, profile.limits.command_timeout_sec),
            commands=CommandConfig(
                test_command, lint_command, profile.commands.build_command, profile.commands.timeout_sec
            ),
            show_tooltips=show_tooltips,
        )
        return self.update_config(updated, show_tooltips=show_tooltips)

    def _load_or_create_config(
        self,
        name: str | None,
        custom_commands: CommandConfig | None,
        show_tooltips: bool,
    ) -> tuple[Result[StoredProjectConfig], bool]:
        existing = self.config_repo.load_config()
        if existing.is_ok:
            return existing, False
        if existing.error_code not in ("NOT_FOUND", "FILE_NOT_FOUND"):
            return existing, False
        project_name = (name or self.project_root.name).strip()
        prof_res = build_project_profile(project_name, self.project_root, custom_commands=custom_commands)
        if prof_res.is_fail:
            return Result.fail(prof_res.error or "Vytvorenie profilu zlyhalo.", prof_res.error_code or "PROFILE_ERROR"), False
        profile = replace(prof_res.unwrap(), show_tooltips=show_tooltips)
        stored = StoredProjectConfig(profile=profile, show_tooltips=show_tooltips)
        save_res = self.config_repo.save_config(stored)
        if save_res.is_fail:
            return Result.fail(save_res.error or "Zápis project.json zlyhal.", save_res.error_code or "IO_ERROR"), False
        return Result.ok(stored), True
