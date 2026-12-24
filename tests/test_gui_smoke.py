from __future__ import annotations
#FP: [V3|test:C] | Deterministické offscreen PySide6 smoke testy WIP karty, návrhov, dotazníka a editora pravidiel.

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QCheckBox, QPushButton, QRadioButton

from src.bootstrap import build_app_container
from src.domain.enums import ImprovementCategory, PlatformType, QuestionType, WipStatus
from src.domain.models_project import CommandConfig, ContextLimits, ProjectProfile
from src.domain.models_wip import (
    ImprovementProposal,
    QuestionItem,
    QuestionOption,
    Questionnaire,
    WipTask,
)
from src.gui.components.questionnaire_panel import QuestionnairePanel
from src.gui.components.wip_card_panel import WipCardPanel
from src.gui.dialogs.rules_editor import RulesEditorDialog
from src.gui.main_window.events import MainWindowController
from src.gui.main_window.signals import MainWindowSignals
from src.gui.main_window.view import MainWindowView
from src.services.wip_state_engine import RoundStats

_APP = QApplication.instance() or QApplication([])


def test_wip_card_panel_stats_priority_add_and_clear() -> None:
    panel = WipCardPanel()
    panel.render_round_stats(
        RoundStats(
            round_number=3,
            done_count=2,
            failed_count=1,
            added_count=1,
            auto_tech_count=1,
            active_count=2,
        )
    )
    stats_text = panel.stats_label.text()
    assert "Kolo #3" in stats_text
    assert "Ukončené: 2" in stats_text
    assert "Zlyhané: 1" in stats_text
    assert "Nové: 1" in stats_text
    assert "Auto-tech: 1" in stats_text
    assert "Aktívne: 2" in stats_text

    tasks = (
        WipTask(task_id="t1", title="Implementovať widget", status=WipStatus.TODO, priority=2),
        WipTask(task_id="t2", title="[tech] Opraviť test", status=WipStatus.TEST_FAILED, priority=1),
        WipTask(task_id="t3", title="Hotový krok", status=WipStatus.DONE, priority=1),
    )
    panel.render_tasks(tasks)
    assert panel.wip_list.count() == 3
    assert "[!] [todo]" in panel.wip_list.item(0).text()
    assert "[test_failed] [tech]" in panel.wip_list.item(1).text()

    added: list[str] = []
    toggled: list[str] = []
    cleared: list[bool] = []
    panel.add_task_requested.connect(added.append)
    panel.toggle_priority_requested.connect(toggled.append)
    panel.clear_completed_requested.connect(lambda: cleared.append(True))

    panel.quick_task_edit.setText("Nová rýchla úloha")
    panel.add_task_btn.click()
    panel.wip_list.setCurrentRow(0)
    panel.toggle_priority_btn.click()
    panel.clear_completed_btn.click()

    assert added == ["Nová rýchla úloha"]
    assert toggled == ["t1"]
    assert cleared == [True]


def test_wip_card_panel_proposals_approve_and_reject() -> None:
    panel = WipCardPanel()
    proposals = (
        ImprovementProposal("p1", "Zjednotiť štýly", "Čisté UI", ImprovementCategory.UI_UX),
        ImprovementProposal("p2", "Zrýchliť pack", "Menej krokov", ImprovementCategory.WORKFLOW),
        ImprovementProposal("p3", "Zjednodušiť mapper", "Menej vetiev", ImprovementCategory.SIMPLICITY),
    )
    panel.render_proposals(proposals)
    assert panel.proposals_list.count() == 3

    approved: list[str] = []
    rejected: list[str] = []
    panel.approve_proposal_requested.connect(approved.append)
    panel.reject_proposal_requested.connect(rejected.append)

    row0 = panel.proposals_list.itemWidget(panel.proposals_list.item(0))
    row1 = panel.proposals_list.itemWidget(panel.proposals_list.item(1))
    assert row0 is not None and row1 is not None

    btns0 = {btn.text(): btn for btn in row0.findChildren(QPushButton)}
    btns1 = {btn.text(): btn for btn in row1.findChildren(QPushButton)}
    btns0["Pridať do WIP"].click()
    btns1["Zamietnuť"].click()

    assert approved == ["p1"]
    assert rejected == ["p2"]


