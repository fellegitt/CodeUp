from __future__ import annotations
#FP: [V3|wf:C] | Orchestrátor spustenia testov a lintu, aktualizácie WIP/RoundStats a regenerácie map.txt.
#FD: id=wf.verify | triggers=verify | inputs=test_targets | outputs=Result[VerifyResult]

import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from src.domain.enums import WipStatus, WipTaskStatus
from src.domain.models_patch import TestResult
from src.domain.models_project import ProjectProfile
from src.domain.models_wip import RoundStats, VerifyReport, WipState, WipTask
from src.domain.result import Result
from src.services.prompt_renderer import build_fix_prompt_suggestion
from src.services.repair_planner import plan_pending_repair
from src.services.wip_compiler import compile_wip_txt
from src.services.wip_state_engine import (
    apply_verify_report,
    build_verify_report,
    compute_round_stats,
)
from src.utils.path_utils import validate_test_target
from src.workflows.project_workflow import regenerate_map
from src.workflows.protocols import (
    CommandRunnerProtocol,
    ConfigRepoProtocol,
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

    def verify(self, test_targets: Sequence[str] = ()) -> Result[VerifyResult]:
        """Spustí cielené aj povinné príkazy, aktualizuje WIP/RoundStats a zregeneruje mapu."""
        prof_res = self.config_repo.load_profile()
        if prof_res.is_fail:
            return Result.fail(prof_res.error or "Chýba profil projektu.", prof_res.error_code or "CONFIG_ERROR")
        profile = prof_res.unwrap()
        commands = _build_verify_commands(profile, test_targets)
        results, report = self._execute_verify_commands(commands, profile.commands.timeout_sec)
        wip_res = self._update_wip_state(report)
        if wip_res.is_fail:
            return Result.fail(wip_res.error or "Aktualizácia WIP zlyhala.", wip_res.error_code or "WIP_ERROR")
        next_repo, round_stats = wip_res.unwrap()
        sync_res = self._sync_engine_state(report, commands_configured=bool(commands))
        if sync_res.is_fail:
            _LOG.warning("Synchronizácia wip_state.json po testoch zlyhala: %s", sync_res.error)
        self._regenerate_map(profile)
        return Result.ok(VerifyResult(report=report, test_results=results, round_stats=round_stats, wip_state=next_repo))

    def _sync_engine_state(self, report: VerifyReport, commands_configured: bool) -> Result[None]:
        if self.wip_state_repo is None or not commands_configured:
            return Result.ok(None)
        loaded = self.wip_state_repo.load_state()
        if loaded.is_fail:
            if loaded.error_code in ("NOT_FOUND", "FILE_NOT_FOUND"):
                return Result.ok(None)
            return Result.fail(loaded.error or "Chyba čítania wip_state.json.", loaded.error_code or "WIP_ERROR")
        state = loaded.unwrap()
        if report.passed:
            updated_tasks = tuple(
                replace(task, status=WipTaskStatus.DONE)
                if task.status in (WipTaskStatus.AWAITING_TEST, WipTaskStatus.TEST_FAILED)
                else task
                for task in state.tasks
            )
            next_state = replace(state, tasks=updated_tasks, pending_repair=None)
        else:
            updated_tasks = tuple(
                replace(task, status=WipTaskStatus.TEST_FAILED)
                if task.status == WipTaskStatus.AWAITING_TEST
                else task
                for task in state.tasks
            )
            affected = tuple(
                dict.fromkeys(
                    item.split("::", 1)[0].strip().replace("\\", "/")
                    for item in report.failed_tests
                    if item.strip()
                )
            )
            repair = plan_pending_repair(
                error_code="TEST_FAILED",
                error_message=report.error_output or "Overovacie testy zlyhali.",
                affected_files=affected,
                previous_repair=state.pending_repair,
            )
            next_state = replace(state, tasks=updated_tasks, pending_repair=repair)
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
        files: list[str] = list(test_targets)
        for task in wip_tasks:
            if task.status == WipStatus.TEST_FAILED:
                files.extend(task.files)
        for item in failed_tests:
            candidate = item.split("::", 1)[0].strip().replace("\\", "/")
            if candidate:
                files.append(candidate)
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
        )
