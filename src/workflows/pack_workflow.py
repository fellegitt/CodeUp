from __future__ import annotations
#FP: [V3|wf:C] | Zabalenie kontextu cez context_budgeter (7-krokový kontrakt, limity, binárne prílohy) a WipStateRepository.
#FD: id=wf.pack | triggers=pack_prompt,estimate_file_tokens,estimate_budget | inputs=user_prompt,selected_files | outputs=Result[PackResult]
#FD: id=wf.pack.screenshots | triggers=save_screenshot,list_screenshots,delete_screenshot,clear_screenshots | inputs=filename,data | outputs=Result[Path]

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
import time
from typing import Any, Final
from uuid import uuid4

from src.domain.constants import (
    DEFAULT_TOKEN_COEFFICIENT,
    PROMPT_BUNDLE_MAX_TOKENS,
    PROMPT_FILE_PATH,
    PROMPT_HARD_MAX_TOKENS,
    PROMPT_MAX_ATTACHMENTS,
    PROMPT_TARGET_TOKENS,
    WIP_MAX_TOKENS,
)
from src.domain.enums import WipTaskStatus
from src.domain.models_project import GlobalConfig, InstructionSection
from src.domain.models_wip import WipEngineState
from src.domain.result import Result
from src.repositories.ai_interaction_repo import (
    AiInteractionPhase,
    AiInteractionRecord,
    AiInteractionStatus,
    AttachedFileMeta,
    utc_now_iso,
)
from src.services.context_budgeter import (
    AttachmentCandidate,
    BudgetedPromptResult,
    BudgetLimits,
    ContextBudgetInput,
    build_budgeted_prompt,
)
from src.services.repair_planner import build_priority_repair_prompt, select_repair_files
from src.services.wip_compiler import compile_wip_txt
from src.utils.path_utils import normalize_slashes
from src.utils.token_utils import estimate_tokens
from src.workflows.protocols import (
    AiInteractionRepoProtocol,
    ConfigRepoProtocol,
    MapRepoProtocol,
    ProjectFsRepoProtocol,
    RulesRepoProtocol,
    WipRepoProtocol,
    WipStateRepoProtocol,
)

AUTO_WIP_PROMPT: Final[str] = "Pokračuj v riešení najprioritnejšej otvorenej WIP úlohy podľa .codeup/wip.txt."
MAINTENANCE_PROMPT: Final[str] = (
    "WIP fronta je prázdna. Vykonaj udržiavacie kolo: skontroluj priložené nezmapované "
    "alebo zastarané súbory a navrhni prípadné zlepšenia."
)
_MAINTENANCE_SKIP_DIRS: Final[frozenset[str]] = frozenset({".git", ".codeup", ".venv", "venv", "__pycache__"})
_MAINTENANCE_EXTS: Final[frozenset[str]] = frozenset({".py", ".md", ".json", ".toml", ".dart", ".kt", ".java", ".ts"})
_MAINTENANCE_SCAN_LIMIT: Final[int] = 20


@dataclass(frozen=True, slots=True)
class BudgetEstimate:
    """Typovaný odhad použitých tokenov vzhľadom na limit balíka."""

    used_tokens: int
    max_tokens: int

    def __post_init__(self) -> None:
        if self.used_tokens < 0 or self.max_tokens < 0:
            raise ValueError("Hodnoty BudgetEstimate nesmú byť záporné.")


@dataclass(frozen=True, slots=True)
class PackResult:
    """Výsledok zabalenia a zápisu prompt balíka."""

    bundle: BudgetedPromptResult
    written_paths: tuple[Path, ...]
    selected_files: tuple[str, ...]
    screenshot_paths: tuple[Path, ...] = ()
    prompt_txt_path: Path | None = None
    attached_binary_files: tuple[str, ...] = ()
    dropped_files: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    round_number: int = 1
    is_repair: bool = False


def _enabled_sections(sections: Sequence[InstructionSection]) -> tuple[str, ...]:
    return tuple(
        f"### {sec.title}\n{sec.content}".strip()
        for sec in sections
        if sec.enabled and sec.content.strip()
    )


