from __future__ import annotations
#FP: [V3|wf:C] | Orchestrátor zabalenia súborov, kontextu, chýb testov a dotazníka do .codeup/out/prompt_01..N.txt.
#FD: id=wf.pack | triggers=pack_prompt | inputs=user_prompt,selected_files,audit_mode | outputs=Result[PackResult]

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from src.domain.enums import WipStatus
from src.domain.result import Result
from src.repositories.wip_repo import WipState as RepoWipState
from src.services.prompt_renderer import PromptRenderInput, QuestionnaireAnswer, render_prompt
from src.services.prompt_splitter import PromptSourceFile, SplitPromptBundle, split_prompt_context
from src.workflows.protocols import (
    ConfigRepoProtocol,
    MapRepoProtocol,
    ProjectFsRepoProtocol,
    RulesRepoProtocol,
    WipRepoProtocol,
)
from src.workflows.wip_workflow import COMMENT_PREFIX


@dataclass(frozen=True, slots=True)
class PackResult:
    """Výsledok zabalenia promptu do súborov .codeup/out/prompt_01..N.txt."""

    bundle: SplitPromptBundle
    written_paths: tuple[Path, ...]
    selected_files: tuple[str, ...]


def _build_renderer_answers(wip_state: RepoWipState) -> tuple[QuestionnaireAnswer, ...]:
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


def _auto_select_from_wip(wip_state: RepoWipState) -> tuple[str, ...]:
    selected: list[str] = []
    seen: set[str] = set()
    for task in wip_state.tasks:
        if task.status == WipStatus.DONE:
            continue
        for rel_path in task.files:
            if rel_path not in seen:
                seen.add(rel_path)
                selected.append(rel_path)
    return tuple(selected)


@dataclass(frozen=True, slots=True)
class PackWorkflow:
    """Workflow pre prípravu a rozdelenie AI promptu do výstupného priečinka."""

    config_repo: ConfigRepoProtocol
    map_repo: MapRepoProtocol
    rules_repo: RulesRepoProtocol
    wip_repo: WipRepoProtocol
    fs_repo: ProjectFsRepoProtocol

    def pack_prompt(
        self,
        user_prompt: str,
        selected_files: Sequence[str] | None = None,
        audit_mode: bool = False,
        include_overview: bool = True,
    ) -> Result[PackResult]:
        """Vyrenderuje hlavičku, pribalí súbory a zapíše prompt_01..N.txt."""
        prof_res = self.config_repo.load_profile()
        if prof_res.is_fail:
            return Result.fail(prof_res.error or "Chýba profil projektu.", prof_res.error_code or "CONFIG_ERROR")
        profile = prof_res.unwrap()
        rules_res = self.rules_repo.load_rules()
        if rules_res.is_fail:
            return Result.fail(rules_res.error or "Chýbajú Coding Rules.", rules_res.error_code or "RULES_ERROR")
        wip_res = self.wip_repo.load()
        wip_state = wip_res.unwrap() if wip_res.is_ok else RepoWipState()
        if wip_res.is_fail and wip_res.error_code not in ("NOT_FOUND", "FILE_NOT_FOUND"):
            return Result.fail(wip_res.error or "Chyba čítania WIP.", wip_res.error_code or "WIP_ERROR")
        resolved_files = tuple(dict.fromkeys(selected_files)) if selected_files is not None else _auto_select_from_wip(wip_state)
        src_res = self._load_source_files(resolved_files)
        if src_res.is_fail:
            return Result.fail(src_res.error or "Chyba čítania súborov.", src_res.error_code or "IO_ERROR")
        active_tasks = tuple(t for t in wip_state.tasks if t.status != WipStatus.DONE)
        overview_md = self.map_repo.load_overview().unwrap_or("") if (include_overview or audit_mode) else ""
        render_res = render_prompt(
            PromptRenderInput(
                user_prompt=user_prompt,
                coding_rules=rules_res.unwrap(),
                project_profile=profile,
                overview_markdown=overview_md,
                include_overview=include_overview,
                audit_mode=audit_mode,
                map_text=self.map_repo.load_map().unwrap_or(""),
                wip_tasks=active_tasks,
                questionnaire_answers=_build_renderer_answers(wip_state),
                last_test_result=wip_state.last_verify,
            )
        )
        if render_res.is_fail:
            return Result.fail(render_res.error or "Renderovanie zlyhalo.", render_res.error_code or "RENDER_ERROR")
        split_res = split_prompt_context(
            header_text=render_res.unwrap(),
            source_files=src_res.unwrap(),
            max_tokens_per_file=profile.limits.max_tokens_per_file,
            max_files=profile.limits.max_files,
        )
        if split_res.is_fail:
            return Result.fail(split_res.error or "Delenie promptu zlyhalo.", split_res.error_code or "SPLIT_ERROR")
        bundle = split_res.unwrap()
        write_res = self.fs_repo.write_prompt_pack([part.content for part in bundle.parts])
        if write_res.is_fail:
            return Result.fail(write_res.error or "Zápis promptov zlyhal.", write_res.error_code or "IO_ERROR")
        return Result.ok(PackResult(bundle=bundle, written_paths=write_res.unwrap(), selected_files=resolved_files))

    def _load_source_files(self, rel_paths: tuple[str, ...]) -> Result[tuple[PromptSourceFile, ...]]:
        loaded: list[PromptSourceFile] = []
        for rel_path in rel_paths:
            read_res = self.fs_repo.read_file(rel_path)
            if read_res.is_fail:
                return Result.fail(read_res.error or f"Chyba čítania {rel_path}.", read_res.error_code or "IO_ERROR")
            loaded.append(PromptSourceFile(rel_path=rel_path, content=read_res.unwrap()))
        return Result.ok(tuple(loaded))
