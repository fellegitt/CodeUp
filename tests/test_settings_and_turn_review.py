from __future__ import annotations
#FP: [V3|test:C] | GUI testy pre 3-kartový SettingsDialog a jednotný TurnReviewDialog.

import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from src.domain.models_project import GlobalConfig, ProjectProfile
from src.domain.models_wip import ReviewIdeaDecision, ReviewQuestionAnswer
from src.gui.dialogs.instructions_dialog import InstructionsDialog
from src.gui.dialogs.settings_dialog import SettingsDialog
from src.gui.dialogs.turn_review_dialog import (
    ReviewIdea,
    ReviewQuestion,
    TurnReviewDialog,
    TurnReviewInput,
    sort_ideas_for_review,
)
from src.repositories.config_repo import StoredProjectConfig
from src.repositories.global_config_repo import default_global_config


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        return QApplication([])
    assert isinstance(app, QApplication)
    return app


def test_settings_dialog_three_tabs_contract_and_live_tokens(tmp_path: Path) -> None:
    _ensure_qapp()
    profile = ProjectProfile(name="Demo", root_path=str(tmp_path), project_manifest="Short manifest")
    stored = StoredProjectConfig(profile=profile, show_tooltips=True)
    global_cfg: GlobalConfig = default_global_config()

    pref_dlg = SettingsDialog(stored, global_config=global_cfg)
    assert pref_dlg.tabs.count() == 3
    assert [pref_dlg.tabs.tabText(i) for i in range(3)] == ["Globálne", "Vzhľad", "Projekt"]
    pref_dlg.close()

    dlg = InstructionsDialog(profile, global_cfg, show_tooltips=True)
    assert dlg.tabs.count() == 3
    assert [dlg.tabs.tabText(i) for i in range(3)] == ["Systém", "Globálne", "Projekt"]
    assert dlg.system_tab.viewer.isReadOnly() is True

    # Ľavé navigačné menu: prvá položka je Manifest a nedá sa vymazať
    assert dlg.global_tab.nav_list.item(0).text() == "Manifest"
    assert dlg.project_tab.nav_list.item(0).text() == "Manifest"
    dlg.project_tab.nav_list.setCurrentRow(0)
    assert dlg.project_tab.content_stack.currentIndex() == 0
    dlg.project_tab.remove_selected_section()
    assert dlg.project_tab.nav_list.count() == 1
    assert dlg.project_tab.nav_list.item(0).text() == "Manifest"

    dlg.project_tab.add_section()
    assert dlg.project_tab.nav_list.count() == 2
    assert dlg.project_tab.content_stack.currentIndex() == 1
    dlg.project_tab.title_edit.setText("API Rules")
    assert dlg.project_tab.nav_list.item(1).text() == "API Rules"
    dlg.project_tab.remove_selected_section()
    assert dlg.project_tab.nav_list.count() == 1

    raw_json = dlg.system_tab.copy_contract_to_clipboard()
    parsed = json.loads(raw_json)
    assert parsed["read_only"] is True
    assert isinstance(parsed["instructions"], list) and len(parsed["instructions"]) >= 5

    before = dlg.total_tokens_label.text()
    dlg.project_tab.manifest_edit.setPlainText("Much longer project manifest " * 40)
    after = dlg.total_tokens_label.text()
    assert before != after

    dlg.close()


def test_turn_review_dialog_sorts_zjednodusenie_first_and_shows_test_warning() -> None:
    _ensure_qapp()
    ideas = (
        ReviewIdea(idea_id="i1", category="UX", title="UX nápad", description="Popis UX"),
        ReviewIdea(idea_id="i2", category="ZJEDNODUSENIE", title="Zjednodušiť", description="Menej krokov"),
        ReviewIdea(idea_id="i3", category="STABILITA", title="Stabilita", description="Bezpečnosť"),
    )
    sorted_ideas = sort_ideas_for_review(ideas)
    assert sorted_ideas[0].category == "ZJEDNODUSENIE"

    data = TurnReviewInput(
        summary="Upravené dva moduly.",
        tests_passed=False,
        test_details="1 zlyhal",
        closed_tasks=("t-1",),
        test_file_warnings=("Zmenený súbor tests/test_a.py",),
        stagnation_rounds=2,
        diagnostics="Chyba assert",
        questions=(
            ReviewQuestion(question_id="q1", prompt="Pokračovať?", question_type="yes_no"),
        ),
        ideas=ideas,
    )
    dlg = TurnReviewDialog(data)
    assert dlg.rollback_btn.text() == ""
    assert dlg.stop_btn.text() == ""
    assert dlg.continue_btn.text() == ""
    assert "Rollback" in dlg.rollback_btn.toolTip()
    assert "Zastaviť" in dlg.stop_btn.toolTip()
    assert "Pokračovať" in dlg.continue_btn.toolTip()
    dlg._finish("continue")
    decision = dlg.decision_payload()
    assert decision is not None
    assert decision.outcome == "continue"
    assert len(decision.answers) == 1
    assert isinstance(decision.answers[0], ReviewQuestionAnswer)
    assert len(decision.idea_decisions) == 3
    assert isinstance(decision.idea_decisions[0], ReviewIdeaDecision)
    dlg.close()


def test_settings_dialog_override_blacklist_and_inherit(tmp_path: Path) -> None:
    _ensure_qapp()
    profile = ProjectProfile(name="Demo", root_path=str(tmp_path))
    stored = StoredProjectConfig(profile=profile, show_tooltips=True)
    global_cfg = default_global_config()

    dlg_override = SettingsDialog(stored, global_config=global_cfg)
    dlg_override.project_tab.override_bl_check.setChecked(True)
    dlg_override.project_tab.blacklist_edit.setPlainText("vendor/\n*.log\nsecret.env")
    dlg_override.save_btn.click()
    res_override = dlg_override.result_payload()
    assert res_override is not None
    assert res_override.overrides.blacklist_patterns == ("vendor/", "*.log", "secret.env")
    assert res_override.blacklist.dirs == ("vendor",)
    assert res_override.blacklist.extensions == (".log",)
    assert res_override.blacklist.files == ("secret.env",)
    dlg_override.close()

    dlg_inherit = SettingsDialog(stored, global_config=global_cfg)
    dlg_inherit.global_tab.blacklist_edit.setPlainText("cache/\n*.tmp")
    dlg_inherit.global_tab.paste_delay_spin.setValue(6.5)
    assert bool(dlg_inherit.global_tab.paste_delay_spin.toolTip())
    dlg_inherit.save_btn.click()
    res_inherit = dlg_inherit.result_payload()
    assert res_inherit is not None
    assert res_inherit.overrides.blacklist_patterns is None
    assert res_inherit.blacklist.dirs == ("cache",)
    assert res_inherit.blacklist.extensions == (".tmp",)
    assert res_inherit.global_config is not None
    assert res_inherit.global_config.paste_delay_ms == 6500
    dlg_inherit.close()