def _validate_safe_rel_path(project_root: Path | None, raw_rel: str) -> Result[str]:
    norm = normalize_slashes(raw_rel).strip()
    if not norm:
        return Result.ok("")
    if norm.startswith("/") or raw_rel.lstrip().startswith("\\"):
        return Result.fail(f"Absolútna cesta nie je povolená: {norm}", "INVALID_PATH")
    posix = PurePosixPath(norm)
    if ".." in posix.parts:
        return Result.fail(f"Path traversal nie je povolený: {norm}", "PATH_TRAVERSAL")
    first = posix.parts[0] if posix.parts else ""
    if len(first) == 2 and first[1] == ":" and first[0].isalpha():
        return Result.fail(f"Cesta s diskom nie je povolená: {norm}", "INVALID_PATH")
    if project_root is None:
        return Result.ok(norm)
    try:
        root_resolved = project_root.resolve()
        candidate = project_root
        for part in posix.parts:
            candidate = candidate / part
            if candidate.is_symlink():
                return Result.fail(f"Symlink nie je povolený: {norm}", "SYMLINK_ERROR")
        resolved = candidate.resolve(strict=False)
        resolved.relative_to(root_resolved)
    except ValueError:
        return Result.fail(f"Cesta uniká mimo koreňa projektu: {norm}", "PATH_TRAVERSAL")
    except OSError as exc:
        return Result.fail(f"Chyba prístupu k ceste {norm}: {exc}", "IO_ERROR")
    return Result.ok(norm)


def _wip_priority_paths(state: WipEngineState) -> tuple[str, ...]:
    ordered: list[str] = []
    seen: set[str] = set()
    if state.pending_repair is not None:
        for rel in state.pending_repair.affected_files:
            norm = normalize_slashes(rel)
            if norm and norm not in seen:
                seen.add(norm)
                ordered.append(norm)
    open_tasks = sorted(
        (task for task in state.tasks if task.status != WipTaskStatus.DONE),
        key=lambda task: (-task.priority, task.id),
    )
    for task in open_tasks:
        for rel in task.files:
            norm = normalize_slashes(rel)
            if norm not in seen:
                seen.add(norm)
                ordered.append(norm)
    return tuple(ordered)


def _format_runtime_errors_prompt(entries: Sequence[Any]) -> str:
    lines = [
        "PRIORITNÁ OPRAVA RUNTIME CHÝB (.codeup/errors.json):",
        "Najprv diagnostikuj a oprav nasledujúce nevyriešené runtime chyby:",
    ]
    for item in entries[:5]:
        err_hash = str(item.error_hash)
        source = str(item.source)
        err_type = str(item.error_type)
        msg = str(item.message).strip()
        tb = str(item.traceback).strip()
        lines.append(f"- [{err_hash}] ({source}) {err_type}: {msg}")
        if tb:
            tail = "\n".join(tb.splitlines()[-6:])
            lines.append(f"  Traceback:\n  {tail.replace(chr(10), chr(10) + '  ')}")
    return "\n".join(lines)


