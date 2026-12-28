from __future__ import annotations
#FP: [V3|wf:C] | Orchestrátor zabalenia súborov, kontextu, chýb testov a dotazníka do .codeup/out/prompt_01..N.txt.
#FD: id=wf.pack | triggers=pack_prompt | inputs=user_prompt,selected_files,audit_mode | outputs=Result[PackResult]

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from src.domain.constants import MAX_FILES, MAX_TOKENS_PER_FILE
from src.domain.enums import WipStatus
from src.domain.models_project import (
    GlobalConfig,
    ProjectProfile,
    format_enabled_sections,
    resolve_effective_limits,
)
from src.repositories.global_config_repo import GlobalConfigRepository
from src.domain.models_wip import COMMENT_PREFIX, WipState
from src.domain.result import Result
from src.services.prompt_renderer import PromptRenderInput, QuestionnaireAnswer, render_prompt
from src.services.prompt_splitter import (
    PackBudgetEstimate,
    PromptSourceFile,
    SplitPromptBundle,
    estimate_pack_budget,
    split_prompt_context,
)
from src.utils.token_utils import estimate_tokens
from src.workflows.protocols import (
    ConfigRepoProtocol,
    MapRepoProtocol,
    ProjectFsRepoProtocol,
    RulesRepoProtocol,
    WipRepoProtocol,
)
from src.workflows.wip_workflow import select_active_wip_files


@dataclass(frozen=True, slots=True)
class PackResult:
    """Výsledok zabalenia promptu do súborov .codeup/out/prompt_01..N.txt."""

    bundle: SplitPromptBundle
    written_paths: tuple[Path, ...]
    selected_files: tuple[str, ...]
    screenshot_paths: tuple[Path, ...] = ()
    prompt_txt_path: Path | None = None


def _build_renderer_answers(wip_state: WipState) -> tuple[QuestionnaireAnswer, ...]:
    if not wip_state.answers:
        return ()
    q_prompts = {}
    if wip_state.questionnaire is not None:
        q_prompts = {q.question_id: q.prompt for q in wip_state.questionnaire.questions}
    rendered: list[QuestionnaireAnswer] = []
    for ans in wip_state.answers:
        options = [v for v in ans.values if not v.startswith(COMMENT_PREFIX)]
        comments = [v[len(COMMENT_PREFIX):] for v in ans.values if v.startswith(COMMENT_PREFIX)]
        prompt_text = "Globálny komentár" if ans.question_id == "__global__" else q_prompts.get(ans.question_id, ans.question_id)
        rendered.append(
            QuestionnaireAnswer(
                question_id=ans.question_id,
                prompt=prompt_text,
                selected_options=tuple(options),
                comment=" ".join(comments),
            )
        )
    return tuple(rendered)





