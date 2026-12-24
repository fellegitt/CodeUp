from __future__ import annotations
#FP: [V3|ui:C] | Dialóg pre priamu editáciu Coding Rules, limitov tokenov/súborov, tooltipov a príkazov projektu.
#FD: id=ui.rules_editor | triggers=result_payload,reset_rules | inputs=ProjectProfile,rules_text,show_tooltips | outputs=RulesEditorResult

import shlex
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.gui.theme.icons import get_icon

from src.domain.constants import CODING_RULES_COUNT, MAX_FILES, MAX_TOKENS_PER_FILE
from src.domain.models_project import ProjectProfile
from src.domain.result import Result
from src.gui.theme.stylesheet import apply_tooltip


@dataclass(frozen=True, slots=True)
class RulesEditorResult:
    """Výsledné hodnoty uložené používateľom v editore pravidiel."""

    rules_text: str
    max_tokens_per_file: int
    max_files: int
    show_tooltips: bool
    test_command: tuple[str, ...]
    lint_command: tuple[str, ...]


def _strip_outer_quotes(token: str) -> str:
    if len(token) >= 2 and token[0] == token[-1] and token[0] in {'"', "'"}:
        return token[1:-1]
    return token


def _parse_command_text(raw: str) -> tuple[str, ...]:
    clean = raw.strip()
    if not clean:
        return ()
    return tuple(_strip_outer_quotes(part) for part in shlex.split(clean, posix=False))


class RulesEditorDialog(QDialog):
    """Dialóg na úpravu Coding Rules, limitov kontextu, tooltipov a príkazov projektu."""

    def __init__(
        self,
        profile: ProjectProfile,
        rules_text: str,
        show_tooltips: bool = True,
        on_reset_rules: Callable[[], Result[str]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Pravidlá a nastavenia projektu")
        self.resize(720, 620)
        self._on_reset_rules = on_reset_rules
        self._result: RulesEditorResult | None = None
        self._build_ui(profile, rules_text, show_tooltips)
        self._apply_tooltips(show_tooltips)

    def _build_ui(self, profile: ProjectProfile, rules_text: str, show_tooltips: bool) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.addWidget(QLabel(f"{CODING_RULES_COUNT} Coding Rules (Markdown):", self))
        self.rules_edit = QPlainTextEdit(self)
        self.rules_edit.setPlainText(rules_text)
        layout.addWidget(self.rules_edit, 1)
        layout.addLayout(self._build_form_layout(profile, show_tooltips))
        layout.addLayout(self._build_button_row())

    def _build_form_layout(self, profile: ProjectProfile, show_tooltips: bool) -> QFormLayout:
        form = QFormLayout()
        self.max_tokens_spin = QSpinBox(self)
        self.max_tokens_spin.setRange(1000, 500000)
        self.max_tokens_spin.setSingleStep(1000)
        self.max_tokens_spin.setValue(profile.limits.max_tokens_per_file or MAX_TOKENS_PER_FILE)
        form.addRow("Max. tokenov na súbor:", self.max_tokens_spin)
        self.max_files_spin = QSpinBox(self)
        self.max_files_spin.setRange(1, 100)
        self.max_files_spin.setValue(profile.limits.max_files or MAX_FILES)
        form.addRow("Max. súborov v jednej časti:", self.max_files_spin)
        self.test_cmd_edit = QLineEdit(" ".join(profile.commands.test_command), self)
        form.addRow("Príkaz pre testy:", self.test_cmd_edit)
        self.lint_cmd_edit = QLineEdit(" ".join(profile.commands.lint_command), self)
        form.addRow("Príkaz pre lint:", self.lint_cmd_edit)
        self.tooltips_check = QCheckBox("Zobrazovať slovenské tooltipy v GUI", self)
        self.tooltips_check.setChecked(show_tooltips)
        self.tooltips_check.toggled.connect(self._apply_tooltips)
        form.addRow("Tooltipy:", self.tooltips_check)
        return form

    def _build_button_row(self) -> QHBoxLayout:
        btn_row = QHBoxLayout()
        self.reset_btn = QToolButton(self)
        self.reset_btn.setText("Obnoviť predvolené pravidlá")
        self.reset_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.reset_btn.setIcon(get_icon("reset"))
        self.reset_btn.setAutoRaise(True)
        self.reset_btn.clicked.connect(self._handle_reset)
        self.cancel_btn = QToolButton(self)
        self.cancel_btn.setText("Zrušiť")
        self.cancel_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.cancel_btn.setIcon(get_icon("close"))
        self.cancel_btn.setAutoRaise(True)
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn = QToolButton(self)
        self.save_btn.setText("Uložiť nastavenia")
        self.save_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.save_btn.setIcon(get_icon("check", color="#FFFFFF"))
        self.save_btn.setObjectName("primaryButton")
        self.save_btn.clicked.connect(self._handle_save)
        btn_row.addWidget(self.reset_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.save_btn)
        return btn_row

    def _apply_tooltips(self, enabled: bool) -> None:
        apply_tooltip(self.rules_edit, f"Priama editácia {CODING_RULES_COUNT} Coding Rules prikladaných do promptov.", enabled)
        apply_tooltip(self.max_tokens_spin, "Maximálny odhadovaný počet tokenov v jednom súbore prompt_XX.txt.", enabled)
        apply_tooltip(self.max_files_spin, "Maximálny počet súborov zabalených do jedného výstupného promptu.", enabled)
        apply_tooltip(self.test_cmd_edit, "Príkaz spúšťaný akciou Run Tests (napr. pytest -q).", enabled)
        apply_tooltip(self.lint_cmd_edit, "Voliteľný lint príkaz spúšťaný po testoch (napr. ruff check src).", enabled)
        apply_tooltip(self.tooltips_check, "Globálne zapnutie alebo vypnutie slovenských tooltipov v rozhraní.", enabled)
        apply_tooltip(self.reset_btn, f"Obnoví text {CODING_RULES_COUNT} Coding Rules na predvolenú šablónu projektu.", enabled)
        apply_tooltip(self.cancel_btn, "Zavrie dialóg bez uloženia zmien.", enabled)
        apply_tooltip(self.save_btn, "Uloží upravené pravidlá, limity a príkazy do konfigurácie projektu.", enabled)

    def _handle_reset(self) -> None:
        if self._on_reset_rules is None:
            return
        res = self._on_reset_rules()
        if res.is_ok:
            self.rules_edit.setPlainText(res.unwrap())

    def _handle_save(self) -> None:
        rules_text = self.rules_edit.toPlainText()
        if not rules_text.strip():
            QMessageBox.warning(self, "Neplatné pravidlá", "Coding Rules nesmú byť prázdne.")
            return
        try:
            test_cmd = _parse_command_text(self.test_cmd_edit.text())
            lint_cmd = _parse_command_text(self.lint_cmd_edit.text())
        except ValueError as exc:
            QMessageBox.warning(self, "Neplatný príkaz", f"Príkaz obsahuje neuzavreté úvodzovky: {exc}")
            return
        self._result = RulesEditorResult(
            rules_text=rules_text,
            max_tokens_per_file=int(self.max_tokens_spin.value()),
            max_files=int(self.max_files_spin.value()),
            show_tooltips=bool(self.tooltips_check.isChecked()),
            test_command=test_cmd,
            lint_command=lint_cmd,
        )
        self.accept()

    def result_payload(self) -> RulesEditorResult | None:
        """Vráti uložené nastavenia alebo None, ak bol dialóg zrušený."""
        return self._result
