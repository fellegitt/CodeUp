from __future__ import annotations
#FP: [V3|wf:C] | Orchestrátor otvorenia projektu, auto-detekcie profilu, inkrementálnej map.txt a pravidiel.
#FD: id=wf.project | triggers=open_project,refresh_map,update_config,update_rules | inputs=project_root,name,config | outputs=Result[OpenProjectResult]
#FD: id=wf.project.rules | triggers=load_rules,reset_rules | inputs=rules_content | outputs=Result[str],Result[Path]

import logging
import shutil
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
    resolve_effective_blacklist,
)
from src.domain.result import Result
from src.repositories.config_repo import StoredProjectConfig
from src.repositories.global_config_repo import GlobalConfigRepository, default_global_config
from src.services.github_service import publish_project_to_github, sync_project_changes
from src.services.project_creator import create_new_project
from src.services.project_detector import DetectedProject, build_project_profile, detect_project
from src.services.project_mapper import (
    ProjectMapSnapshot,
    deserialize_cache,
    list_all_project_files,
    list_git_modified_files,
    scan_project_map,
    serialize_cache,
)
from src.workflows.protocols import (
    AppStateRepoProtocol,
    ConfigRepoProtocol,
    GlobalConfigRepoProtocol,
    MapRepoProtocol,
    RulesRepoProtocol,
)

if TYPE_CHECKING:
    from src.repositories.app_state_repo import AppState

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class OpenProjectResult:
    """Výsledok otvorenia projektu vrátane profilu, detekcie a mapy."""

    config: StoredProjectConfig
    detected: DetectedProject
    map_snapshot: ProjectMapSnapshot
    created_new: bool


def _resolve_profile(
    config_repo: ConfigRepoProtocol,
    profile: ProjectProfile | None,
) -> Result[ProjectProfile]:
    if profile is not None:
        return Result.ok(profile)
    prof_res = config_repo.load_profile()
    if prof_res.is_fail:
        return Result.fail(prof_res.error or "Chýba profil projektu.", prof_res.error_code or "CONFIG_ERROR")
    return Result.ok(prof_res.unwrap())


def _save_map_snapshot(map_repo: MapRepoProtocol, snapshot: ProjectMapSnapshot) -> Result[None]:
    save_map = map_repo.save_map(snapshot.map_text)
    if save_map.is_fail:
        return Result.fail(save_map.error or "Zápis map.txt zlyhal.", save_map.error_code or "IO_ERROR")
    cache_res = map_repo.save_cache(serialize_cache(snapshot.cache))
    if cache_res.is_fail:
        _LOG.warning("Uloženie map cache zlyhalo: %s", cache_res.error)
    return Result.ok(None)


def _effective_ignore_patterns(
    profile: ProjectProfile,
    global_config_repo: GlobalConfigRepoProtocol | None,
) -> tuple[str, ...]:
    global_cfg = default_global_config()
    if global_config_repo is not None:
        loaded = global_config_repo.load()
        if loaded.is_ok:
            global_cfg = loaded.unwrap()
    effective = resolve_effective_blacklist(global_cfg, profile.overrides)
    merged: list[str] = []
    seen: set[str] = set()
    for pattern in (*effective, *profile.ignore_patterns):
        clean = pattern.strip()
        if clean and clean not in seen:
            seen.add(clean)
            merged.append(clean)
    return tuple(merged)


def regenerate_map(
    project_root: Path,
    config_repo: ConfigRepoProtocol,
    map_repo: MapRepoProtocol,
    profile: ProjectProfile | None = None,
    global_config_repo: GlobalConfigRepoProtocol | None = None,
) -> Result[ProjectMapSnapshot]:
    """Jednotná inkrementálna regenerácia .codeup/map.txt a mtime cache."""
    resolved = _resolve_profile(config_repo, profile)
    if resolved.is_fail:
        return Result.fail(resolved.error or "Príprava projektu zlyhala.", resolved.error_code or "CONFIG_ERROR")
    active_profile = resolved.unwrap()
    parsed_cache = deserialize_cache(map_repo.load_cache().unwrap_or({}))
    effective_patterns = _effective_ignore_patterns(active_profile, global_config_repo)
    snap_res = scan_project_map(
        project_root,
        cache=parsed_cache,
        ignore_patterns=effective_patterns,
        blacklist=active_profile.blacklist,
    )
    if snap_res.is_fail:
        return Result.fail(snap_res.error or "Sken mapy zlyhal.", snap_res.error_code or "MAP_ERROR")
    snapshot = snap_res.unwrap()
    save_res = _save_map_snapshot(map_repo, snapshot)
    if save_res.is_fail:
        return Result.fail(save_res.error or "Zápis mapy zlyhal.", save_res.error_code or "IO_ERROR")
    return Result.ok(snapshot)


