from __future__ import annotations
#FP: [V3|ui:C] | Dynamický panel dotazníka pre single_choice, multiple_choice a yes_no otázky s predvyplnením.
#FD: id=ui.components.questionnaire_panel | triggers=save_questionnaire,render_questionnaire | inputs=Questionnaire,saved_answers | outputs=list[QuestionAnswerInput],str

from collections.abc import Sequence
from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractButton,
    QButtonGroup,
    QCheckBox,
    QFrame,
    QLabel,
    QLineEdit,
    QRadioButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.gui.theme.icons import get_icon

from src.domain.enums import QuestionType
from src.domain.models_wip import (
    COMMENT_PREFIX,
    NO_VALUE,
    YES_VALUE,
    QuestionAnswerInput,
    QuestionItem,
    Questionnaire,
    StoredQuestionAnswer,
)
from src.gui.theme.stylesheet import apply_tooltip


@dataclass(frozen=True, slots=True)
class _QuestionControl:
    """Typovaná väzba otázky dotazníka na jej ovládacie prvky."""

    question: QuestionItem
    comment_edit: QLineEdit
    yes_no_buttons: tuple[QRadioButton, QRadioButton] | None = None
    choice_buttons: tuple[tuple[str, QAbstractButton], ...] = ()


class QuestionnairePanel(QWidget):
    """Dynamický panel dotazníka s podporou 3 typov otázok a komentárov."""

    save_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tooltips_enabled = True
        self._question_controls: list[_QuestionControl] = []
        self._build_ui()
        self.save_btn.clicked.connect(self.save_requested.emit)
        self.save_btn.setEnabled(False)
        self.global_comment_edit.setEnabled(False)
        self.set_tooltips_enabled(True)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.title_label = QLabel("Žiadny aktívny dotazník.", self)
        layout.addWidget(self.title_label)
        self.scroll_area = QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.container = QWidget(self.scroll_area)
        self.questions_layout = QVBoxLayout(self.container)
        self.questions_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.scroll_area.setWidget(self.container)
        layout.addWidget(self.scroll_area, 1)
        self.global_comment_edit = QLineEdit(self)
        self.global_comment_edit.setPlaceholderText("Voliteľný globálny komentár k dotazníku...")
        layout.addWidget(self.global_comment_edit)
        self.save_btn = QToolButton(self)
        self.save_btn.setText("Uložiť odpovede")
        self.save_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.save_btn.setIcon(get_icon("check", color="#FFFFFF"))
        self.save_btn.setObjectName("primaryButton")
        layout.addWidget(self.save_btn)

    def render_questionnaire(
        self,
        questionnaire: Questionnaire | None,
        saved_answers: Sequence[StoredQuestionAnswer] = (),
    ) -> None:
        """Dynamicky vykreslí prijaté otázky, predvyplní uložené odpovede a nastaví stav uloženia."""
        self._question_controls.clear()
        while self.questions_layout.count():
            child = self.questions_layout.takeAt(0)
            if child.widget() is not None:
                child.widget().deleteLater()
        has_active = questionnaire is not None and bool(questionnaire.questions)
        self.save_btn.setEnabled(has_active)
        self.global_comment_edit.setEnabled(has_active)
        if not has_active or questionnaire is None:
            self.title_label.setText("Žiadny aktívny dotazník.")
            self.global_comment_edit.clear()
            return
        ans_map = {item.question_id: item.values for item in saved_answers}
        global_vals = ans_map.get("__global__", ())
        self.global_comment_edit.setText(" ".join(global_vals) if global_vals else "")
        self.title_label.setText(questionnaire.title)
        for question in questionnaire.questions:
            self._add_question_widget(question, ans_map.get(question.question_id, ()))

    def _add_question_widget(self, question: QuestionItem, saved_values: tuple[str, ...]) -> None:
        box = QFrame(self.container)
        box.setObjectName("panelCard")
        vbox = QVBoxLayout(box)
        vbox.addWidget(QLabel(question.prompt, box))
        selected_opts = {val for val in saved_values if not val.startswith(COMMENT_PREFIX)}
        comments = [val[len(COMMENT_PREFIX):] for val in saved_values if val.startswith(COMMENT_PREFIX)]
        yes_no_btns, choice_btns = self._build_choice_control(box, vbox, question, selected_opts)
        comment_edit = QLineEdit(box)
        comment_edit.setPlaceholderText("Vlastný komentár k otázke...")
        if comments:
            comment_edit.setText(" ".join(comments))
        apply_tooltip(comment_edit, "Voliteľný doplňujúci komentár k odpovedi.", self._tooltips_enabled)
        vbox.addWidget(comment_edit)
        self.questions_layout.addWidget(box)
        self._question_controls.append(_QuestionControl(question, comment_edit, yes_no_btns, choice_btns))

    def _build_yes_no(self, box: QFrame, vbox: QVBoxLayout, selected: set[str]) -> tuple[QRadioButton, QRadioButton]:
        group = QButtonGroup(box)
        yes_btn = QRadioButton(YES_VALUE, box)
        no_btn = QRadioButton(NO_VALUE, box)
        yes_btn.setChecked(YES_VALUE in selected)
        no_btn.setChecked(NO_VALUE in selected)
        group.addButton(yes_btn)
        group.addButton(no_btn)
        vbox.addWidget(yes_btn)
        vbox.addWidget(no_btn)
        return (yes_btn, no_btn)

    def _build_options(
        self, box: QFrame, vbox: QVBoxLayout, question: QuestionItem, selected: set[str]
    ) -> tuple[tuple[str, QAbstractButton], ...]:
        single = question.question_type == QuestionType.SINGLE_CHOICE
        group = QButtonGroup(box) if single else None
        controls: list[tuple[str, QAbstractButton]] = []
        for opt in question.options:
            btn: QAbstractButton = QRadioButton(opt.label, box) if single else QCheckBox(opt.label, box)
            btn.setChecked(opt.option_id in selected)
            if group is not None:
                group.addButton(btn)
            vbox.addWidget(btn)
            controls.append((opt.option_id, btn))
        return tuple(controls)

    def _build_choice_control(
        self, box: QFrame, vbox: QVBoxLayout, question: QuestionItem, selected_opts: set[str]
    ) -> tuple[tuple[QRadioButton, QRadioButton] | None, tuple[tuple[str, QAbstractButton], ...]]:
        if question.question_type == QuestionType.YES_NO:
            return self._build_yes_no(box, vbox, selected_opts), ()
        return None, self._build_options(box, vbox, question, selected_opts)

    def collect_answers(self) -> tuple[list[QuestionAnswerInput], str]:
        """Zozbiera vybrané odpovede a komentáre zo všetkých otázok."""
        collected: list[QuestionAnswerInput] = []
        for item in self._question_controls:
            comment = item.comment_edit.text().strip()
            if item.yes_no_buttons is not None:
                yes_btn, no_btn = item.yes_no_buttons
                val = True if yes_btn.isChecked() else (False if no_btn.isChecked() else None)
                collected.append(QuestionAnswerInput(item.question.question_id, yes_no_value=val, comment=comment))
                continue
            chosen = tuple(opt_id for opt_id, widget in item.choice_buttons if widget.isChecked())
            collected.append(QuestionAnswerInput(item.question.question_id, selected_option_ids=chosen, comment=comment))
        return collected, self.global_comment_edit.text().strip()

    def set_tooltips_enabled(self, enabled: bool) -> None:
        """Nastaví alebo skryje slovenské tooltipy panelu dotazníka."""
        self._tooltips_enabled = enabled
        apply_tooltip(self.global_comment_edit, "Voliteľný globálny komentár k odpovediam dotazníka.", enabled)
        apply_tooltip(self.save_btn, "Uloží odpovede aktívneho dotazníka do .codeup/wip.json.", enabled)
        for item in self._question_controls:
            apply_tooltip(item.comment_edit, "Voliteľný doplňujúci komentár k odpovedi.", enabled)
