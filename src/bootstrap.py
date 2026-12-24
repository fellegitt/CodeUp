from __future__ import annotations
#FP: [V3|app:C] | Jediné miesto zapojenia repozitárov, služieb, runnera a workflowov do nemenného AppContainer DTO.

from dataclasses import dataclass
from pathlib import Path

from src.background.task_runner import BackgroundTaskRunner
from src.repositories.app_state_repo import AppStateRepository, default_app_state_path
from src.repositories.config_repo import ConfigRepository
from src.repositories.map_repo import MapRepository
from src.repositories.project_fs_repo import ProjectFsRepository
from src.repositories.rules_repo import RulesRepository
from src.repositories.wip_repo import WipRepository
from src.services.command_runner import run_commands
from src.workflows.apply_workflow import ApplyWorkflow
from src.workflows.pack_workflow import PackWorkflow
from src.workflows.project_workflow import ProjectWorkflow
from src.workflows.verify_workflow import VerifyWorkflow
from src.workflows.wip_workflow import WipWorkflow


@dataclass(frozen=True, slots=True)
class AppContainer:
    """Nemenný kontajner so zapojenými závislosťami bezhlavého jadra CodeUp."""

    project_root: Path
    config_repo: ConfigRepository
    map_repo: MapRepository
    rules_repo: RulesRepository
    wip_repo: WipRepository
    fs_repo: ProjectFsRepository
    task_runner: BackgroundTaskRunner
    project_workflow: ProjectWorkflow
    wip_workflow: WipWorkflow
    pack_workflow: PackWorkflow
    apply_workflow: ApplyWorkflow
    verify_workflow: VerifyWorkflow
    app_state_repo: AppStateRepository | None = None


def build_app_container(
    project_root: Path | str,
    app_root: Path | str | None = None,
    app_state_path: Path | str | None = None,
) -> AppContainer:
    """Vytvorí a prepojí konkrétne inštancie jadra do AppContainer."""
    resolved_root = Path(project_root).resolve()
    resolved_app = Path(app_root).resolve() if app_root is not None else Path(__file__).resolve().parent.parent
    resolved_state = Path(app_state_path).resolve() if app_state_path is not None else default_app_state_path()

    config_repo = ConfigRepository(project_root=resolved_root)
    app_state_repo = AppStateRepository(state_path=resolved_state)
    map_repo = MapRepository(project_root=resolved_root)
    rules_repo = RulesRepository(project_root=resolved_root, app_root=resolved_app)
    wip_repo = WipRepository(project_root=resolved_root)
    fs_repo = ProjectFsRepository(project_root=resolved_root)
    task_runner = BackgroundTaskRunner()

    project_workflow = ProjectWorkflow(
        project_root=resolved_root,
        config_repo=config_repo,
        map_repo=map_repo,
        rules_repo=rules_repo,
        app_state_repo=app_state_repo,
    )
    wip_workflow = WipWorkflow(wip_repo=wip_repo)
    pack_workflow = PackWorkflow(
        config_repo=config_repo,
        map_repo=map_repo,
        rules_repo=rules_repo,
        wip_repo=wip_repo,
        fs_repo=fs_repo,
    )
    apply_workflow = ApplyWorkflow(
        project_root=resolved_root,
        config_repo=config_repo,
        map_repo=map_repo,
        wip_repo=wip_repo,
        fs_repo=fs_repo,
    )
    verify_workflow = VerifyWorkflow(
        project_root=resolved_root,
        config_repo=config_repo,
        map_repo=map_repo,
        wip_repo=wip_repo,
        run_commands=lambda cmds, cwd=None, timeout_sec=120, env=None: run_commands(
            cmds, cwd=cwd, timeout_sec=timeout_sec, env=env
        ),
    )

    return AppContainer(
        project_root=resolved_root,
        config_repo=config_repo,
        map_repo=map_repo,
        rules_repo=rules_repo,
        wip_repo=wip_repo,
        fs_repo=fs_repo,
        task_runner=task_runner,
        project_workflow=project_workflow,
        wip_workflow=wip_workflow,
        pack_workflow=pack_workflow,
        apply_workflow=apply_workflow,
        verify_workflow=verify_workflow,
        app_state_repo=app_state_repo,
    )
