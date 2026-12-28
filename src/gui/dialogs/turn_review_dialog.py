from __future__ import annotations
#FP: [V3|ui:C] | Moderný icon-only dialóg po kole: TL;DR, testy, varovanie na tests/, otázky AI, nápady a akcie.
#FD: id=ui.turn_review_dialog | triggers=decision_payload,sort_ideas | inputs=TurnReviewInput | outputs=TurnReviewDecision

from collections.abc import Sequence
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from src.domain.models_wip import ReviewIdeaDecision, ReviewQuestionAnswer
from src.gui.theme.icons import make_icon_button
from src.gui.theme.stylesheet import apply_dark_title_bar, apply_tooltip


@dataclass(frozen=True, slots=True)
class ReviewQuestion:
    question_id: str
    prompt: str
    question_type: str = "single"
    options: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ReviewIdea:
    idea_id: str
    category: str
    title: str
    description: str


@dataclass(frozen=True, slots=True)
class TurnReviewInput:
    summary: str
    tests_passed: bool
    test_details: str = ""
    closed_tasks: tuple[str, ...] = ()
    test_file_warnings: tuple[str, ...] = ()
    stagnation_rounds: int = 0
    diagnostics: str = ""
    questions: tuple[ReviewQuestion, ...] = ()
    ideas: tuple[ReviewIdea, ...] = ()


@dataclass(frozen=True, slots=True)
class TurnReviewDecision:
    outcome: str
    new_prompt: str
    answers: tuple[ReviewQuestionAnswer, ...]
    idea_decisions: tuple[ReviewIdeaDecision, ...]


def sort_ideas_for_review(ideas: Sequence[ReviewIdea]) -> tuple[ReviewIdea, ...]:
    return tuple(sorted(ideas, key=lambda item: (0 if item.category.upper() == "ZJEDNODUSENIE" else 1, item.title)))


@dataclass(frozen=True, slots=True)
class _QuestionWidgets:
    question: ReviewQuestion
    comment_edit: QLineEdit
    option_widgets: tuple[tuple[str, QRadioButton | QCheckBox], ...]


@dataclass(frozen=True, slots=True)
class _IdeaWidgets:
    idea: ReviewIdea
    action_combo: QComboBox
    reason_edit: QLineEdit


