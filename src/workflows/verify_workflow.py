from __future__ import annotations
#FP: [V3|wf:C] | Orchestrátor spustenia testov a lintu, aktualizácie WIP/RoundStats a regenerácie map.txt.
#FD: id=wf.verify | triggers=verify | inputs=test_targets | outputs=Result[VerifyResult]

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from src.domain.enums import WipStatus
from src.domain.models_patch import TestProgressEvent, TestResult
from src.services.test_stream_runner import run_command_streaming

if TYPE_CHECKING:
    from src.background.task_runner import CancelToken
from src.domain.models_project import ProjectProfile
from src.domain.models_wip import RoundStats, VerifyReport, WipState, WipTask
from src.domain.result import Result
from src.repositories.ai_interaction_repo import (
    AiInteractionPhase,
    AiInteractionRecord,
    AiInteractionStatus,
    utc_now_iso,
)
from src.repositories.error_log_repo import ErrorLogRepository
from src.services.prompt_renderer import build_fix_prompt_suggestion
from src.services.wip_compiler import compile_wip_txt
from src.services.wip_state_engine import (
    apply_verify_report,
    apply_verify_report_to_engine,
    build_verify_report,
    compute_round_stats,
)
from src.utils.path_utils import normalize_slashes, validate_relative_path, validate_test_target
from src.workflows.project_workflow import regenerate_map
from src.workflows.protocols import (
    AiInteractionRepoProtocol,
    CommandRunnerProtocol,
    ConfigRepoProtocol,
    GlobalConfigRepoProtocol,
    MapRepoProtocol,
    WipRepoProtocol,
    WipStateRepoProtocol,
)

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class VerifyResult:
    """Výsledok overovacieho kola testov a aktualizácie WIP stavu."""

    report: VerifyReport
    test_results: tuple[TestResult, ...]
    round_stats: RoundStats
    wip_state: WipState


def build_verify_commands(profile: ProjectProfile, test_targets: Sequence[str]) -> tuple[tuple[str, ...], ...]:
    """Zostaví bezpečné argumentové príkazy podľa kap. 5.7 bez dopĺňania používateľských príkazov AI príkazmi."""
    commands: list[tuple[str, ...]] = []
    base_test_cmd = tuple(part for part in profile.commands.test_command if part.strip())
    platform_name = profile.platform.value
    validated_targets: list[str] = []
    for target in test_targets:
        if not target.strip():
            continue
        try:
            validated_targets.append(validate_test_target(target, platform=platform_name))
        except ValueError as exc:
            _LOG.warning("Ignorujem neplatný testovací cieľ z AI delty '%s': %s", target, exc)
    if base_test_cmd:
        for safe_target in dict.fromkeys(validated_targets):
            if platform_name in ("python", "flutter"):
                commands.append((*base_test_cmd, safe_target))
        commands.append(base_test_cmd)
    base_lint_cmd = tuple(part for part in profile.commands.lint_command if part.strip())
    if base_lint_cmd:
        commands.append(base_lint_cmd)
    return tuple(dict.fromkeys(commands))


def _build_verify_commands(profile: ProjectProfile, test_targets: Sequence[str]) -> tuple[tuple[str, ...], ...]:
    return build_verify_commands(profile, test_targets)


