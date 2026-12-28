from __future__ import annotations
#FP: [V3|ui:C] | Pomocné funkcie pre dialógy Inštrukcie a Preferencie hlavného okna.
#FD: id=ui.main_window.dialog_actions | triggers=open_instructions_dialog,open_settings_dialog | inputs=ProjectWorkflow,QWidget | outputs=StoredProjectConfig

from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING

from PySide6.QtWidgets import QWidget

from src.gui.dialogs.instructions_dialog import InstructionsDialog
from src.gui.dialogs.settings_dialog import SettingsDialog

if TYPE_CHECKING:
    from src.domain.models_project import StoredProjectConfig
    from src.workflows.project_workflow import ProjectWorkflow


def open_instructions_dialog(
    parent: QWidget,
    workflow: ProjectWorkflow,
    on_saved: Callable[[], None],
    on_error: Callable[[str, str], None],
) -> None:
    """Otvorí dialóg inštrukcií a uloží globálnu aj projektovú sekciu."""
    cfg_res = workflow.load_config()
    if cfg_res.is_fail:
        on_error("Inštrukcie", cfg_res.error or "Najprv otvorte projekt.")
        return
    stored = cfg_res.unwrap()
    g_cfg = workflow.load_global_config().unwrap_or(None)
    if g_cfg is None:
        on_error("Inštrukcie", "Nepodarilo sa načítať globálnu konfiguráciu.")
        return
    dlg = InstructionsDialog(stored.profile, g_cfg, show_tooltips=stored.show_tooltips, parent=parent)
    if dlg.exec() != dlg.DialogCode.Accepted or (payload := dlg.result_payload()) is None:
        return
    updated_global = replace(g_cfg, global_manifest=payload.global_manifest, global_sections=payload.global_sections)
    save_res = workflow.save_settings(
        stored.profile, stored.profile.limits.max_tokens_per_file, stored.profile.limits.max_files,
        stored.profile.commands.test_command, stored.profile.commands.lint_command, stored.show_tooltips,
        stored.profile.blacklist, stored.gemini_url, stored.ai_studio_url, platform=stored.profile.platform,
        project_manifest=payload.project_manifest, project_sections=payload.project_sections,
        overrides=stored.profile.overrides, global_config=updated_global, accent_color=stored.profile.accent_color,
    )
    if save_res.is_fail:
        on_error("Inštrukcie", save_res.error or "Uloženie inštrukcií zlyhalo.")
        return
    on_saved()


def open_settings_dialog(
    parent: QWidget,
    workflow: ProjectWorkflow,
    on_saved: Callable[[StoredProjectConfig, bool], None],
    on_error: Callable[[str, str], None],
    *,
    dialog_cls: type[SettingsDialog] = SettingsDialog,
) -> None:
    """Otvorí dialóg preferencií a uloží projektové aj globálne nastavenia."""
    cfg_res = workflow.load_config()
    if cfg_res.is_fail:
        on_error("Nastavenia", cfg_res.error or "Najprv otvorte projekt.")
        return
    stored = cfg_res.unwrap()
    dlg = dialog_cls(stored, global_config=workflow.load_global_config().unwrap_or(None), parent=parent)
    if dlg.exec() != dlg.DialogCode.Accepted or (payload := dlg.result_payload()) is None:
        return
    save_res = workflow.save_settings(
        stored.profile, payload.max_tokens_per_file, payload.max_files, payload.test_command, payload.lint_command,
        payload.show_tooltips, payload.blacklist, payload.gemini_url, payload.ai_studio_url, platform=payload.platform,
        project_manifest=payload.project_manifest, project_sections=payload.project_sections,
        overrides=payload.overrides, global_config=payload.global_config, accent_color=payload.accent_color,
    )
    if save_res.is_fail:
        on_error("Nastavenia", save_res.error or "Uloženie nastavení zlyhalo.")
        return
    on_saved(save_res.unwrap(), payload.show_tooltips)