@dataclass(frozen=True, slots=True)
class PackWorkflow:
    """Workflow pre prípravu a rozdelenie AI promptu do výstupného priečinka."""

    config_repo: ConfigRepoProtocol
    map_repo: MapRepoProtocol
    rules_repo: RulesRepoProtocol
    wip_repo: WipRepoProtocol
    fs_repo: ProjectFsRepoProtocol
    project_root: Path | None = None
    global_config_repo: GlobalConfigRepository | None = None
    _token_cache: dict[str, tuple[int, int, int]] = field(default_factory=dict, compare=False, repr=False)

    def _load_pack_context(self) -> Result[tuple[ProjectProfile, str, WipState]]:
        prof_res = self.config_repo.load_profile()
        if prof_res.is_fail:
            return Result.fail(prof_res.error or "Chýba profil projektu.", prof_res.error_code or "CONFIG_ERROR")
        rules_res = self.rules_repo.load_rules()
        if rules_res.is_fail:
            return Result.fail(rules_res.error or "Chýbajú Coding Rules.", rules_res.error_code or "RULES_ERROR")
        wip_res = self.wip_repo.load()
        if wip_res.is_fail and wip_res.error_code not in ("NOT_FOUND", "FILE_NOT_FOUND"):
            return Result.fail(wip_res.error or "Chyba čítania WIP.", wip_res.error_code or "WIP_ERROR")
        return Result.ok((prof_res.unwrap(), rules_res.unwrap(), wip_res.unwrap() if wip_res.is_ok else WipState()))

    def save_screenshot(self, filename: str, data: bytes) -> Result[Path]:
        """Uloží dočasný screenshot cez repozitár projektu."""
        return self.fs_repo.save_screenshot(filename, data)

    def list_screenshots(self) -> Result[tuple[Path, ...]]:
        """Načíta zoznam existujúcich screenshotov projektu."""
        return self.fs_repo.list_screenshots()

    def delete_screenshot(self, filename: str) -> Result[bool]:
        """Odstráni dočasný screenshot podľa názvu súboru."""
        return self.fs_repo.delete_screenshot(filename)

    def clear_screenshots(self) -> Result[int]:
        """Odstráni všetky dočasné screenshoty projektu z .codeup/screenshots."""
        listed = self.list_screenshots()
        if listed.is_fail:
            return Result.fail(listed.error or "Chyba čítania screenshotov.", listed.error_code or "IO_ERROR")
        removed = 0
        for path in listed.unwrap():
            del_res = self.delete_screenshot(path.name)
            if del_res.is_fail:
                return Result.fail(del_res.error or f"Mazanie {path.name} zlyhalo.", del_res.error_code or "IO_ERROR")
            if del_res.unwrap():
                removed += 1
        return Result.ok(removed)

    def _resolve_screenshots(self, screenshot_paths: Sequence[Path | str] | None) -> tuple[Path, ...]:
        raw = self.fs_repo.list_screenshots().unwrap_or(()) if screenshot_paths is None else screenshot_paths
        resolved: list[Path] = []
        for item in raw:
            p = Path(item)
            if p.is_file():
                resolved.append(p)
        return tuple(dict.fromkeys(resolved))

    def _render_and_split(
        self,
        user_prompt: str,
        profile: ProjectProfile,
        rules: str,
        wip_state: WipState,
        sources: tuple[PromptSourceFile, ...],
        audit_mode: bool,
        include_overview: bool,
        screenshot_names: tuple[str, ...] = (),
    ) -> Result[SplitPromptBundle]:
        active_tasks = tuple(t for t in wip_state.tasks if t.status != WipStatus.DONE)
        overview_md = self.map_repo.load_overview().unwrap_or("") if (include_overview or audit_mode) else ""
        render_res = render_prompt(PromptRenderInput(
            user_prompt=user_prompt, coding_rules=rules, project_profile=profile, overview_markdown=overview_md,
            include_overview=include_overview, audit_mode=audit_mode, map_text=self.map_repo.load_map().unwrap_or(""),
            wip_tasks=active_tasks, questionnaire_answers=_build_renderer_answers(wip_state),
            last_test_result=wip_state.last_verify, screenshot_paths=screenshot_names,
        ))
        if render_res.is_fail:
            return Result.fail(render_res.error or "Renderovanie zlyhalo.", render_res.error_code or "RENDER_ERROR")
        global_cfg = self.global_config_repo.load().unwrap_or(GlobalConfig()) if self.global_config_repo is not None else None
        extra_blocks: list[str] = []
        if global_cfg is not None:
            if global_cfg.global_manifest.strip():
                extra_blocks.append(f"## GLOBAL MANIFEST (EN)\n{global_cfg.global_manifest.strip()}")
            extra_blocks.extend(format_enabled_sections(global_cfg.global_sections))
        if profile.project_manifest.strip():
            extra_blocks.append(f"## PROJECT MANIFEST (EN)\n{profile.project_manifest.strip()}")
        extra_blocks.extend(format_enabled_sections(profile.project_sections))
        header_text = render_res.unwrap()
        if extra_blocks:
            header_text = "\n\n".join((*extra_blocks, header_text))
        eff_limits = (
            resolve_effective_limits(global_cfg, profile.overrides)
            if global_cfg is not None
            else profile.limits
        )
        split_res = split_prompt_context(
            header_text=header_text, source_files=sources,
            max_tokens_per_file=eff_limits.max_tokens_per_file, max_files=eff_limits.max_files,
        )
        return split_res if split_res.is_ok else Result.fail(split_res.error or "Delenie promptu zlyhalo.", split_res.error_code or "SPLIT_ERROR")

    def pack_prompt(
        self,
        user_prompt: str,
        selected_files: Sequence[str] | None = None,
        audit_mode: bool = False,
        include_overview: bool = True,
        screenshot_paths: Sequence[Path | str] | None = None,
    ) -> Result[PackResult]:
        """Vyrenderuje hlavičku, pribalí súbory aj screenshoty a zapíše prompt_01..N.txt."""
        ctx_res = self._load_pack_context()
        if ctx_res.is_fail:
            return Result.fail(ctx_res.error or "Chyba načítania kontextu.", ctx_res.error_code or "CONFIG_ERROR")
        profile, rules, wip_state = ctx_res.unwrap()
        resolved = tuple(dict.fromkeys(selected_files)) if selected_files is not None else select_active_wip_files(wip_state)
        src_res = self._load_source_files(resolved)
        if src_res.is_fail:
            return Result.fail(src_res.error or "Chyba čítania súborov.", src_res.error_code or "IO_ERROR")
        shots = self._resolve_screenshots(screenshot_paths)
        shot_names = tuple(p.name for p in shots)
        bundle_res = self._render_and_split(user_prompt, profile, rules, wip_state, src_res.unwrap(), audit_mode, include_overview, shot_names)
        if bundle_res.is_fail:
            return Result.fail(bundle_res.error or "Zostavenie promptu zlyhalo.", bundle_res.error_code or "PACK_ERROR")
        bundle = bundle_res.unwrap()
        parts_content = [part.content for part in bundle.parts]
        write_res = self.fs_repo.write_prompt_pack(parts_content)
        if write_res.is_fail:
            return Result.fail(write_res.error or "Zápis promptov zlyhal.", write_res.error_code or "IO_ERROR")
        return Result.ok(PackResult(bundle=bundle, written_paths=write_res.unwrap(), selected_files=resolved, screenshot_paths=shots, prompt_txt_path=None))

    def _estimate_single_file_tokens(self, rel_path: str) -> int | None:
        if self.project_root is None:
            read_res = self.fs_repo.read_file(rel_path)
            return estimate_tokens(read_res.unwrap()) if read_res.is_ok else None
        full_path = self.project_root / rel_path
        try:
            stat_info = full_path.stat()
        except OSError:
            self._token_cache.pop(rel_path, None)
            return None
        cached = self._token_cache.get(rel_path)
        if cached is not None and cached[0] == stat_info.st_mtime_ns and cached[1] == stat_info.st_size:
            return cached[2]
        read_res = self.fs_repo.read_file(rel_path)
        if read_res.is_fail:
            self._token_cache.pop(rel_path, None)
            return None
        count = estimate_tokens(read_res.unwrap())
        self._token_cache[rel_path] = (stat_info.st_mtime_ns, stat_info.st_size, count)
        return count

    def estimate_file_tokens(self, rel_paths: Sequence[str]) -> dict[str, int]:
        """Odhadne počet tokenov pre každý čitateľný súbor s mtime_ns + size_bytes cache."""
        tokens: dict[str, int] = {}
        for rel_path in rel_paths:
            count = self._estimate_single_file_tokens(rel_path)
            if count is not None:
                tokens[rel_path] = count
        return tokens

    def estimate_budget(self, header_text: str, selected_files: Sequence[str]) -> PackBudgetEstimate:
        """Vypočíta živý odhad tokenového rozpočtu pre vybrané súbory a limity projektu."""
        prof_res = self.config_repo.load_profile()
        max_tokens = prof_res.unwrap().limits.max_tokens_per_file if prof_res.is_ok else MAX_TOKENS_PER_FILE
        max_files = prof_res.unwrap().limits.max_files if prof_res.is_ok else MAX_FILES
        sources: list[PromptSourceFile] = []
        for rel_path in selected_files:
            read_res = self.fs_repo.read_file(rel_path)
            if read_res.is_ok:
                sources.append(PromptSourceFile(rel_path=rel_path, content=read_res.unwrap()))
        return estimate_pack_budget(
            header_text=header_text.strip() or "Zadanie",
            source_files=tuple(sources),
            max_tokens_per_file=max_tokens or MAX_TOKENS_PER_FILE,
            max_files=max_files or MAX_FILES,
        )

    def _load_source_files(self, rel_paths: tuple[str, ...]) -> Result[tuple[PromptSourceFile, ...]]:
        loaded: list[PromptSourceFile] = []
        for rel_path in rel_paths:
            read_res = self.fs_repo.read_file(rel_path)
            if read_res.is_fail:
                return Result.fail(read_res.error or f"Chyba čítania {rel_path}.", read_res.error_code or "IO_ERROR")
            loaded.append(PromptSourceFile(rel_path=rel_path, content=read_res.unwrap()))
        return Result.ok(tuple(loaded))