@dataclass(slots=True)
class PackWorkflow:
    """Orchestruje zostavenie kontextového balíka cez context_budgeter a WipStateRepository."""

    config_repo: ConfigRepoProtocol
    map_repo: MapRepoProtocol
    rules_repo: RulesRepoProtocol
    wip_repo: WipRepoProtocol
    fs_repo: ProjectFsRepoProtocol
    project_root: Path | None = None
    global_config_repo: Any | None = None
    wip_state_repo: WipStateRepoProtocol | None = None
    error_log_repo: Any | None = None
    interaction_repo: AiInteractionRepoProtocol | None = None
    _token_cache: dict[str, tuple[int, int, int]] = field(default_factory=dict)

    def _build_attached_meta(
        self,
        candidates: Sequence[AttachmentCandidate],
        budgeted: BudgetedPromptResult,
    ) -> tuple[AttachedFileMeta, ...]:
        included_set = set(budgeted.included_files)
        binary_set = set(budgeted.attached_binary_files)
        meta: list[AttachedFileMeta] = []
        seen: set[str] = set()
        for item in candidates:
            if item.rel_path in seen:
                continue
            seen.add(item.rel_path)
            size_bytes = len(item.raw_bytes) if item.raw_bytes is not None else len(item.content.encode("utf-8"))
            tokens = estimate_tokens(item.content, DEFAULT_TOKEN_COEFFICIENT) if item.content else max(1, int(size_bytes / DEFAULT_TOKEN_COEFFICIENT))
            meta.append(AttachedFileMeta(
                rel_path=item.rel_path,
                size_bytes=size_bytes,
                estimated_tokens=tokens,
                is_binary=item.rel_path in binary_set,
                included=item.rel_path in included_set,
            ))
        return tuple(meta)

    def _log_pack_event(
        self,
        *,
        run_id: str,
        round_number: int,
        status: AiInteractionStatus,
        started_at: float,
        prompt_text: str,
        attached_files: tuple[AttachedFileMeta, ...] = (),
        result_summary: str = "",
        error_code: str = "",
        error_message: str = "",
    ) -> None:
        if self.interaction_repo is None:
            return
        self.interaction_repo.append_record(AiInteractionRecord(
            phase=AiInteractionPhase.PROMPT_BUILD,
            timestamp=utc_now_iso(),
            run_id=run_id,
            round_number=round_number,
            status=status,
            duration_ms=(time.perf_counter() - started_at) * 1000.0,
            prompt_text=prompt_text,
            attached_files=attached_files,
            result_summary=result_summary,
            error_code=error_code,
            error_message=error_message,
        ))

    def save_screenshot(self, filename: str, data: bytes) -> Result[Path]:
        """Uloží dočasný screenshot do .codeup/screenshots."""
        return self.fs_repo.save_screenshot(filename, data)

    def list_screenshots(self) -> Result[tuple[Path, ...]]:
        """Vráti zoznam dočasných screenshotov projektu."""
        return self.fs_repo.list_screenshots()

    def delete_screenshot(self, filename: str) -> Result[bool]:
        """Zmaže vybraný dočasný screenshot."""
        return self.fs_repo.delete_screenshot(filename)

    def clear_screenshots(self) -> Result[int]:
        """Odstráni všetky dočasné screenshoty v .codeup/screenshots."""
        listed = self.fs_repo.list_screenshots()
        if listed.is_fail:
            return Result.fail(listed.error or "Chyba načítania screenshotov.", listed.error_code or "IO_ERROR")
        removed = 0
        for path in listed.unwrap():
            del_res = self.fs_repo.delete_screenshot(path.name)
            if del_res.is_ok and del_res.unwrap():
                removed += 1
        return Result.ok(removed)

    def _load_global_config(self) -> GlobalConfig:
        if self.global_config_repo is None:
            return GlobalConfig()
        res = self.global_config_repo.load()
        return res.unwrap() if res.is_ok else GlobalConfig()

    def _load_runtime_errors(self) -> tuple[Any, ...]:
        if self.error_log_repo is None:
            return ()
        res = self.error_log_repo.load_entries()
        return tuple(res.unwrap()) if res.is_ok else ()

    def _prepare_wip_state(self) -> Result[tuple[WipEngineState, str, bool]]:
        if self.wip_state_repo is None:
            return Result.ok((WipEngineState(), "", True))
        existed = self.wip_state_repo.state_path.is_file()
        loaded = self.wip_state_repo.load_state() if existed else Result.ok(WipEngineState())
        if loaded.is_fail:
            return Result.fail(loaded.error or "Chyba čítania wip_state.json", loaded.error_code or "WIP_STATE_ERROR")
        current = loaded.unwrap()
        session = current.active_session.strip() or f"s-{uuid4().hex[:8]}"
        round_num = max(1, current.current_round)
        updated = replace(current, active_session=session, current_round=round_num)
        wip_txt = compile_wip_txt(updated)
        save_s = self.wip_state_repo.save_state(updated)
        if save_s.is_fail:
            return Result.fail(save_s.error or "Chyba zápisu wip_state.json", save_s.error_code or "IO_ERROR")
        save_t = self.wip_state_repo.save_wip_txt(wip_txt)
        if save_t.is_fail:
            return Result.fail(save_t.error or "Chyba zápisu wip.txt", save_t.error_code or "IO_ERROR")
        wip_empty = (updated.pending_repair is None) and (
            not any(task.status != WipTaskStatus.DONE for task in updated.tasks)
        )
        return Result.ok((updated, wip_txt, wip_empty))

    def _read_single_candidate(self, norm: str) -> Result[AttachmentCandidate | None]:
        if self.project_root is None:
            read_res = self.fs_repo.read_file(norm)
            return Result.ok(AttachmentCandidate(rel_path=norm, content=read_res.unwrap()) if read_res.is_ok else None)
        target = self.project_root / norm
        try:
            if target.is_file():
                return Result.ok(AttachmentCandidate(rel_path=norm, raw_bytes=target.read_bytes()))
        except OSError as exc:
            return Result.fail(f"Chyba čítania súboru {norm}: {exc}", "IO_ERROR")
        return Result.ok(None)

    def _collect_candidates(self, rel_paths: Sequence[str]) -> Result[tuple[AttachmentCandidate, ...]]:
        items: list[AttachmentCandidate] = []
        seen: set[str] = set()
        for raw_rel in rel_paths:
            valid_res = _validate_safe_rel_path(self.project_root, raw_rel)
            if valid_res.is_fail:
                return Result.fail(
                    valid_res.error or "Neplatná relatívna cesta.",
                    valid_res.error_code or "INVALID_PATH",
                )
            norm = valid_res.unwrap()
            if not norm or norm in seen:
                continue
            seen.add(norm)
            item_res = self._read_single_candidate(norm)
            if item_res.is_fail:
                return Result.fail(item_res.error or "Chyba čítania súboru.", item_res.error_code or "IO_ERROR")
            candidate = item_res.unwrap()
            if candidate is not None:
                items.append(candidate)
        return Result.ok(tuple(items))

    def _filter_existing_binaries(self, rel_paths: Sequence[str]) -> tuple[str, ...]:
        existing: list[str] = []
        for raw_rel in rel_paths:
            valid_res = _validate_safe_rel_path(self.project_root, raw_rel)
            if valid_res.is_fail:
                continue
            norm = valid_res.unwrap()
            if not norm:
                continue
            if self.project_root is None:
                existing.append(norm)
                continue
            try:
                if (self.project_root / norm).is_file():
                    existing.append(norm)
            except OSError:
                continue
        return tuple(existing)

    def _scan_maintenance_candidates(self) -> tuple[AttachmentCandidate, ...]:
        if self.project_root is None or not self.project_root.is_dir():
            return ()
        items: list[AttachmentCandidate] = []
        for path in sorted(self.project_root.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in _MAINTENANCE_EXTS:
                continue
            rel_parts = path.relative_to(self.project_root).parts
            if any(part in _MAINTENANCE_SKIP_DIRS for part in rel_parts):
                continue
            rel = normalize_slashes("/".join(rel_parts))
            items.append(AttachmentCandidate(rel_path=rel, raw_bytes=path.read_bytes()))
            if len(items) >= _MAINTENANCE_SCAN_LIMIT:
                break
        return tuple(items)

    def _resolve_screenshots(self, screenshot_paths: Sequence[Path] | None) -> tuple[Path, ...]:
        if screenshot_paths is not None:
            return tuple(screenshot_paths)
        listed = self.list_screenshots()
        return listed.unwrap() if listed.is_ok else ()

    def _resolve_prompt_and_files(
        self,
        user_prompt: str,
        selected_files: Sequence[str] | None,
        engine_state: WipEngineState,
        wip_empty: bool,
    ) -> tuple[str, tuple[str, ...], bool]:
        pending_repair = engine_state.pending_repair
        runtime_errors = self._load_runtime_errors()
        clean_prompt = user_prompt.strip()
        is_repair = pending_repair is not None or bool(runtime_errors)
        if pending_repair is not None:
            repair_prompt = build_priority_repair_prompt(pending_repair)
            clean_prompt = (
                repair_prompt
                if not clean_prompt
                else f"{repair_prompt}\n\n---\nPôvodná požiadavka (riešiť až po oprave):\n{clean_prompt}"
            )
            priority_selected = select_repair_files(pending_repair, selected_files or ())
        else:
            if not clean_prompt and not runtime_errors:
                clean_prompt = MAINTENANCE_PROMPT if wip_empty else AUTO_WIP_PROMPT
            priority_selected = tuple(selected_files or ())
        if runtime_errors:
            rt_prompt = _format_runtime_errors_prompt(runtime_errors)
            clean_prompt = rt_prompt if not clean_prompt else f"{rt_prompt}\n\n---\n{clean_prompt}"
        return clean_prompt, priority_selected, is_repair

    def _persist_pack_result(
        self,
        budgeted: BudgetedPromptResult,
        shots: tuple[Path, ...],
        round_number: int,
        is_repair: bool,
    ) -> Result[PackResult]:
        part_texts = [part.content for part in budgeted.parts]
        write_res = self.fs_repo.write_prompt_pack(part_texts)
        if write_res.is_fail:
            return Result.fail(write_res.error or "Zápis promptov zlyhal.", write_res.error_code or "IO_ERROR")
        txt_res = self.fs_repo.write_file(PROMPT_FILE_PATH, "\n\n".join(part_texts))
        return Result.ok(
            PackResult(
                bundle=budgeted,
                written_paths=write_res.unwrap(),
                selected_files=budgeted.included_files,
                screenshot_paths=shots,
                prompt_txt_path=txt_res.unwrap() if txt_res.is_ok else None,
                attached_binary_files=self._filter_existing_binaries(budgeted.attached_binary_files),
                dropped_files=budgeted.dropped_files,
                warnings=budgeted.warnings,
                round_number=round_number,
                is_repair=is_repair,
            )
        )

    def pack_prompt(
        self,
        user_prompt: str,
        selected_files: Sequence[str] | None = None,
        audit_mode: bool = False,
        include_overview: bool = True,
        screenshot_paths: Sequence[Path] | None = None,
        need_files: Sequence[str] | None = None,
        is_manual_round: bool = True,
    ) -> Result[PackResult]:
        """Zostaví kontextový balík v 7-krokovom poradí cez context_budgeter a zapíše ho na disk."""
        _ = (audit_mode, include_overview)
        started = time.perf_counter()
        cfg_res = self.config_repo.load_config()
        if cfg_res.is_fail:
            self._log_pack_event(
                run_id="", round_number=0, status=AiInteractionStatus.FAILED, started_at=started,
                prompt_text=user_prompt.strip(), error_code=cfg_res.error_code or "CONFIG_ERROR",
                error_message=cfg_res.error or "Chyba načítania konfigurácie.",
            )
            return Result.fail(cfg_res.error or "Chyba načítania konfigurácie.", cfg_res.error_code or "CONFIG_ERROR")
        wip_res = self._prepare_wip_state()
        if wip_res.is_fail:
            self._log_pack_event(
                run_id="", round_number=0, status=AiInteractionStatus.FAILED, started_at=started,
                prompt_text=user_prompt.strip(), error_code=wip_res.error_code or "WIP_STATE_ERROR",
                error_message=wip_res.error or "Chyba WIP stavu.",
            )
            return Result.fail(wip_res.error or "Chyba WIP stavu.", wip_res.error_code or "WIP_STATE_ERROR")
        profile = cfg_res.unwrap().profile
        global_cfg = self._load_global_config()
        engine_state, wip_txt, wip_empty = wip_res.unwrap()
        run_id = engine_state.active_session
        round_no = engine_state.current_round
        clean_prompt, priority_selected, is_repair = self._resolve_prompt_and_files(
            user_prompt, selected_files, engine_state, wip_empty
        )
        shots = self._resolve_screenshots(screenshot_paths)
        manual_res = self._collect_candidates(priority_selected)
        if manual_res.is_fail:
            self._log_pack_event(
                run_id=run_id, round_number=round_no, status=AiInteractionStatus.FAILED, started_at=started,
                prompt_text=clean_prompt, error_code=manual_res.error_code or "INVALID_PATH",
                error_message=manual_res.error or "Neplatná cesta prílohy.",
            )
            return Result.fail(manual_res.error or "Neplatná cesta prílohy.", manual_res.error_code or "INVALID_PATH")
        wip_files_res = self._collect_candidates(_wip_priority_paths(engine_state))
        if wip_files_res.is_fail:
            self._log_pack_event(
                run_id=run_id, round_number=round_no, status=AiInteractionStatus.FAILED, started_at=started,
                prompt_text=clean_prompt, error_code=wip_files_res.error_code or "INVALID_PATH",
                error_message=wip_files_res.error or "Neplatná WIP cesta.",
            )
            return Result.fail(wip_files_res.error or "Neplatná WIP cesta.", wip_files_res.error_code or "INVALID_PATH")
        need_res = self._collect_candidates(need_files or ())
        if need_res.is_fail:
            self._log_pack_event(
                run_id=run_id, round_number=round_no, status=AiInteractionStatus.FAILED, started_at=started,
                prompt_text=clean_prompt, error_code=need_res.error_code or "INVALID_PATH",
                error_message=need_res.error or "Neplatná need_files cesta.",
            )
            return Result.fail(need_res.error or "Neplatná need_files cesta.", need_res.error_code or "INVALID_PATH")
        maint_cands = self._scan_maintenance_candidates() if (is_manual_round and wip_empty) else ()
        all_candidates = (*manual_res.unwrap(), *wip_files_res.unwrap(), *need_res.unwrap(), *maint_cands)
        budget_res = build_budgeted_prompt(
            ContextBudgetInput(
                user_request=clean_prompt,
                global_manifest=global_cfg.global_manifest,
                global_sections=_enabled_sections(global_cfg.global_sections),
                project_manifest=profile.project_manifest,
                project_sections=_enabled_sections(profile.project_sections),
                wip_text=wip_txt,
                map_text=self.map_repo.load_map().unwrap_or(""),
                manual_files=manual_res.unwrap(),
                wip_priority_files=wip_files_res.unwrap(),
                need_files=need_res.unwrap(),
                maintenance_candidates=maint_cands,
                screenshot_paths=tuple(p.name for p in shots),
                is_manual_round=is_manual_round,
                wip_is_empty=wip_empty,
                limits=BudgetLimits(
                    target_tokens_per_part=PROMPT_TARGET_TOKENS,
                    hard_max_tokens_per_part=PROMPT_HARD_MAX_TOKENS,
                    bundle_max_tokens=PROMPT_BUNDLE_MAX_TOKENS,
                    wip_max_tokens=WIP_MAX_TOKENS,
                    max_attachments=PROMPT_MAX_ATTACHMENTS,
                    chars_per_token=DEFAULT_TOKEN_COEFFICIENT,
                ),
            )
        )
        if budget_res.is_fail:
            self._log_pack_event(
                run_id=run_id, round_number=round_no, status=AiInteractionStatus.FAILED, started_at=started,
                prompt_text=clean_prompt, error_code=budget_res.error_code or "BUDGET_ERROR",
                error_message=budget_res.error or "Zostavenie balíka zlyhalo.",
            )
            return Result.fail(budget_res.error or "Zostavenie balíka zlyhalo.", budget_res.error_code or "BUDGET_ERROR")
        budgeted = budget_res.unwrap()
        persist_res = self._persist_pack_result(budgeted, shots, round_no, is_repair)
        attached_meta = self._build_attached_meta(all_candidates, budgeted)
        if persist_res.is_fail:
            self._log_pack_event(
                run_id=run_id, round_number=round_no, status=AiInteractionStatus.FAILED, started_at=started,
                prompt_text=clean_prompt, attached_files=attached_meta,
                error_code=persist_res.error_code or "IO_ERROR", error_message=persist_res.error or "Zápis promptov zlyhal.",
            )
            return persist_res
        self._log_pack_event(
            run_id=run_id, round_number=round_no, status=AiInteractionStatus.OK, started_at=started,
            prompt_text=clean_prompt, attached_files=attached_meta,
            result_summary=f"Zostavený balík: {len(budgeted.parts)} častí, {len(budgeted.included_files)} súborov.",
        )
        return persist_res

    def estimate_file_tokens(self, rel_paths: Sequence[str]) -> dict[str, int]:
        """Odhadne tokeny súborov s cache podľa mtime_ns a veľkosti."""
        estimates: dict[str, int] = {}
        for raw_rel in rel_paths:
            norm = normalize_slashes(raw_rel)
            if self.project_root is not None:
                target = self.project_root / norm
                if not target.is_file():
                    continue
                st = target.stat()
                cached = self._token_cache.get(norm)
                if cached is not None and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
                    estimates[norm] = cached[2]
                    continue
            read_res = self.fs_repo.read_file(norm)
            if read_res.is_fail:
                continue
            tokens = estimate_tokens(read_res.unwrap(), DEFAULT_TOKEN_COEFFICIENT)
            estimates[norm] = tokens
            if self.project_root is not None:
                st = (self.project_root / norm).stat()
                self._token_cache[norm] = (st.st_mtime_ns, st.st_size, tokens)
        return estimates

    def estimate_budget(self, header_text: str, selected_files: Sequence[str]) -> BudgetEstimate:
        """Vráti typovaný odhad použitých tokenov a limitu balíka."""
        header_tokens = estimate_tokens(header_text, DEFAULT_TOKEN_COEFFICIENT)
        files_tokens = sum(self.estimate_file_tokens(selected_files).values())
        return BudgetEstimate(
            used_tokens=header_tokens + files_tokens,
            max_tokens=PROMPT_BUNDLE_MAX_TOKENS,
        )