@dataclass(frozen=True, slots=True)
class ProjectWorkflow:
    """Workflow pre otvorenie projektu, správu konfigurácie, pravidiel a prehľadu."""

    project_root: Path
    config_repo: ConfigRepoProtocol
    map_repo: MapRepoProtocol
    rules_repo: RulesRepoProtocol
    app_state_repo: AppStateRepoProtocol | None = None
    global_config_repo: GlobalConfigRepository | None = None

    def create_project(
        self,
        parent_dir: Path,
        name: str,
        *,
        create_venv: bool = True,
        create_git: bool = True,
    ) -> Result[Path]:
        """Vytvorí nový projekt vo vybranom priečinku s voliteľným .venv a GIT."""
        return create_new_project(
            parent_dir=parent_dir,
            name=name,
            create_venv=create_venv,
            create_git=create_git,
        )

    def publish_to_github(
        self,
        *,
        repo_name: str | None = None,
        private: bool = True,
        commit_message: str = "chore: publish changes to GitHub",
    ) -> Result[str]:
        """Publikuje aktuálny projekt na GitHub s použitím uloženého master kľúča."""
        g_res = self.load_global_config()
        token = g_res.unwrap().github_token if g_res.is_ok else ""
        return publish_project_to_github(
            self.project_root,
            token,
            repo_name=repo_name,
            private=private,
            commit_message=commit_message,
        )

    def sync_github_changes(self, *, commit_message: str = "chore: auto-publish changes") -> Result[bool]:
        """Automaticky commitne a pushne zmeny na GitHub, ak je niečo zmenené."""
        g_res = self.load_global_config()
        token = g_res.unwrap().github_token if g_res.is_ok else ""
        return sync_project_changes(self.project_root, token, commit_message=commit_message)

    def open_project(
        self,
        name: str | None = None,
        custom_commands: CommandConfig | None = None,
        show_tooltips: bool = True,
    ) -> Result[OpenProjectResult]:
        """Otvorí projekt, prípadne auto-detekuje profil a zregeneruje .codeup/map.txt."""
        cfg_res, created_new = self._load_or_create_config(name, custom_commands, show_tooltips)
        if cfg_res.is_fail:
            return Result.fail(cfg_res.error or "Chyba konfigurácie.", cfg_res.error_code or "CONFIG_ERROR")
        stored = cfg_res.unwrap()
        detected_res = detect_project(self.project_root, custom_commands=stored.profile.commands)
        if detected_res.is_fail:
            return Result.fail(detected_res.error or "Detekcia zlyhala.", detected_res.error_code or "DETECT_ERROR")
        detected = detected_res.unwrap()
        refresh_res = self.refresh_map(profile=stored.profile)
        if refresh_res.is_fail:
            return Result.fail(refresh_res.error or "Generovanie mapy zlyhalo.", refresh_res.error_code or "MAP_ERROR")
        snapshot = refresh_res.unwrap()
        _LOG.info("Otvorený projekt %s (%s).", stored.profile.name, stored.profile.platform.value)
        return Result.ok(
            OpenProjectResult(
                config=stored,
                detected=detected,
                map_snapshot=snapshot,
                created_new=created_new,
            )
        )

    def refresh_map(self, profile: ProjectProfile | None = None) -> Result[ProjectMapSnapshot]:
        """Inkrementálne aktualizuje .codeup/map.txt a plnú cache."""
        return regenerate_map(
            project_root=self.project_root,
            config_repo=self.config_repo,
            map_repo=self.map_repo,
            profile=profile,
            global_config_repo=self.global_config_repo,
        )

    def list_tree_files(self, profile: ProjectProfile | None = None) -> tuple[str, ...]:
        """Vráti všetky súbory projektu pre stromové zobrazenie okrem blacklistovaných."""
        resolved = _resolve_profile(self.config_repo, profile)
        if resolved.is_fail:
            return list_all_project_files(self.project_root)
        active = resolved.unwrap()
        return list_all_project_files(
            self.project_root,
            blacklist=active.blacklist,
            ignore_patterns=_effective_ignore_patterns(active, self.global_config_repo),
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

    def remove_recent_project(self, project_root: Path) -> Result[AppState | None]:
        """Odstráni projekt zo zoznamu nedávno otvorených projektov."""
        if self.app_state_repo is None:
            return Result.ok(None)
        res = self.app_state_repo.remove_recent_project(project_root)
        if res.is_fail:
            _LOG.warning("Odstránenie nedávneho projektu zlyhalo: %s", res.error)
            return Result.fail(res.error or "Odstránenie nedávneho projektu zlyhalo.", res.error_code or "IO_ERROR")
        return Result.ok(res.unwrap())

    def prune_missing_recent_projects(self) -> Result[AppState | None]:
        """Automaticky odstráni z histórie projekty, ktorých priečinok už neexistuje."""
        if self.app_state_repo is None:
            return Result.ok(None)
        res = self.app_state_repo.prune_missing_projects()
        if res.is_fail:
            _LOG.warning("Čistenie neexistujúcich projektov zlyhalo: %s", res.error)
            return Result.fail(res.error or "Čistenie nedávnych projektov zlyhalo.", res.error_code or "IO_ERROR")
        return Result.ok(res.unwrap())

    def add_blacklist_pattern(self, pattern: str) -> Result[StoredProjectConfig]:
        """Pridá súbor, priečinok alebo príponu do blacklistu projektu a uloží konfiguráciu."""
        clean = pattern.strip().replace("\\", "/")
        if not clean:
            return Result.fail("Vzor blacklistu nesmie byť prázdny.", error_code="INVALID_PATTERN")
        cfg_res = self.load_config()
        if cfg_res.is_fail:
            return cfg_res
        stored = cfg_res.unwrap()
        bl = stored.profile.blacklist
        if clean.endswith("/"):
            new_bl = BlacklistConfig(bl.files, tuple(dict.fromkeys((*bl.dirs, clean.rstrip("/")))), bl.extensions)
        elif clean.startswith("*.") and "/" not in clean and len(clean) > 2:
            new_bl = BlacklistConfig(bl.files, bl.dirs, tuple(dict.fromkeys((*bl.extensions, clean[1:]))))
        else:
            new_bl = BlacklistConfig(tuple(dict.fromkeys((*bl.files, clean))), bl.dirs, bl.extensions)
        ov = stored.profile.overrides
        new_ov = (
            replace(ov, blacklist_patterns=tuple(dict.fromkeys((*ov.blacklist_patterns, clean))))
            if ov.blacklist_patterns is not None else ov
        )
        updated_stored = StoredProjectConfig(
            profile=replace(stored.profile, blacklist=new_bl, overrides=new_ov),
            show_tooltips=stored.show_tooltips,
            gemini_url=stored.gemini_url,
            ai_studio_url=stored.ai_studio_url,
        )
        save_res = self.config_repo.save_config(updated_stored)
        return Result.ok(updated_stored) if save_res.is_ok else Result.fail(save_res.error or "Uloženie blacklistu zlyhalo.", save_res.error_code or "IO_ERROR")

    def delete_project_path(self, rel_path: str, *, is_dir: bool) -> Result[Path]:
        """Bezpečne odstráni súbor alebo priečinok v rámci koreňa projektu."""
        clean = rel_path.strip().replace("\\", "/").strip("/")
        if not clean or ".." in Path(clean).parts or Path(clean).is_absolute():
            return Result.fail(f"Neplatná cesta na odstránenie: {rel_path}", error_code="INVALID_PATH")
        top = Path(clean).parts[0].lower()
        if top in {".git", ".codeup", ".venv", "venv"}:
            return Result.fail(f"Odstránenie chráneného priečinka '{top}' je zakázané.", error_code="PROTECTED_PATH")
        root = self.project_root.resolve()
        target = (root / clean).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            return Result.fail("Cesta vedie mimo koreňového priečinka projektu.", error_code="INVALID_PATH")
        if not target.exists():
            return Result.fail(f"Položka neexistuje: {clean}", error_code="NOT_FOUND")
        try:
            shutil.rmtree(target) if is_dir else target.unlink()
        except OSError as exc:
            return Result.fail(f"Odstránenie '{clean}' zlyhalo: {exc}", error_code="IO_ERROR")
        return Result.ok(target)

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
        accent_color: str | None = None,
        project_manifest: str | None = None,
        project_sections: tuple[InstructionSection, ...] | None = None,
        overrides: ProjectOverrides | None = None,
        global_config: GlobalConfig | None = None,
    ) -> Result[StoredProjectConfig]:
        """Uloží nastavenia projektu vrátane limitov, príkazov, blacklistu a URL odkazov."""
        # FUNCTION-EXCEPTION: project_and_global_settings
        if global_config is not None and self.global_config_repo is not None:
            g_res = self.global_config_repo.save(global_config)
            if g_res.is_fail:
                return Result.fail(g_res.error or "Uloženie globálnej konfigurácie zlyhalo.", g_res.error_code or "IO_ERROR")
        updated = replace(
            profile,
            platform=platform if platform is not None else profile.platform,
            accent_color=accent_color if accent_color is not None else profile.accent_color,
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