class TurnReviewDialog(QDialog):
    """Jediný icon-only dialóg po kole pre krokový režim a zastavený Auto režim."""

    def __init__(self, data: TurnReviewInput, show_tooltips: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Súhrn kola")
        self.resize(800, 620)
        apply_dark_title_bar(self)
        self._data, self._decision = data, None
        self._question_widgets: list[_QuestionWidgets] = []
        self._idea_widgets: list[_IdeaWidgets] = []
        self._build_ui()
        self._apply_tooltips(show_tooltips)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)
        root.addWidget(self._build_top_summary())
        root.addWidget(self._build_middle_scroll(), 1)
        root.addLayout(self._build_bottom_bar())

    def _build_top_summary(self) -> QFrame:
        box = QFrame(self)
        box.setObjectName("panelCard")
        vbox = QVBoxLayout(box)
        vbox.addWidget(QLabel(f"TL;DR: {self._data.summary or 'Bez súhrnu.'}", box))
        details = f" | {self._data.test_details}" if self._data.test_details else ""
        vbox.addWidget(QLabel(f"Testy: {'PASS' if self._data.tests_passed else 'FAIL'}{details}", box))
        if self._data.closed_tasks:
            vbox.addWidget(QLabel("Reálne uzavreté úlohy: " + ", ".join(self._data.closed_tasks), box))
        if self._data.test_file_warnings:
            warn = QLabel("UPOZORNENIE NA ZMENU TESTOV: " + " | ".join(self._data.test_file_warnings), box)
            warn.setStyleSheet("color: #FFFFFF; background-color: #8A2C2C; padding: 6px; border-radius: 6px;")
            warn.setWordWrap(True)
            vbox.addWidget(warn)
        if self._data.stagnation_rounds > 0 or self._data.diagnostics:
            extra = f"Stagnácia: {self._data.stagnation_rounds} kôl" + (f" | Diagnostika: {self._data.diagnostics}" if self._data.diagnostics else "")
            vbox.addWidget(QLabel(extra, box))
        return box

    def _build_middle_scroll(self) -> QScrollArea:
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        inner = QWidget(scroll)
        vbox = QVBoxLayout(inner)
        vbox.setAlignment(Qt.AlignmentFlag.AlignTop)
        for q in self._data.questions:
            vbox.addWidget(self._build_question_card(q, inner))
        for idea in sort_ideas_for_review(self._data.ideas):
            vbox.addWidget(self._build_idea_card(idea, inner))
        if not self._data.questions and not self._data.ideas:
            vbox.addWidget(QLabel("Žiadne otázky ani nápady z tohto kola.", inner))
        scroll.setWidget(inner)
        return scroll

    def _build_question_card(self, q: ReviewQuestion, parent: QWidget) -> QFrame:
        card = QFrame(parent)
        card.setObjectName("panelCard")
        vbox = QVBoxLayout(card)
        vbox.addWidget(QLabel(f"Otázka: {q.prompt}", card))
        opts: list[tuple[str, QRadioButton | QCheckBox]] = []
        labels = ("Áno", "Nie") if q.question_type == "yes_no" else q.options
        grp = None if q.question_type == "multiple" else QButtonGroup(card)
        for lbl in labels:
            w: QRadioButton | QCheckBox = QCheckBox(lbl, card) if grp is None else QRadioButton(lbl, card)
            if grp is not None:
                grp.addButton(w)
            vbox.addWidget(w)
            opts.append((lbl, w))
        comment = QLineEdit(card)
        comment.setPlaceholderText("Komentár k otázke...")
        vbox.addWidget(comment)
        self._question_widgets.append(_QuestionWidgets(q, comment, tuple(opts)))
        return card

    def _build_idea_card(self, idea: ReviewIdea, parent: QWidget) -> QFrame:
        card = QFrame(parent)
        card.setObjectName("panelCard")
        vbox = QVBoxLayout(card)
        vbox.addWidget(QLabel(f"[{idea.category}] {idea.title}", card))
        desc = QLabel(idea.description, card)
        desc.setWordWrap(True)
        vbox.addWidget(desc)
        row = QHBoxLayout()
        combo = QComboBox(card)
        for text, code in (("Preskočiť", "skip"), ("Schváliť", "approve"), ("Priorita", "priority"), ("Zamietnuť", "reject")):
            combo.addItem(text, code)
        reason = QLineEdit(card)
        reason.setPlaceholderText("Dôvod alebo poznámka...")
        row.addWidget(combo)
        row.addWidget(reason, 1)
        vbox.addLayout(row)
        self._idea_widgets.append(_IdeaWidgets(idea, combo, reason))
        return card

    def _build_bottom_bar(self) -> QVBoxLayout:
        col = QVBoxLayout()
        self.new_prompt_edit = QPlainTextEdit(self)
        self.new_prompt_edit.setMaximumHeight(68)
        self.new_prompt_edit.setPlaceholderText("Nový prompt pre ďalšie kolo (voliteľné)...")
        col.addWidget(self.new_prompt_edit)
        btns = QHBoxLayout()
        self.rollback_btn = make_icon_button(self, "undo", obj_name="dangerButton", icon_color="#FFFFFF")
        self.rollback_btn.clicked.connect(lambda: self._finish("rollback"))
        self.stop_btn = make_icon_button(self, "close")
        self.stop_btn.clicked.connect(lambda: self._finish("stop"))
        self.continue_btn = make_icon_button(self, "play", obj_name="primaryButton", icon_color="#FFFFFF", icon_size=20)
        self.continue_btn.clicked.connect(lambda: self._finish("continue"))
        btns.addWidget(self.rollback_btn)
        btns.addStretch(1)
        btns.addWidget(self.stop_btn)
        btns.addWidget(self.continue_btn)
        col.addLayout(btns)
        return col

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not self.new_prompt_edit.hasFocus():
            self._finish("continue")
            return
        super().keyPressEvent(event)

    def _apply_tooltips(self, enabled: bool) -> None:
        for w, tip in (
            (self.new_prompt_edit, "Voliteľná požiadavka pre ďalšie kolo."),
            (self.rollback_btn, "Rollback: vráti poslednú transakciu (history.jsonl ostane zachované)."),
            (self.stop_btn, "Zastaviť cyklus bez ďalšieho balíka."),
            (self.continue_btn, "Pokračovať ďalším kolom (Enter)."),
        ):
            apply_tooltip(w, tip, enabled)

    def _finish(self, outcome: str) -> None:
        answers = tuple(
            ReviewQuestionAnswer(qw.question.question_id, tuple(lbl for lbl, w in qw.option_widgets if w.isChecked()), qw.comment_edit.text().strip())
            for qw in self._question_widgets
        )
        ideas = tuple(
            ReviewIdeaDecision(iw.idea.idea_id, str(iw.action_combo.currentData()), iw.reason_edit.text().strip())
            for iw in self._idea_widgets
        )
        self._decision = TurnReviewDecision(outcome, self.new_prompt_edit.toPlainText().strip(), answers, ideas)
        self.accept()

    def decision_payload(self) -> TurnReviewDecision | None:
        return self._decision
