from __future__ import annotations
#FP: [V3|ui:C] | Jednotný dialóg po kole: TL;DR, testy, varovanie na tests/, otázky AI, nápady a akcie.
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
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.gui.theme.icons import get_icon
from src.gui.theme.stylesheet import apply_tooltip


@dataclass(frozen=True, slots=True)
class ReviewQuestion:
    question_id: str
    prompt: str
    question_type: str = "single"  # single | multiple | yes_no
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
class ReviewQuestionAnswer:
    question_id: str
    values: tuple[str, ...]
    comment: str


@dataclass(frozen=True, slots=True)
class ReviewIdeaDecision:
    idea_id: str
    action: str  # approve | priority | reject | skip
    reason: str


@dataclass(frozen=True, slots=True)
class TurnReviewDecision:
    outcome: str  # continue | stop | rollback
    new_prompt: str
    answers: tuple[ReviewQuestionAnswer, ...]
    idea_decisions: tuple[ReviewIdeaDecision, ...]


def sort_ideas_for_review(ideas: Sequence[ReviewIdea]) -> tuple[ReviewIdea, ...]:
    # Nápady kategórie ZJEDNODUSENIE musia byť vždy zoradené ako prvé.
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
    # Jediný dialóg po kole pre krokový režim a zastavený Auto režim (Enter platí len v dialógu).

    def __init__(
        self,
        data: TurnReviewInput,
        show_tooltips: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Súhrn kola")
        self.resize(820, 640)
        self._data = data
        self._show_tooltips = show_tooltips
        self._question_widgets: list[_QuestionWidgets] = []
        self._idea_widgets: list[_IdeaWidgets] = []
        self._decision: TurnReviewDecision | None = None
        self._build_ui()
        self._apply_tooltips(show_tooltips)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(8)
        root.addWidget(self._build_top_summary())
        root.addWidget(self._build_middle_scroll(), 1)
        root.addLayout(self._build_bottom_bar())

    def _build_top_summary(self) -> QFrame:
        box = QFrame(self)
        box.setObjectName("panelCard")
        vbox = QVBoxLayout(box)
        vbox.addWidget(QLabel(f"TL;DR: {self._data.summary or 'Bez súhrnu.'}", box))
        t_status = "PASS" if self._data.tests_passed else "FAIL"
        details = f" | {self._data.test_details}" if self._data.test_details else ""
        vbox.addWidget(QLabel(f"Testy: {t_status}{details}", box))
        if self._data.closed_tasks:
            vbox.addWidget(QLabel("Reálne uzavreté úlohy: " + ", ".join(self._data.closed_tasks), box))
        if self._data.test_file_warnings:
            warn = QLabel("UPOZORNENIE NA ZMENU TESTOV: " + " | ".join(self._data.test_file_warnings), box)
            warn.setStyleSheet("color: #FFFFFF; background-color: #8A2C2C; padding: 6px; border-radius: 4px;")
            warn.setWordWrap(True)
            vbox.addWidget(warn)
        if self._data.stagnation_rounds > 0 or self._data.diagnostics:
            extra = f"Stagnácia: {self._data.stagnation_rounds} kôl"
            if self._data.diagnostics:
                extra += f" | Diagnostika: {self._data.diagnostics}"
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
        if q.question_type == "yes_no":
            grp = QButtonGroup(card)
            for label in ("Áno", "Nie"):
                rb = QRadioButton(label, card)
                grp.addButton(rb)
                vbox.addWidget(rb)
                opts.append((label, rb))
        elif q.question_type == "multiple":
            for opt in q.options:
                cb = QCheckBox(opt, card)
                vbox.addWidget(cb)
                opts.append((opt, cb))
        else:
            grp = QButtonGroup(card)
            for opt in q.options:
                rb = QRadioButton(opt, card)
                grp.addButton(rb)
                vbox.addWidget(rb)
                opts.append((opt, rb))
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
        combo.addItem("Preskočiť", "skip")
        combo.addItem("Schváliť", "approve")
        combo.addItem("Priorita", "priority")
        combo.addItem("Zamietnuť", "reject")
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
        self.new_prompt_edit.setMaximumHeight(72)
        self.new_prompt_edit.setPlaceholderText("Nový prompt pre ďalšie kolo (voliteľné)...")
        col.addWidget(self.new_prompt_edit)
        btns = QHBoxLayout()
        self.rollback_btn = QToolButton(self)
        self.rollback_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.rollback_btn.setIcon(get_icon("undo"))
        self.rollback_btn.setText("Rollback")
        self.rollback_btn.clicked.connect(lambda: self._finish("rollback"))

        self.stop_btn = QToolButton(self)
        self.stop_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.stop_btn.setIcon(get_icon("close"))
        self.stop_btn.setText("Zastaviť")
        self.stop_btn.clicked.connect(lambda: self._finish("stop"))

        self.continue_btn = QToolButton(self)
        self.continue_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.continue_btn.setIcon(get_icon("play", color="#FFFFFF"))
        self.continue_btn.setObjectName("primaryButton")
        self.continue_btn.setText("Pokračovať")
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
        apply_tooltip(self.new_prompt_edit, "Voliteľná požiadavka pre ďalšie kolo.", enabled)
        apply_tooltip(self.rollback_btn, "Vráti poslednú pracovnú transakciu (history.jsonl ostane zachované).", enabled)
        apply_tooltip(self.stop_btn, "Zastaví cyklus bez zostavenia ďalšieho balíka.", enabled)
        apply_tooltip(self.continue_btn, "Uloží odpovede a pokračuje ďalším kolom (Enter).", enabled)

    def _finish(self, outcome: str) -> None:
        answers = tuple(
            ReviewQuestionAnswer(
                question_id=qw.question.question_id,
                values=tuple(lbl for lbl, w in qw.option_widgets if w.isChecked()),
                comment=qw.comment_edit.text().strip(),
            )
            for qw in self._question_widgets
        )
        ideas = tuple(
            ReviewIdeaDecision(
                idea_id=iw.idea.idea_id,
                action=str(iw.action_combo.currentData()),
                reason=iw.reason_edit.text().strip(),
            )
            for iw in self._idea_widgets
        )
        self._decision = TurnReviewDecision(
            outcome=outcome,
            new_prompt=self.new_prompt_edit.toPlainText().strip(),
            answers=answers,
            idea_decisions=ideas,
        )
        self.accept()

    def decision_payload(self) -> TurnReviewDecision | None:
        return self._decision
