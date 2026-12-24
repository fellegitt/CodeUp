from __future__ import annotations
#FP: [V3|wf:C] | Orchestrátor spustenia testov a lintu, aktualizácie WIP/RoundStats a regenerácie map.txt/OVERVIEW.
#FD: id=wf.verify | triggers=verify | inputs=test_targets | outputs=Result[VerifyResult]

from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from src.domain.enums import WipStatus
from src.domain.models_patch import TestResult
from src.domain.models_project import ProjectProfile
from src.domain.models_wip import RoundStats as RepoRoundStats, WipTask
from src.domain.result import Result
from src.repositories.wip_repo import WipState as RepoWipState
from src.services.prompt_renderer import build_fix_prompt_suggestion
from src.services.wip_state_engine import (
    RoundStats as EngineRoundStats,
    VerifyReport,
    apply_verify_report,
    build_verify_report,
    compute_round_stats,
)
from src.workflows.protocols import (
    CommandRunnerProtocol,
    ConfigRepoProtocol,
    MapRepoProtocol,
    WipRepoProtocol,
)
from src.workflows.project_workflow import regenerate_map_and_overview
from src.workflows.wip_workflow import engine_to_repo_state, repo_to_engine_state


@dataclass(frozen=True, slots=True)
class VerifyResult:
    """Výsledok overovacieho kola testov a aktualizácie WIP stavu."""

    report: VerifyReport
    test_results: tuple[TestResult, ...]
    round_stats: EngineRoundStats
    wip_state: RepoWipState


def _build_verify_commands(profile: ProjectProfile, test_targets: Sequence[str]) -> tuple[str, ...]:
    commands: list[str] = []
    test_prefix = " ".join(profile.commands.test_command).strip()
    for target in test_targets:
        clean = target.strip()
        if not clean:
            continue
        if " " in clean or not test_prefix:
            commands.append(clean)
        else:
            commands.append(f"{test_prefix} {clean}")
    if test_prefix:
        commands.append(test_prefix)
    lint_cmd = " ".join(profile.commands.lint_command).strip()
    if lint_cmd:
        commands.append(lint_cmd)
    return tuple(dict.fromkeys(commands))


@dataclass(frozen=True, slots=True)
class VerifyWorkflow:
    """Workflow pre spustenie testov, prechod WIP stavov a obnovu mapy projektu."""

    project_root: Path
    config_repo: ConfigRepoProtocol
    map_repo: MapRepoProtocol
    wip_repo: WipRepoProtocol
    run_commands: CommandRunnerProtocol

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
        self._regenerate_map_and_overview(profile)
        return Result.ok(VerifyResult(report=report, test_results=results, round_stats=round_stats, wip_state=next_repo))

    def _execute_verify_commands(
        self,
        commands: tuple[str, ...],
        timeout_sec: int,
    ) -> tuple[tuple[TestResult, ...], VerifyReport]:
        if not commands:
            return (), VerifyReport(exit_code=0)
        cmd_res = self.run_commands(commands, cwd=self.project_root, timeout_sec=timeout_sec)
        if cmd_res.is_ok:
            results = cmd_res.unwrap()
            return results, build_verify_report(results)
        err_msg = cmd_res.error or "Spustenie overovacieho príkazu zlyhalo."
        failed = TestResult(command=" && ".join(commands), passed=False, exit_code=1, stderr=err_msg)
        return (failed,), VerifyReport(exit_code=1, command=failed.command, error_output=err_msg)

    def _update_wip_state(self, report: VerifyReport) -> Result[tuple[RepoWipState, EngineRoundStats]]:
        loaded = self.wip_repo.load()
        if loaded.is_fail and loaded.error_code not in ("NOT_FOUND", "FILE_NOT_FOUND"):
            return Result.fail(loaded.error or "Chyba čítania WIP.", loaded.error_code or "WIP_ERROR")
        prev_repo = loaded.unwrap() if loaded.is_ok else RepoWipState()
        prev_engine = repo_to_engine_state(prev_repo)
        next_engine = apply_verify_report(prev_engine, report)
        stats = compute_round_stats(prev_engine, next_engine, round_number=prev_engine.round_number)
        repo_stat = RepoRoundStats(
            round_number=stats.round_number,
            duration_sec=report.duration_sec,
            succeeded=report.passed,
        )
        next_repo = engine_to_repo_state(next_engine, prev_repo)
        next_repo = replace(next_repo, round_stats=(*prev_repo.round_stats, repo_stat))
        save_res = self.wip_repo.save(next_repo)
        if save_res.is_fail:
            return Result.fail(save_res.error or "Uloženie WIP zlyhalo.", save_res.error_code or "IO_ERROR")
        return Result.ok((next_repo, stats))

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

    def _regenerate_map_and_overview(self, profile: ProjectProfile) -> None:
        regenerate_map_and_overview(
            project_root=self.project_root,
            config_repo=self.config_repo,
            map_repo=self.map_repo,
            profile=profile,
        )
