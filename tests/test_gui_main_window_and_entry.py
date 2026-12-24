from __future__ import annotations
#FP: [V3|test:C] | Unit testy 3-panelového MainWindowView, MainWindowController a vstupného bodu src/main.py.

from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication

from src.domain.enums import ImprovementCategory, QuestionType, WipStatus
from src.domain.models_wip import (
    ImprovementProposal,
    QuestionItem,
    QuestionOption,
    Questionnaire,
    WipTask,
)
from src.main import create_main_window


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        return QApplication([])
    assert isinstance(app, QApplication)
    return app


def test_create_main_window_and_render_wip_questionnaire(tmp_path: Path) -> None:
    _ensure_qapp()
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")

    container, view, controller = create_main_window(project_root=tmp_path)
    try:
        assert view.pack_btn.toolTip() != ""
        view.set_tooltips_enabled(False)
        assert view.pack_btn.toolTip() == ""
        view.set_tooltips_enabled(True)

        task = WipTask(task_id="t1", title="Pridať strom", status=WipStatus.IN_PROGRESS, files=("src/app.py",), priority=2)
        prop = ImprovementProposal(
            proposal_id="p1",
            title="Zrýchliť štart",
            description="Optimalizovať načítanie.",
            category=ImprovementCategory.TECHNICAL,
        )
        q = Questionnaire(
            questionnaire_id="q1",
            title="Upresnenie",
            questions=(
                QuestionItem(
                    question_id="q_item",
                    prompt="Použiť cache?",
                    question_type=QuestionType.SINGLE_CHOICE,
                    options=(QuestionOption(option_id="o1", label="Áno"),),
                ),
            ),
        )
        view.render_wip_tasks((task,))
        view.render_proposals((prop,))
        view.render_questionnaire(q)

        assert view.wip_list.count() == 1
        assert view.proposals_list.count() == 1
        answers, _global_comment = view.collect_questionnaire_answers()
        assert len(answers) == 1
        assert answers[0].question_id == "q_item"
    finally:
        controller.shutdown()
        container.task_runner.shutdown(wait=True)