def test_questionnaire_panel_all_types_and_comments() -> None:
    panel = QuestionnairePanel()
    q = Questionnaire(
        questionnaire_id="q-smoke",
        title="Doplňujúci dotazník",
        questions=(
            QuestionItem(
                question_id="q_single",
                prompt="Vyberte formát výstupu",
                question_type=QuestionType.SINGLE_CHOICE,
                options=(QuestionOption("json", "JSON"), QuestionOption("md", "Markdown")),
            ),
            QuestionItem(
                question_id="q_multi",
                prompt="Vyberte cieľové vrstvy",
                question_type=QuestionType.MULTIPLE_CHOICE,
                options=(QuestionOption("ui", "GUI"), QuestionOption("wf", "Workflow")),
            ),
            QuestionItem(
                question_id="q_yesno",
                prompt="Generovať aj dokumentáciu?",
                question_type=QuestionType.YES_NO,
            ),
        ),
    )
    panel.render_questionnaire(q)

    radios = panel.container.findChildren(QRadioButton)
    checks = panel.container.findChildren(QCheckBox)
    comments = [ed for ed in panel.container.findChildren(type(panel.global_comment_edit))]

    radios[1].setChecked(True)  # Markdown
    checks[0].setChecked(True)  # GUI
    checks[1].setChecked(True)  # Workflow
    radios[2].setChecked(True)  # Áno

    comments[0].setText("Preferujem Markdown")
    comments[1].setText("Obe vrstvy")
    comments[2].setText("Určite áno")
    panel.global_comment_edit.setText("Globálna poznámka")

    saved: list[bool] = []
    panel.save_requested.connect(lambda: saved.append(True))
    panel.save_btn.click()

    answers, global_comment = panel.collect_answers()
    assert saved == [True]
    assert global_comment == "Globálna poznámka"
    assert len(answers) == 3
    assert answers[0].selected_option_ids == ("md",)
    assert answers[0].comment == "Preferujem Markdown"
    assert answers[1].selected_option_ids == ("ui", "wf")
    assert answers[1].comment == "Obe vrstvy"
    assert answers[2].yes_no_value is True
    assert answers[2].comment == "Určite áno"


def test_main_window_controller_sync_workflows_without_qthread(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("print('ok')\n", encoding="utf-8")
    container = build_app_container(tmp_path)
    container.task_runner.submit = lambda fn, on_done=None, on_error=None: (  # type: ignore[method-assign]
        on_done(fn(None)) if on_done is not None else None
    )
    signals = MainWindowSignals()
    view = MainWindowView(signals)
    controller = MainWindowController(container, view, signals)

    controller.initialize_project()
    signals.add_wip_task_requested.emit("Smoke úloha")
    assert view.wip_list.count() == 1
    task_id = str(view.wip_list.item(0).data(Qt.ItemDataRole.UserRole))
    signals.toggle_priority_requested.emit(task_id)
    assert "[!]" in view.wip_list.item(0).text()

    loaded = container.wip_workflow.load_state().unwrap()
    assert len(loaded.tasks) == 1
    assert loaded.tasks[0].priority == 2


def test_rules_editor_dialog_save(tmp_path: Path) -> None:
    profile = ProjectProfile(
        name="CodeUp",
        root_path=tmp_path,
        platform=PlatformType.PYTHON,
        limits=ContextLimits(max_tokens_per_file=2000, max_files=20),
        commands=CommandConfig(test_command=("pytest", "-q"), lint_command=("ruff", "check")),
    )
    dlg = RulesEditorDialog(
        profile=profile,
        rules_text="1. Pravidlo",
        show_tooltips=True,
        on_reset_rules=lambda: "1. Reset",
    )
    dlg.rules_edit.setPlainText("1. Upravené pravidlo")
    dlg.max_tokens_spin.setValue(3500)
    dlg.max_files_spin.setValue(15)
    dlg.test_cmd_edit.setText("pytest tests/test_gui_smoke.py -q")
    dlg.lint_cmd_edit.setText("ruff check src")
    dlg.tooltips_check.setChecked(False)

    dlg.save_btn.click()
    payload = dlg.result_payload()
    assert payload is not None
    assert payload.rules_text == "1. Upravené pravidlo"
    assert payload.max_tokens_per_file == 3500
    assert payload.max_files == 15
    assert payload.test_command == ("pytest", "tests/test_gui_smoke.py", "-q")
    assert payload.lint_command == ("ruff", "check", "src")
    assert payload.show_tooltips is False
