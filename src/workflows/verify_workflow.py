from __future__ import annotations
#FP: [V3|wf:C] | Orchestrátor spustenia testov a lintu, aktualizácie WipEngineState a regenerácie map.txt.
#FD: id=wf.verify | triggers=verify,verify_all_streaming | inputs=test_targets,cancel_token | outputs=Result[VerifyResult]

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from src.domain.enums import AiInteractionPhase, AiInteractionStatus, WipTaskStatus
from src.domain.models_patch import TestProgressEvent, TestResult
from src.domain.models_project import ProjectProfile
from src.domain.models_wip import VerifyReport, WipEngineState, WipEngineTask
from src.domain.result import Result
from src.repositories.ai_interaction_repo import log_ai_interaction
from src.repositories.error_log_repo import ErrorLogRepository
from src.services.project_runner import (
    ImportCheckResult,
    build_project_error_fix_prompt,
    detect_runtime_error,
    resolve_project_python,
    run_dynamic_import_check,
    run_static_import_check,
)
from src.services.prompt_renderer import build_fix_prompt_suggestion
from src.services.test_stream_runner import run_command_streaming
from src.services.wip_compiler import compile_wip_txt
from src.services.wip_state_engine import apply_verify_report_to_engine, build_verify_report
from src.utils.path_utils import normalize_slashes, validate_relative_path, validate_test_target
from src.workflows.project_workflow import regenerate_map
from src.workflows.protocols import (
    AiInteractionRepoProtocol,
    CommandRunnerProtocol,
    ConfigRepoProtocol,
    GlobalConfigRepoProtocol,
    MapRepoProtocol,
    WipStateRepoProtocol,
)

if TYPE_CHECKING:
    from src.background.task_runner import CancelToken

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class VerifyResult:
    """Výsledok overovacieho kola testov a aktualizácie WIP stavu."""

    report: VerifyReport
    test_results: tuple[TestResult, ...]
    wip_state: WipEngineState


def build_verify_commands(profile: ProjectProfile, test_targets: Sequence[str]) -> tuple[tuple[str, ...], ...]:
    """Zostaví bezpečné argumentové príkazy bez dopĺňania používateľských príkazov AI príkazmi."""
    commands: list[tuple[str, ...]] = []
    base_test = tuple(part for part in profile.commands.test_command if part.strip())
    platform_name = profile.platform.value
    validated: list[str] = []
    for target in test_targets:
        if not target.strip():
            continue
        try:
            validated.append(validate_test_target(target, platform=platform_name))
        except ValueError as exc:
            _LOG.warning("Ignorujem neplatný testovací cieľ '%s': %s", target, exc)
    if base_test:
        if platform_name in ("python", "flutter"):
            commands.extend((*base_test, tgt) for tgt in dict.fromkeys(validated))
        commands.append(base_test)
    base_lint = tuple(part for part in profile.commands.lint_command if part.strip())
    if base_lint:
        commands.append(base_lint)
    return tuple(dict.fromkeys(commands))


