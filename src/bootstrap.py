from __future__ import annotations
#FP: [V3|app:C] | Jediné miesto zapojenia repozitárov, služieb, runnera a workflowov do nemenného AppContainer DTO.

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from src.background.task_runner import BackgroundTaskRunner
from src.repositories.ai_interaction_repo import AiInteractionRepository
from src.repositories.app_state_repo import AppStateRepository, default_app_state_path
from src.repositories.config_repo import ConfigRepository
from src.repositories.error_log_repo import ErrorLogRepository
from src.repositories.global_config_repo import GlobalConfigRepository
from src.repositories.history_repo import HistoryRepository
from src.repositories.map_repo import MapRepository
from src.repositories.project_fs_repo import ProjectFsRepository
from src.repositories.rules_repo import RulesRepository
from src.repositories.wip_repo import WipRepository, WipStateRepository
from src.services.command_runner import run_commands
from src.utils.path_utils import validate_test_target
from src.workflows.loop_workflow import LoopWorkflow
from src.workflows.pack_workflow import PackWorkflow
from src.workflows.project_workflow import ProjectWorkflow, regenerate_map
from src.workflows.verify_workflow import VerifyWorkflow, build_verify_commands
from src.workflows.wip_workflow import WipWorkflow


@dataclass(frozen=True, slots=True)
class AppContainer:
    """Nemenný kontajner so zapojenými závislosťami bezhlavého jadra CodeUp."""

    project_root: Path
    config_repo: ConfigRepository
    map_repo: MapRepository
    rules_repo: RulesRepository
    wip_repo: WipRepository
    wip_state_repo: WipStateRepository
    history_repo: HistoryRepository
    fs_repo: ProjectFsRepository
    task_runner: BackgroundTaskRunner
    project_workflow: ProjectWorkflow
    wip_workflow: WipWorkflow
    pack_workflow: PackWorkflow
    loop_workflow: LoopWorkflow
    verify_workflow: VerifyWorkflow
    app_state_repo: AppStateRepository | None = None
    global_config_repo: GlobalConfigRepository | None = None
    error_log_repo: ErrorLogRepository | None = None
    ai_interaction_repo: AiInteractionRepository | None = None


def _build_loop_commands(config_repo: ConfigRepository, targets: Sequence[str], level: str) -> tuple[tuple[str, ...], ...]:
    prof_res = config_repo.load_profile()
    if prof_res.is_fail:
        return ()
    profile = prof_res.unwrap()
    if level.strip().upper() == "A":
        base_test = tuple(part for part in profile.commands.test_command if part.strip())
        if not base_test:
            return ()
        platform_name = profile.platform.value
        safe_targets: list[str] = []
        for target in targets:
            if not target.strip():
                continue
            try:
                safe_targets.append(validate_test_target(target, platform=platform_name))
            except ValueError:
                continue
        if safe_targets and platform_name in ("python", "flutter"):
            return tuple((*base_test, tgt) for tgt in dict.fromkeys(safe_targets))
        return (base_test,)
    return build_verify_commands(profile, targets)


def build_app_container(
    project_root: Path | str,
    app_root: Path | str | None = None,
    app_state_path: Path | str | None = None,
) -> AppContainer:
    """Vytvorí a prepojí konkrétne inštancie jadra do AppContainer."""
    root = Path(project_root).resolve()
    resolved_app = Path(app_root).resolve() if app_root is not None else Path(__file__).resolve().parent.parent
    resolved_state = Path(app_state_path).resolve() if app_state_path is not None else default_app_state_path()

    config_repo = ConfigRepository(project_root=root)
    global_config_repo = GlobalConfigRepository()
    app_state_repo = AppStateRepository(state_path=resolved_state)
    map_repo = MapRepository(project_root=root)
    rules_repo = RulesRepository(project_root=root, app_root=resolved_app)
    wip_repo = WipRepository(project_root=root)
    wip_state_repo = WipStateRepository(project_root=root)
    history_repo = HistoryRepository(project_root=root)
    error_log_repo = ErrorLogRepository(project_root=root)
    ai_interaction_repo = AiInteractionRepository(project_root=root)
    fs_repo = ProjectFsRepository(project_root=root)
    runner = BackgroundTaskRunner()

    cmd_fn = lambda cmds, cwd=None, timeout_sec=120, env=None: run_commands(cmds, cwd=cwd, timeout_sec=timeout_sec, env=env)
    project_wf = ProjectWorkflow(
        root, config_repo, map_repo, rules_repo,
        app_state_repo=app_state_repo,
        global_config_repo=global_config_repo,
    )
    wip_wf = WipWorkflow(wip_repo=wip_repo)
    pack_wf = PackWorkflow(
        config_repo, map_repo, rules_repo, wip_repo, fs_repo,
        project_root=root,
        global_config_repo=global_config_repo,
        wip_state_repo=wip_state_repo,
        error_log_repo=error_log_repo,
        interaction_repo=ai_interaction_repo,
    )
    verify_wf = VerifyWorkflow(
        root,
        config_repo,
        map_repo,
        wip_repo,
        cmd_fn,
        wip_state_repo=wip_state_repo,
        global_config_repo=global_config_repo,
        error_log_repo=error_log_repo,
        interaction_repo=ai_interaction_repo,
    )
    loop_wf = LoopWorkflow(
        project_root=root,
        wip_state_repo=wip_state_repo,
        history_repo=history_repo,
        run_commands=cmd_fn,
        test_command_builder=lambda targets, level: _build_loop_commands(config_repo, targets, level),
        refresh_map_callback=lambda: regenerate_map(root, config_repo, map_repo, global_config_repo=global_config_repo),
        error_log_repo=error_log_repo,
        interaction_repo=ai_interaction_repo,
    )

    return AppContainer(
        root, config_repo, map_repo, rules_repo, wip_repo, wip_state_repo, history_repo, fs_repo,
        runner, project_wf, wip_wf, pack_wf, loop_wf, verify_wf, app_state_repo, global_config_repo,
        error_log_repo, ai_interaction_repo,
    )
