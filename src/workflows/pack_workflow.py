from __future__ import annotations
#FP: [V3|wf:C] | Zabalenie kontextu cez context_budgeter (7-krokový kontrakt, auto need_files, binárky, screenshoty).
#FD: id=wf.pack | triggers=pack_prompt,estimate_file_tokens,estimate_budget,log_ui_interaction | inputs=user_prompt,selected_files | outputs=Result[PackResult]

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
import logging
from pathlib import Path, PurePosixPath
import time
from typing import Any, Final
from uuid import uuid4

from src.domain.constants import (
    BINARY_FILE_EXTENSIONS,
    DEFAULT_TOKEN_COEFFICIENT,
    PROMPT_BUNDLE_MAX_TOKENS,
    PROMPT_FILE_PATH,
    PROMPT_HARD_MAX_TOKENS,
    PROMPT_MAX_ATTACHMENTS,
    PROMPT_TARGET_TOKENS,
    WIP_MAX_TOKENS,
)
from src.domain.enums import AiInteractionPhase, AiInteractionStatus, WipTaskStatus
from src.domain.models_patch import AttachedFileMeta
from src.domain.models_project import (
    GlobalConfig,
    InstructionSection,
    format_enabled_sections,
    resolve_effective_blacklist,
)
from src.domain.models_wip import WipEngineState
from src.domain.result import Result
from src.repositories.ai_interaction_repo import log_ai_interaction
from src.services.context_budgeter import (
    AttachmentCandidate,
    BudgetedPromptResult,
    BudgetLimits,
    ContextBudgetInput,
    build_budgeted_prompt,
)
from src.services.prompt_renderer import apply_rules_placeholders, format_system_contract_en
from src.services.repair_planner import build_priority_repair_prompt, select_repair_files
from src.services.wip_compiler import compile_wip_txt
from src.utils.path_utils import normalize_slashes
from src.utils.token_utils import estimate_tokens
from src.workflows.loop_wip_ops import ensure_active_wip_task
from src.workflows.protocols import (
    AiInteractionRepoProtocol,
    ConfigRepoProtocol,
    MapRepoProtocol,
    ProjectFsRepoProtocol,
    RulesRepoProtocol,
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
_LOG = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class BudgetEstimate:
    used_tokens: int
    max_tokens: int

    def __post_init__(self) -> None:
        if self.used_tokens < 0 or self.max_tokens < 0:
            raise ValueError("Hodnoty BudgetEstimate nesmú byť záporné.")


@dataclass(frozen=True, slots=True)
class PackResult:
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
    wip_state: WipEngineState | None = None


def _render_sections(sections: Sequence[InstructionSection], python_version: str, stack: str) -> tuple[str, ...]:
    formatted = format_enabled_sections(tuple(sections))
    return tuple(apply_rules_placeholders(item, python_version, stack) for item in formatted)


def _is_blacklisted_rel(rel: str, patterns: Sequence[str]) -> bool:
    parts = PurePosixPath(rel).parts
    name = parts[-1] if parts else rel
    suffix = Path(name).suffix.lower()
    for raw in patterns:
        pat = normalize_slashes(raw).strip()
        if not pat:
            continue
        if pat.endswith("/"):
            if pat.rstrip("/") in parts[:-1]:
                return True
        elif pat.startswith("*.") and len(pat) > 2:
            if suffix == pat[1:].lower():
                return True
        elif rel == pat or name == pat:
            return True
    return False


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
        root_res = project_root.resolve()
        cur = project_root
        for part in posix.parts:
            cur = cur / part
            if cur.is_symlink():
                return Result.fail(f"Symlink nie je povolený: {norm}", "SYMLINK_ERROR")
        cur.resolve(strict=False).relative_to(root_res)
    except ValueError:
        return Result.fail(f"Cesta uniká mimo koreňa projektu: {norm}", "PATH_TRAVERSAL")
    except OSError as exc:
        return Result.fail(f"Chyba prístupu k ceste {norm}: {exc}", "IO_ERROR")
    return Result.ok(norm)


def _wip_priority_paths(state: WipEngineState) -> tuple[str, ...]:
    paths: list[str] = []
    if state.pending_repair is not None:
        paths.extend(normalize_slashes(r) for r in state.pending_repair.affected_files if r.strip())
    open_tasks = sorted((t for t in state.tasks if t.status != WipTaskStatus.DONE), key=lambda t: (-t.priority, t.id))
    paths.extend(normalize_slashes(r) for t in open_tasks for r in t.files if r.strip())
    return tuple(dict.fromkeys(paths))


def _format_runtime_errors_prompt(entries: Sequence[Any]) -> str:
    lines = ["PRIORITNÁ OPRAVA RUNTIME CHÝB (.codeup/errors.json):", "Najprv diagnostikuj a oprav nasledujúce nevyriešené runtime chyby:"]
    for item in entries[:5]:
        lines.append(f"- [{item.error_hash}] ({item.source}) {item.error_type}: {str(item.message).strip()}")
        tb = str(item.traceback).strip()
        if tb:
            tail = "\n  ".join(tb.splitlines()[-6:])
            lines.append(f"  Traceback:\n  {tail}")
    return "\n".join(lines)


@dataclass(slots=True)
class PackWorkflow:
    """Orchestruje zostavenie kontextového balíka cez context_budgeter a WipStateRepository."""

    config_repo: ConfigRepoProtocol
    map_repo: MapRepoProtocol
    rules_repo: RulesRepoProtocol
    fs_repo: ProjectFsRepoProtocol
    project_root: Path | None = None
    global_config_repo: Any | None = None
    wip_state_repo: WipStateRepoProtocol | None = None
    error_log_repo: Any | None = None
    interaction_repo: AiInteractionRepoProtocol | None = None
    _token_cache: dict[str, tuple[int, int, int]] = field(default_factory=dict)

    def log_ui_interaction(
        self,
        *,
        phase: AiInteractionPhase,
        run_id: str,
        round_number: int,
        status: AiInteractionStatus,
        attached_files: tuple[AttachedFileMeta, ...] = (),
        response_text: str = "",
        result_summary: str = "",
        error_code: str = "",
        error_message: str = "",
        metadata: tuple[tuple[str, str], ...] = (),
    ) -> None:
        log_ai_interaction(
            self.interaction_repo, phase=phase, run_id=run_id, round_number=round_number,
            status=status, attached_files=attached_files, response_text=response_text,
            result_summary=result_summary, error_code=error_code, error_message=error_message,
            metadata=metadata, logger=_LOG,
        )

    def _build_attached_meta(self, candidates: Sequence[AttachmentCandidate], budgeted: BudgetedPromptResult) -> tuple[AttachedFileMeta, ...]:
        inc, bins, meta, seen = set(budgeted.included_files), set(budgeted.attached_binary_files), [], set()
        for item in candidates:
            if item.rel_path in seen:
                continue
            seen.add(item.rel_path)
            size = len(item.raw_bytes) if item.raw_bytes is not None else len(item.content.encode())
            toks = estimate_tokens(item.content, DEFAULT_TOKEN_COEFFICIENT) if item.content else max(1, int(size / DEFAULT_TOKEN_COEFFICIENT))
            meta.append(AttachedFileMeta(item.rel_path, size, toks, item.rel_path in bins, item.rel_path in inc))
        return tuple(meta)

    def _fail_and_log(
        self, *, run_id: str, round_number: int, started: float, prompt_text: str,
        error_code: str, error_message: str, attached_files: tuple[AttachedFileMeta, ...] = (),
    ) -> Result[PackResult]:
        log_ai_interaction(
            self.interaction_repo, phase=AiInteractionPhase.PROMPT_BUILD, run_id=run_id,
            round_number=round_number, status=AiInteractionStatus.FAILED,
            duration_ms=(time.perf_counter() - started) * 1000.0, prompt_text=prompt_text,
            attached_files=attached_files, error_code=error_code, error_message=error_message, logger=_LOG,
        )
        return Result.fail(error_message, error_code)

    def save_screenshot(self, filename: str, data: bytes) -> Result[Path]:
        return self.fs_repo.save_screenshot(filename, data)

    def list_screenshots(self) -> Result[tuple[Path, ...]]:
        return self.fs_repo.list_screenshots()

    def delete_screenshot(self, filename: str) -> Result[bool]:
        return self.fs_repo.delete_screenshot(filename)

    def clear_screenshots(self) -> Result[int]:
        listed = self.fs_repo.list_screenshots()
        if listed.is_fail:
            return Result.fail(listed.error or "Chyba načítania screenshotov.", listed.error_code or "IO_ERROR")
        return Result.ok(sum(1 for p in listed.unwrap() if self.fs_repo.delete_screenshot(p.name).unwrap_or(False)))

    def _prepare_wip_state(
        self,
        user_prompt: str = "",
        selected_files: Sequence[str] = (),
        *,
        auto_track: bool = False,
    ) -> Result[tuple[WipEngineState, str, bool]]:
        if self.wip_state_repo is None:
            return Result.ok((WipEngineState(), "", True))
        existed = self.wip_state_repo.state_path.is_file()
        loaded = self.wip_state_repo.load_state() if existed else Result.ok(WipEngineState())
        if loaded.is_fail:
            return Result.fail(loaded.error or "Chyba čítania wip_state.json", loaded.error_code or "WIP_STATE_ERROR")
        cur = loaded.unwrap()
        updated = replace(cur, active_session=cur.active_session.strip() or f"s-{uuid4().hex[:8]}", current_round=max(1, cur.current_round))
        if auto_track and user_prompt.strip():
            updated = ensure_active_wip_task(updated, user_prompt, selected_files)
        wip_txt = compile_wip_txt(updated)
        for save_res, err_msg in ((self.wip_state_repo.save_state(updated), "Chyba zápisu wip_state.json"), (self.wip_state_repo.save_wip_txt(wip_txt), "Chyba zápisu wip.txt")):
            if save_res.is_fail:
                return Result.fail(save_res.error or err_msg, save_res.error_code or "IO_ERROR")
        wip_empty = updated.pending_repair is None and not any(t.status != WipTaskStatus.DONE for t in updated.tasks)
        return Result.ok((updated, wip_txt, wip_empty))

    def _read_candidate(self, norm: str) -> Result[AttachmentCandidate | None]:
        if self.project_root is None:
            read_res = self.fs_repo.read_file(norm)
            return Result.ok(AttachmentCandidate(rel_path=norm, content=read_res.unwrap()) if read_res.is_ok else None)
        target = self.project_root / norm
        try:
            return Result.ok(AttachmentCandidate(rel_path=norm, raw_bytes=target.read_bytes()) if target.is_file() else None)
        except OSError as exc:
            return Result.fail(f"Chyba čítania súboru {norm}: {exc}", "IO_ERROR")

    def _collect_candidates(self, rel_paths: Sequence[str]) -> Result[tuple[AttachmentCandidate, ...]]:
        items, seen = [], set()
        for raw_rel in rel_paths:
            valid = _validate_safe_rel_path(self.project_root, raw_rel)
            if valid.is_fail:
                return Result.fail(valid.error or "Neplatná relatívna cesta.", valid.error_code or "INVALID_PATH")
            norm = valid.unwrap()
            if not norm or norm in seen:
                continue
            seen.add(norm)
            res = self._read_candidate(norm)
            if res.is_fail:
                return Result.fail(res.error or "Chyba čítania súboru.", res.error_code or "IO_ERROR")
            if (cand := res.unwrap()) is not None:
                items.append(cand)
        return Result.ok(tuple(items))

    def _filter_existing_binaries(self, rel_paths: Sequence[str]) -> tuple[str, ...]:
        existing: list[str] = []
        for raw in rel_paths:
            res = _validate_safe_rel_path(self.project_root, raw)
            if res.is_fail or not res.unwrap():
                continue
            norm = res.unwrap()
            if self.project_root is None or (self.project_root / norm).is_file():
                existing.append(norm)
        return tuple(existing)

    def _scan_maintenance_candidates(self, blacklist_patterns: Sequence[str] = ()) -> tuple[AttachmentCandidate, ...]:
        if self.project_root is None or not self.project_root.is_dir():
            return ()
        items: list[AttachmentCandidate] = []
        for path in sorted(self.project_root.rglob("*")):
            suffix = path.suffix.lower()
            if not path.is_file() or suffix not in _MAINTENANCE_EXTS or suffix in BINARY_FILE_EXTENSIONS:
                continue
            parts = path.relative_to(self.project_root).parts
            if any(part in _MAINTENANCE_SKIP_DIRS for part in parts):
                continue
            rel = normalize_slashes("/".join(parts))
            if blacklist_patterns and _is_blacklisted_rel(rel, blacklist_patterns):
                continue
            items.append(AttachmentCandidate(rel_path=rel, raw_bytes=path.read_bytes()))
            if len(items) >= _MAINTENANCE_SCAN_LIMIT:
                break
        return tuple(items)

    def _resolve_prompt_and_files(
        self, user_prompt: str, selected_files: Sequence[str] | None, state: WipEngineState, wip_empty: bool
    ) -> tuple[str, tuple[str, ...], bool]:
        runtime_errors = tuple(self.error_log_repo.load_entries().unwrap()) if (self.error_log_repo and self.error_log_repo.load_entries().is_ok) else ()
        clean_prompt, is_repair = user_prompt.strip(), state.pending_repair is not None or bool(runtime_errors)
        if state.pending_repair is not None:
            rp = build_priority_repair_prompt(state.pending_repair)
            clean_prompt = rp if not clean_prompt else f"{rp}\n\n---\nPôvodná požiadavka (riešiť až po oprave):\n{clean_prompt}"
            priority_sel = select_repair_files(state.pending_repair, selected_files or ())
        else:
            if not clean_prompt and not runtime_errors:
                clean_prompt = MAINTENANCE_PROMPT if wip_empty else AUTO_WIP_PROMPT
            priority_sel = tuple(selected_files or ())
        if runtime_errors:
            rt = _format_runtime_errors_prompt(runtime_errors)
            clean_prompt = rt if not clean_prompt else f"{rt}\n\n---\n{clean_prompt}"
        return clean_prompt, priority_sel, is_repair

    def _persist_and_log(
        self, budgeted: BudgetedPromptResult, all_cands: tuple[AttachmentCandidate, ...],
        shots: tuple[Path, ...], state: WipEngineState, clean_prompt: str, is_repair: bool, started: float,
    ) -> Result[PackResult]:
        part_texts = [part.content for part in budgeted.parts]
        write_res = self.fs_repo.write_prompt_pack(part_texts)
        attached_meta = self._build_attached_meta(all_cands, budgeted)
        if write_res.is_fail:
            return self._fail_and_log(
                run_id=state.active_session, round_number=state.current_round, started=started,
                prompt_text=clean_prompt, attached_files=attached_meta,
                error_code=write_res.error_code or "IO_ERROR", error_message=write_res.error or "Zápis promptov zlyhal.",
            )
        txt_res = self.fs_repo.write_file(PROMPT_FILE_PATH, "\n\n".join(part_texts))
        if state.pending_need_files and self.wip_state_repo is not None:
            self.wip_state_repo.save_state(replace(state, pending_need_files=()))
        log_ai_interaction(
            self.interaction_repo, phase=AiInteractionPhase.PROMPT_BUILD, run_id=state.active_session,
            round_number=state.current_round, status=AiInteractionStatus.OK,
            duration_ms=(time.perf_counter() - started) * 1000.0, prompt_text=clean_prompt,
            attached_files=attached_meta,
            result_summary=f"Zostavený balík: {len(budgeted.parts)} častí, {len(budgeted.included_files)} súborov.",
            logger=_LOG,
        )
        return Result.ok(PackResult(
            bundle=budgeted, written_paths=write_res.unwrap(), selected_files=budgeted.included_files,
            screenshot_paths=shots, prompt_txt_path=txt_res.unwrap() if txt_res.is_ok else None,
            attached_binary_files=self._filter_existing_binaries(budgeted.attached_binary_files),
            dropped_files=budgeted.dropped_files, warnings=budgeted.warnings,
            round_number=state.current_round, is_repair=is_repair, wip_state=state,
        ))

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
        # FUNCTION-EXCEPTION: pack_orchestrator
        _ = (audit_mode, include_overview)
        started = time.perf_counter()
        cfg_res = self.config_repo.load_config()
        if cfg_res.is_fail:
            return self._fail_and_log(run_id="", round_number=0, started=started, prompt_text=user_prompt.strip(), error_code=cfg_res.error_code or "CONFIG_ERROR", error_message=cfg_res.error or "Chyba konfigurácie.")
        wip_res = self._prepare_wip_state(user_prompt, selected_files or (), auto_track=is_manual_round)
        if wip_res.is_fail:
            return self._fail_and_log(run_id="", round_number=0, started=started, prompt_text=user_prompt.strip(), error_code=wip_res.error_code or "WIP_STATE_ERROR", error_message=wip_res.error or "Chyba WIP stavu.")
        profile = cfg_res.unwrap().profile
        global_cfg = self.global_config_repo.load().unwrap_or(GlobalConfig()) if self.global_config_repo else GlobalConfig()
        state, wip_txt, wip_empty = wip_res.unwrap()
        clean_prompt, prio_sel, is_repair = self._resolve_prompt_and_files(user_prompt, selected_files, state, wip_empty)
        shots = tuple(screenshot_paths) if screenshot_paths is not None else self.list_screenshots().unwrap_or(())
        merged_need = tuple(dict.fromkeys((*state.pending_need_files, *(need_files or ()))))
        m_res, w_res, n_res = self._collect_candidates(prio_sel), self._collect_candidates(_wip_priority_paths(state)), self._collect_candidates(merged_need)
        for bad in (m_res, w_res, n_res):
            if bad.is_fail:
                return self._fail_and_log(run_id=state.active_session, round_number=state.current_round, started=started, prompt_text=clean_prompt, error_code=bad.error_code or "INVALID_PATH", error_message=bad.error or "Neplatná cesta prílohy.")
        eff_bl = resolve_effective_blacklist(global_cfg, profile.overrides)
        proj_bl = (*eff_bl, *(f"{d}/" for d in profile.blacklist.dirs), *profile.blacklist.files, *(f"*{e}" for e in profile.blacklist.normalized_extensions()))
        maint = self._scan_maintenance_candidates(proj_bl) if (is_manual_round and wip_empty) else ()
        py_ver, stack = profile.python_version, profile.platform.value
        # Šetrí ~12k tokenov: pri opravnom alebo need_files kole sa mapa neposiela znova, keď sú priložené cieľové súbory.
        skip_map = (is_repair or bool(merged_need)) and bool(m_res.unwrap() or w_res.unwrap() or n_res.unwrap())
        map_text = "(Project map omitted in repair/follow-up round to save tokens.)" if skip_map else self.map_repo.load_map().unwrap_or("")
        budget_res = build_budgeted_prompt(ContextBudgetInput(
            user_request=clean_prompt,
            global_manifest=apply_rules_placeholders(global_cfg.global_manifest, py_ver, stack),
            global_sections=_render_sections(global_cfg.global_sections, py_ver, stack),
            project_manifest=apply_rules_placeholders(profile.project_manifest, py_ver, stack),
            project_sections=_render_sections(profile.project_sections, py_ver, stack),
            wip_text=wip_txt, map_text=map_text,
            manual_files=m_res.unwrap(), wip_priority_files=w_res.unwrap(), need_files=n_res.unwrap(),
            maintenance_candidates=maint, screenshot_paths=tuple(p.name for p in shots),
            is_manual_round=is_manual_round, wip_is_empty=wip_empty,
            limits=BudgetLimits(PROMPT_TARGET_TOKENS, PROMPT_HARD_MAX_TOKENS, PROMPT_BUNDLE_MAX_TOKENS, WIP_MAX_TOKENS, PROMPT_MAX_ATTACHMENTS, DEFAULT_TOKEN_COEFFICIENT),
        ))
        if budget_res.is_fail:
            return self._fail_and_log(run_id=state.active_session, round_number=state.current_round, started=started, prompt_text=clean_prompt, error_code=budget_res.error_code or "BUDGET_ERROR", error_message=budget_res.error or "Zostavenie balíka zlyhalo.")
        return self._persist_and_log(budget_res.unwrap(), (*m_res.unwrap(), *w_res.unwrap(), *n_res.unwrap(), *maint), shots, state, clean_prompt, is_repair, started)

    def estimate_file_tokens(self, rel_paths: Sequence[str]) -> dict[str, int]:
        estimates: dict[str, int] = {}
        for raw_rel in rel_paths:
            norm = normalize_slashes(raw_rel)
            if Path(norm).suffix.lower() in BINARY_FILE_EXTENSIONS:
                continue
            stat_sig: tuple[int, int] | None = None
            if self.project_root is not None:
                target = self.project_root / norm
                if not target.is_file():
                    continue
                st = target.stat()
                stat_sig = (st.st_mtime_ns, st.st_size)
                cached = self._token_cache.get(norm)
                if cached is not None and (cached[0], cached[1]) == stat_sig:
                    estimates[norm] = cached[2]
                    continue
            read_res = self.fs_repo.read_file(norm)
            if read_res.is_fail:
                continue
            tokens = estimate_tokens(read_res.unwrap(), DEFAULT_TOKEN_COEFFICIENT)
            estimates[norm] = tokens
            if stat_sig is not None:
                self._token_cache[norm] = (stat_sig[0], stat_sig[1], tokens)
        return estimates

    def _estimate_base_context_tokens(self) -> int:
        base = format_system_contract_en()
        total = estimate_tokens(base, DEFAULT_TOKEN_COEFFICIENT)
        global_cfg = self.global_config_repo.load().unwrap_or(GlobalConfig()) if self.global_config_repo else GlobalConfig()
        total += estimate_tokens(global_cfg.global_manifest, DEFAULT_TOKEN_COEFFICIENT)
        total += sum(estimate_tokens(s, DEFAULT_TOKEN_COEFFICIENT) for s in format_enabled_sections(global_cfg.global_sections))
        cfg_res = self.config_repo.load_config()
        if cfg_res.is_ok:
            prof = cfg_res.unwrap().profile
            total += estimate_tokens(prof.project_manifest, DEFAULT_TOKEN_COEFFICIENT)
            total += sum(estimate_tokens(s, DEFAULT_TOKEN_COEFFICIENT) for s in format_enabled_sections(prof.project_sections))
        total += estimate_tokens(self.map_repo.load_map().unwrap_or(""), DEFAULT_TOKEN_COEFFICIENT)
        if self.wip_state_repo is not None and self.wip_state_repo.state_path.is_file():
            w_res = self.wip_state_repo.load_state()
            if w_res.is_ok:
                total += estimate_tokens(compile_wip_txt(w_res.unwrap()), DEFAULT_TOKEN_COEFFICIENT)
        return total

    def estimate_budget(self, header_text: str, selected_files: Sequence[str]) -> BudgetEstimate:
        used = (
            self._estimate_base_context_tokens()
            + estimate_tokens(header_text, DEFAULT_TOKEN_COEFFICIENT)
            + sum(self.estimate_file_tokens(selected_files).values())
        )
        return BudgetEstimate(used_tokens=used, max_tokens=PROMPT_BUNDLE_MAX_TOKENS)