@dataclass(frozen=True, slots=True)
class VerifyWorkflow:
    """Workflow pre spustenie testov, prechod WipEngineState a obnovu mapy projektu."""

    project_root: Path
    config_repo: ConfigRepoProtocol
    map_repo: MapRepoProtocol
    run_commands: CommandRunnerProtocol
    wip_state_repo: WipStateRepoProtocol | None = None
    global_config_repo: GlobalConfigRepoProtocol | None = None
    error_log_repo: ErrorLogRepository | None = None
    interaction_repo: AiInteractionRepoProtocol | None = None

    def _log_verify(
        self, status: AiInteractionStatus, started: float, round_no: int = 0,
        summary: str = "", error_code: str = "", error_message: str = "",
        metadata: tuple[tuple[str, str], ...] = (),
    ) -> None:
        log_ai_interaction(
            self.interaction_repo, phase=AiInteractionPhase.VERIFICATION, run_id="verify",
            round_number=round_no, status=status, duration_ms=(time.perf_counter() - started) * 1000.0,
            result_summary=summary, error_code=error_code, error_message=error_message,
            metadata=metadata, logger=_LOG,
        )

    def _sync_engine_state(self, report: VerifyReport, commands_configured: bool) -> Result[WipEngineState]:
        if self.wip_state_repo is None:
            return Result.ok(WipEngineState())
        loaded = self.wip_state_repo.load_state()
        if loaded.is_fail:
            if loaded.error_code in ("NOT_FOUND", "FILE_NOT_FOUND"):
                return Result.ok(WipEngineState())
            return Result.fail(loaded.error or "Chyba čítania wip_state.json.", loaded.error_code or "WIP_ERROR")
        state = loaded.unwrap()
        if not commands_configured:
            return Result.ok(state)
        next_state = apply_verify_report_to_engine(state, report, tests_configured=True)
        save_res = self.wip_state_repo.save_state(next_state)
        if save_res.is_fail:
            return Result.fail(save_res.error or "Uloženie wip_state.json zlyhalo.", "IO_ERROR")
        self.wip_state_repo.save_wip_txt(compile_wip_txt(next_state))
        return Result.ok(next_state)

    def _finalize(
        self, profile: ProjectProfile, report: VerifyReport, results: tuple[TestResult, ...],
        commands: tuple[tuple[str, ...], ...], pending_hashes: tuple[str, ...],
        started: float, mode: str, cancelled: bool = False,
    ) -> Result[VerifyResult]:
        if report.passed and commands and self.error_log_repo is not None and pending_hashes:
            self.error_log_repo.clear_resolved_hashes(pending_hashes)
        sync_res = self._sync_engine_state(report, commands_configured=bool(commands))
        if sync_res.is_fail:
            err, code = sync_res.error or "Aktualizácia WIP zlyhala.", sync_res.error_code or "WIP_ERROR"
            self._log_verify(AiInteractionStatus.FAILED, started, error_code=code, error_message=err, metadata=(("mode", mode),))
            return Result.fail(err, code)
        next_state = sync_res.unwrap()
        regenerate_map(self.project_root, self.config_repo, self.map_repo, profile=profile, global_config_repo=self.global_config_repo)
        status = AiInteractionStatus.CANCELLED if cancelled else (AiInteractionStatus.OK if report.passed else AiInteractionStatus.FAILED)
        self._log_verify(
            status, started, round_no=next_state.current_round,
            summary=f"mode={mode}; commands={len(commands)}; passed={report.passed}; exit={report.exit_code}",
            error_code="CANCELLED" if cancelled else ("" if report.passed else "VERIFY_FAILED"),
            error_message="" if (report.passed and not cancelled) else (report.error_output[:500] or "Verifikácia zlyhala."),
            metadata=(("mode", mode), ("commands", str(len(commands))), ("passed", str(report.passed).lower())),
        )
        return Result.ok(VerifyResult(report=report, test_results=results, wip_state=next_state))

    def _run_verify(
        self, test_targets: Sequence[str], mode: str,
        on_progress: Callable[[TestProgressEvent], None] | None = None,
        cancel_token: CancelToken | None = None,
    ) -> Result[VerifyResult]:
        started = time.perf_counter()
        prof_res = self.config_repo.load_profile()
        if prof_res.is_fail:
            err, code = prof_res.error or "Chýba profil projektu.", prof_res.error_code or "CONFIG_ERROR"
            self._log_verify(AiInteractionStatus.FAILED, started, error_code=code, error_message=err, metadata=(("mode", mode),))
            return Result.fail(err, code)
        profile = prof_res.unwrap()
        pending_hashes = self.error_log_repo.snapshot_hashes() if self.error_log_repo is not None else ()
        commands = build_verify_commands(profile, test_targets)
        if not commands:
            report = VerifyReport(exit_code=1, command="", error_output="Žiadne testy neboli nakonfigurované ani spustené.")
            results: tuple[TestResult, ...] = ()
        elif mode == "streaming":
            items: list[TestResult] = []
            for cmd in commands:
                res = run_command_streaming(cmd, cwd=self.project_root, timeout_sec=profile.commands.timeout_sec, cancel_token=cancel_token, on_progress=on_progress)
                if res.is_fail:
                    items.append(TestResult(command=" ".join(cmd), passed=False, exit_code=1, stderr=res.error or "Spustenie testov zlyhalo."))
                    break
                items.append(res.unwrap())
            results, report = tuple(items), build_verify_report(items)
        else:
            cmd_res = self.run_commands(commands, cwd=self.project_root, timeout_sec=profile.commands.timeout_sec)
            if cmd_res.is_ok:
                results = cmd_res.unwrap()
                report = build_verify_report(results) if results else VerifyReport(exit_code=1, error_output="Zoznam spustených testov je prázdny.")
            else:
                err = cmd_res.error or "Spustenie overovacieho príkazu zlyhalo."
                disp = " && ".join(" ".join(c) for c in commands)
                results, report = (TestResult(command=disp, passed=False, exit_code=1, stderr=err),), VerifyReport(exit_code=1, command=disp, error_output=err)
        cancelled = cancel_token is not None and cancel_token.is_cancelled
        return self._finalize(profile, report, results, commands, pending_hashes, started, mode, cancelled)

    def verify(self, test_targets: Sequence[str] = ()) -> Result[VerifyResult]:
        return self._run_verify(test_targets, "standard")

    def verify_all_streaming(
        self,
        on_progress: Callable[[TestProgressEvent], None] | None = None,
        cancel_token: CancelToken | None = None,
    ) -> Result[VerifyResult]:
        return self._run_verify((), "streaming", on_progress=on_progress, cancel_token=cancel_token)

    def collect_failed_files(
        self, test_targets: Sequence[str], wip_tasks: Sequence[WipEngineTask], failed_tests: Sequence[str]
    ) -> tuple[str, ...]:
        candidates = [
            *test_targets,
            *(p for t in wip_tasks if t.status == WipTaskStatus.TEST_FAILED for p in t.files),
            *(item.split("::", 1)[0].strip() for item in failed_tests if item.strip()),
        ]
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
        self, wip_tasks: Sequence[WipEngineTask], verify_result: VerifyResult | None, fallback_output: str = ""
    ) -> str:
        last_test: TestResult | None = None
        if verify_result is not None and not verify_result.report.passed:
            rep = verify_result.report
            cmd = rep.command or (verify_result.test_results[0].command if verify_result.test_results else "verify")
            last_test = TestResult(command=cmd, passed=False, exit_code=rep.exit_code, stderr=rep.error_output or fallback_output.strip(), failed_tests=rep.failed_tests)
        elif fallback_output.strip():
            last_test = TestResult(command="verify", passed=False, exit_code=1, stderr=fallback_output.strip())
        return build_fix_prompt_suggestion(wip_tasks=wip_tasks, last_test_result=last_test)

    def run_preflight_checks(self) -> Result[ImportCheckResult]:
        """Spustí statickú AST a dynamickú headless kontrolu importov pred spustením src/main.py."""
        static_res = run_static_import_check(self.project_root)
        if not static_res.passed:
            return Result.ok(static_res)
        return Result.ok(run_dynamic_import_check(self.project_root))

    def resolve_project_python(self) -> str:
        return resolve_project_python(self.project_root)

    def detect_run_error(self, output: str, exit_code: int) -> tuple[bool, str]:
        return detect_runtime_error(output, exit_code)

    def build_run_error_fix_prompt(self, stage: str, error_output: str, affected_files: Sequence[str] = ()) -> str:
        return build_project_error_fix_prompt(stage, error_output, affected_files)