@dataclass(frozen=True, slots=True)
class VerifyWorkflow:
    """Workflow pre spustenie testov, prechod WIP stavov a obnovu mapy projektu."""

    project_root: Path
    config_repo: ConfigRepoProtocol
    map_repo: MapRepoProtocol
    wip_repo: WipRepoProtocol
    run_commands: CommandRunnerProtocol
    wip_state_repo: WipStateRepoProtocol | None = None
    global_config_repo: GlobalConfigRepoProtocol | None = None
    error_log_repo: ErrorLogRepository | None = None
    interaction_repo: AiInteractionRepoProtocol | None = None

    def _log_verification(
        self,
        *,
        status: AiInteractionStatus,
        duration_ms: float,
        round_number: int = 0,
        result_summary: str = "",
        error_code: str = "",
        error_message: str = "",
        metadata: tuple[tuple[str, str], ...] = (),
    ) -> None:
        if self.interaction_repo is None:
            return
        record = AiInteractionRecord(
            phase=AiInteractionPhase.VERIFICATION,
            timestamp=utc_now_iso(),
            run_id="verify",
            round_number=round_number,
            status=status,
            duration_ms=round(duration_ms, 2),
            result_summary=result_summary,
            error_code=error_code,
            error_message=error_message,
            metadata=metadata,
        )
        res = self.interaction_repo.append_record(record)
        if res.is_fail:
            _LOG.warning("Zápis VERIFICATION záznamu zlyhal: %s", res.error)

    def _finalize_verify(
        self,
        *,
        profile: ProjectProfile,
        report: VerifyReport,
        results: tuple[TestResult, ...],
        commands: tuple[tuple[str, ...], ...],
        pending_hashes: tuple[str, ...],
        started: float,
        mode: str,
        cancelled: bool = False,
    ) -> Result[VerifyResult]:
        if report.passed and bool(commands) and self.error_log_repo is not None and pending_hashes:
            self.error_log_repo.clear_resolved_hashes(pending_hashes)
        wip_res = self._update_wip_state(report)
        if wip_res.is_fail:
            err_msg = wip_res.error or "Aktualizácia WIP zlyhala."
            err_code = wip_res.error_code or "WIP_ERROR"
            self._log_verification(
                status=AiInteractionStatus.FAILED,
                duration_ms=(time.perf_counter() - started) * 1000.0,
                error_code=err_code,
                error_message=err_msg,
                metadata=(("mode", mode),),
            )
            return Result.fail(err_msg, err_code)
        next_repo, round_stats = wip_res.unwrap()
        sync_res = self._sync_engine_state(report, commands_configured=bool(commands))
        if sync_res.is_fail:
            _LOG.warning("Synchronizácia wip_state.json po testoch zlyhala: %s", sync_res.error)
        self._regenerate_map(profile)
        status = (
            AiInteractionStatus.CANCELLED
            if cancelled
            else (AiInteractionStatus.OK if report.passed else AiInteractionStatus.FAILED)
        )
        err_code = "CANCELLED" if cancelled else ("" if report.passed else "VERIFY_FAILED")
        err_msg = "" if (report.passed and not cancelled) else (report.error_output[:500] or "Verifikácia zlyhala.")
        self._log_verification(
            status=status,
            duration_ms=(time.perf_counter() - started) * 1000.0,
            round_number=next_repo.round_number,
            result_summary=f"mode={mode}; commands={len(commands)}; passed={report.passed}; exit={report.exit_code}",
            error_code=err_code,
            error_message=err_msg,
            metadata=(("mode", mode), ("commands", str(len(commands))), ("passed", str(report.passed).lower())),
        )
        return Result.ok(
            VerifyResult(report=report, test_results=results, round_stats=round_stats, wip_state=next_repo)
        )

    def verify_all_streaming(
        self,
        on_progress: Callable[[TestProgressEvent], None] | None = None,
        cancel_token: CancelToken | None = None,
    ) -> Result[VerifyResult]:
        """Spustí všetky testy projektu so živým hlásením priebehu do TestRunnerDialog."""
        started = time.perf_counter()
        prof_res = self.config_repo.load_profile()
        if prof_res.is_fail:
            err_msg = prof_res.error or "Chýba profil projektu."
            err_code = prof_res.error_code or "CONFIG_ERROR"
            self._log_verification(
                status=AiInteractionStatus.FAILED,
                duration_ms=(time.perf_counter() - started) * 1000.0,
                error_code=err_code,
                error_message=err_msg,
                metadata=(("mode", "streaming"),),
            )
            return Result.fail(err_msg, err_code)
        pending_hashes = (
            self.error_log_repo.snapshot_hashes() if self.error_log_repo is not None else ()
        )
        profile = prof_res.unwrap()
        commands = _build_verify_commands(profile, ())
        results_list: list[TestResult] = []
        if not commands:
            msg = "Žiadne testy neboli nakonfigurované ani spustené."
            report = VerifyReport(exit_code=1, command="", error_output=msg)
        else:
            for cmd in commands:
                res = run_command_streaming(
                    cmd,
                    cwd=self.project_root,
                    timeout_sec=profile.commands.timeout_sec,
                    cancel_token=cancel_token,
                    on_progress=on_progress,
                )
                if res.is_fail:
                    err = res.error or "Spustenie testov zlyhalo."
                    failed = TestResult(command=" ".join(cmd), passed=False, exit_code=1, stderr=err)
                    results_list.append(failed)
                    break
                results_list.append(res.unwrap())
            report = build_verify_report(tuple(results_list))
        cancelled = cancel_token is not None and cancel_token.is_cancelled
        return self._finalize_verify(
            profile=profile,
            report=report,
            results=tuple(results_list),
            commands=commands,
            pending_hashes=pending_hashes,
            started=started,
            mode="streaming",
            cancelled=cancelled,
        )

    def verify(self, test_targets: Sequence[str] = ()) -> Result[VerifyResult]:
        """Spustí cielené aj povinné príkazy, aktualizuje WIP/RoundStats a zregeneruje mapu."""
        started = time.perf_counter()
        prof_res = self.config_repo.load_profile()
        if prof_res.is_fail:
            err_msg = prof_res.error or "Chýba profil projektu."
            err_code = prof_res.error_code or "CONFIG_ERROR"
            self._log_verification(
                status=AiInteractionStatus.FAILED,
                duration_ms=(time.perf_counter() - started) * 1000.0,
                error_code=err_code,
                error_message=err_msg,
                metadata=(("mode", "standard"),),
            )
            return Result.fail(err_msg, err_code)
        pending_hashes = (
            self.error_log_repo.snapshot_hashes() if self.error_log_repo is not None else ()
        )
        profile = prof_res.unwrap()
        commands = _build_verify_commands(profile, test_targets)
        results, report = self._execute_verify_commands(commands, profile.commands.timeout_sec)
        return self._finalize_verify(
            profile=profile,
            report=report,
            results=results,
            commands=commands,
            pending_hashes=pending_hashes,
            started=started,
            mode="standard",
        )

    def _sync_engine_state(self, report: VerifyReport, commands_configured: bool) -> Result[None]:
        if self.wip_state_repo is None or not commands_configured:
            return Result.ok(None)
        loaded = self.wip_state_repo.load_state()
        if loaded.is_fail:
            if loaded.error_code in ("NOT_FOUND", "FILE_NOT_FOUND"):
                return Result.ok(None)
            return Result.fail(loaded.error or "Chyba čítania wip_state.json.", loaded.error_code or "WIP_ERROR")
        state = loaded.unwrap()
        next_state = apply_verify_report_to_engine(state, report, tests_configured=commands_configured)
        save_res = self.wip_state_repo.save_state(next_state)
        if save_res.is_fail:
            return Result.fail(save_res.error or "Uloženie wip_state.json zlyhalo.", "IO_ERROR")
        txt_res = self.wip_state_repo.save_wip_txt(compile_wip_txt(next_state))
        if txt_res.is_fail:
            return Result.fail(txt_res.error or "Uloženie wip.txt zlyhalo.", "IO_ERROR")
        return Result.ok(None)

    def _execute_verify_commands(
        self,
        commands: tuple[tuple[str, ...], ...],
        timeout_sec: int,
    ) -> tuple[tuple[TestResult, ...], VerifyReport]:
        if not commands:
            msg = "Žiadne testy neboli nakonfigurované ani spustené."
            return (), VerifyReport(exit_code=1, command="", error_output=msg)
        cmd_res = self.run_commands(commands, cwd=self.project_root, timeout_sec=timeout_sec)
        if cmd_res.is_ok:
            results = cmd_res.unwrap()
            if not results:
                msg = "Zoznam spustených testov je prázdny."
                return (), VerifyReport(exit_code=1, command="", error_output=msg)
            return results, build_verify_report(results)
        err_msg = cmd_res.error or "Spustenie overovacieho príkazu zlyhalo."
        display = " && ".join(" ".join(cmd) for cmd in commands)
        failed = TestResult(command=display, passed=False, exit_code=1, stderr=err_msg)
        return (failed,), VerifyReport(exit_code=1, command=failed.command, error_output=err_msg)

    def _update_wip_state(self, report: VerifyReport) -> Result[tuple[WipState, RoundStats]]:
        loaded = self.wip_repo.load()
        if loaded.is_fail and loaded.error_code not in ("NOT_FOUND", "FILE_NOT_FOUND"):
            return Result.fail(loaded.error or "Chyba čítania WIP.", loaded.error_code or "WIP_ERROR")
        prev_state = loaded.unwrap() if loaded.is_ok else WipState()
        next_state = apply_verify_report(prev_state, report)
        stats = compute_round_stats(
            prev_state,
            next_state,
            round_number=prev_state.round_number,
            duration_sec=report.duration_sec,
            succeeded=report.passed,
        )
        next_state = replace(next_state, round_stats=(*prev_state.round_stats, stats))
        save_res = self.wip_repo.save(next_state)
        if save_res.is_fail:
            return Result.fail(save_res.error or "Uloženie WIP zlyhalo.", save_res.error_code or "IO_ERROR")
        return Result.ok((next_state, stats))

    def collect_failed_files(
        self,
        test_targets: Sequence[str],
        wip_tasks: Sequence[WipTask],
        failed_tests: Sequence[str],
    ) -> tuple[str, ...]:
        """Zozbiera unikátne relatívne cesty zlyhaných testov a test_failed WIP úloh."""
        candidates: list[str] = list(test_targets)
        for task in wip_tasks:
            if task.status == WipStatus.TEST_FAILED:
                candidates.extend(task.files)
        for item in failed_tests:
            candidate = item.split("::", 1)[0].strip()
            if candidate:
                candidates.append(candidate)
        files: list[str] = []
        for raw in candidates:
            cleaned = raw.strip()
            if not cleaned:
                continue
            try:
                files.append(validate_relative_path(normalize_slashes(cleaned)))
            except ValueError:
                try:
                    rel = Path(cleaned).resolve().relative_to(self.project_root.resolve())
                    files.append(validate_relative_path(normalize_slashes(str(rel))))
                except (ValueError, OSError):
                    continue
        return tuple(dict.fromkeys(files))

    def build_fix_prompt(
        self,
        wip_tasks: Sequence[WipTask],
        verify_result: VerifyResult | None,
        fallback_output: str = "",
    ) -> str:
        """Zostaví návrh Fix promptu delegovaním na jediný zdroj v prompt_renderer."""
        last_test: TestResult | None = None
        if verify_result is not None and not verify_result.report.passed:
            rep = verify_result.report
            cmd = rep.command or (verify_result.test_results[0].command if verify_result.test_results else "verify")
            last_test = TestResult(
                command=cmd,
                passed=False,
                exit_code=rep.exit_code,
                stderr=rep.error_output or fallback_output.strip(),
                failed_tests=rep.failed_tests,
            )
        elif fallback_output.strip():
            last_test = TestResult(command="verify", passed=False, exit_code=1, stderr=fallback_output.strip())
        return build_fix_prompt_suggestion(wip_tasks=wip_tasks, last_test_result=last_test)

    def _regenerate_map(self, profile: ProjectProfile) -> None:
        regenerate_map(
            project_root=self.project_root,
            config_repo=self.config_repo,
            map_repo=self.map_repo,
            profile=profile,
            global_config_repo=self.global_config_repo,
        )
