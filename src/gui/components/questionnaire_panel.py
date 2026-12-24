from __future__ import annotations
#FP: [V3|ui:C] | Dynamický panel dotazníka pre single_choice, multiple_choice a yes_no otázky s komentármi.
#FD: id=ui.components.questionnaire_panel | triggers=save_questionnaire | inputs=Questionnaire | outputs=list[QuestionAnswer],str

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFrame,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from src.domain.enums import QuestionType
from src.domain.models_wip import QuestionItem, Questionnaire
from src.gui.theme.stylesheet import apply_tooltip
from src.services.wip_state_engine import QuestionAnswer


class QuestionnairePanel(QWidget):
    """Dynamický panel dotazníka s podporou 3 typov otázok a komentárov."""

    save_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tooltips_enabled = True
        self._question_controls: list[tuple[QuestionItem, object, QLineEdit]] = []
        self._build_ui()
        self.save_btn.clicked.connect(self.save_requested.emit)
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

        self.save_btn = QPushButton("Uložiť odpovede", self)
        self.save_btn.setObjectName("primaryButton")
        layout.addWidget(self.save_btn)

    def render_questionnaire(self, questionnaire: Questionnaire | None) -> None:
        """Dynamicky vykreslí prijaté otázky alebo prázdny stav dotazníka."""
        self._question_controls.clear()
        while self.questions_layout.count():
            child = self.questions_layout.takeAt(0)
            if child.widget() is not None:
                child.widget().deleteLater()
        if questionnaire is None or not questionnaire.questions:
            self.title_label.setText("Žiadny aktívny dotazník.")
            return
        self.title_label.setText(questionnaire.title)
        for question in questionnaire.questions:
            self._add_question_widget(question)

    def _add_question_widget(self, question: QuestionItem) -> None:
        box = QFrame(self.container)
        box.setObjectName("panelCard")
        vbox = QVBoxLayout(box)
        vbox.addWidget(QLabel(question.prompt, box))
        control = self._build_choice_control(box, vbox, question)
        comment_edit = QLineEdit(box)
        comment_edit.setPlaceholderText("Vlastný komentár k otázke...")
        apply_tooltip(comment_edit, "Voliteľný doplňujúci komentár k odpovedi.", self._tooltips_enabled)
        vbox.addWidget(comment_edit)
        self.questions_layout.addWidget(box)
        self._question_controls.append((question, control, comment_edit))

    def _build_choice_control(self, box: QFrame, vbox: QVBoxLayout, question: QuestionItem) -> object:
        if question.question_type == QuestionType.YES_NO:
            group = QButtonGroup(box)
            yes_btn = QRadioButton("Áno", box)
            no_btn = QRadioButton("Nie", box)
            group.addButton(yes_btn)
            group.addButton(no_btn)
            vbox.addWidget(yes_btn)
            vbox.addWidget(no_btn)
            return (yes_btn, no_btn)
        if question.question_type == QuestionType.SINGLE_CHOICE:
            group = QButtonGroup(box)
            radios: list[tuple[str, QRadioButton]] = []
            for opt in question.options:
                rb = QRadioButton(opt.label, box)
                group.addButton(rb)
                vbox.addWidget(rb)
                radios.append((opt.option_id, rb))
            return radios
        checks: list[tuple[str, QCheckBox]] = []
        for opt in question.options:
            cb = QCheckBox(opt.label, box)
            vbox.addWidget(cb)
            checks.append((opt.option_id, cb))
        return checks

    def collect_answers(self) -> tuple[list[QuestionAnswer], str]:
        """Zozbiera vybrané odpovede a komentáre zo všetkých otázok."""
        collected: list[QuestionAnswer] = []
        for question, control, comment_edit in self._question_controls:
            comment = comment_edit.text().strip()
            if question.question_type == QuestionType.YES_NO:
                yes_btn, no_btn = control  # type: ignore[misc]
                val = True if yes_btn.isChecked() else (False if no_btn.isChecked() else None)
                collected.append(QuestionAnswer(question_id=question.question_id, yes_no_value=val, comment=comment))
                continue
            pairs: list[tuple[str, object]] = control  # type: ignore[assignment]
            chosen = tuple(opt_id for opt_id, widget in pairs if widget.isChecked())  # type: ignore[attr-defined]
            collected.append(QuestionAnswer(question_id=question.question_id, selected_option_ids=chosen, comment=comment))
        return collected, self.global_comment_edit.text().strip()

    def set_tooltips_enabled(self, enabled: bool) -> None:
        """Nastaví alebo skryje slovenské tooltipy panelu dotazníka."""
        self._tooltips_enabled = enabled
        apply_tooltip(self.global_comment_edit, "Voliteľný globálny komentár k odpovediam dotazníka.", enabled)
        apply_tooltip(self.save_btn, "Uloží odpovede aktívneho dotazníka do .codeup/wip.json.", enabled)
        for _q, _ctrl, comment_edit in self._question_controls:
            apply_tooltip(comment_edit, "Voliteľný doplňujúci komentár k odpovedi.", enabled)
