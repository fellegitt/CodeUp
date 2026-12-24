from __future__ import annotations
#FP: [V3|ui:C] | Dvojkartový dialóg Inštrukcie s kartami Coding Rules a Inštrukcie.
#FD: id=ui.instructions_dialog | triggers=result_payload,reset_rules | inputs=rules_text,instructions_text,show_tooltips | outputs=InstructionsDialogResult

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QMessageBox,
    QPlainTextEdit,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.domain.result import Result
from src.gui.theme.icons import get_icon
from src.gui.theme.stylesheet import apply_tooltip


@dataclass(frozen=True, slots=True)
class InstructionsDialogResult:
    """Výsledok uložený z dvojkartového dialógu Inštrukcie."""

    rules_text: str


class InstructionsDialog(QDialog):
    """Dialóg s dvoma kartami: Coding Rules a Inštrukcie."""

    def __init__(
        self,
        rules_text: str,
        instructions_text: str = "",
        show_tooltips: bool = True,
        on_reset_rules: Callable[[], Result[str]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Inštrukcie")
        self.resize(760, 580)
        self._on_reset_rules = on_reset_rules
        self._result: InstructionsDialogResult | None = None
        self._build_ui(rules_text, instructions_text)
        self._apply_tooltips(show_tooltips)

    def _build_ui(self, rules_text: str, instructions_text: str) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        self.tabs = QTabWidget(self)

        rules_tab = QWidget(self.tabs)
        rules_layout = QVBoxLayout(rules_tab)
        self.rules_edit = QPlainTextEdit(rules_tab)
        self.rules_edit.setPlainText(rules_text)
        rules_layout.addWidget(self.rules_edit, 1)
        self.tabs.addTab(rules_tab, "Coding Rules")

        instr_tab = QWidget(self.tabs)
        instr_layout = QVBoxLayout(instr_tab)
        self.instructions_edit = QPlainTextEdit(instr_tab)
        self.instructions_edit.setReadOnly(True)
        self.instructions_edit.setPlainText(
            instructions_text.strip() or "Žiadne doplňujúce inštrukcie projektu nie sú k dispozícii."
        )
        instr_layout.addWidget(self.instructions_edit, 1)
        self.tabs.addTab(instr_tab, "Inštrukcie")

        layout.addWidget(self.tabs, 1)
        layout.addLayout(self._build_buttons())

    def _build_buttons(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self.reset_btn = QToolButton(self)
        self.reset_btn.setText("Obnoviť predvolené pravidlá")
        self.reset_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.reset_btn.setIcon(get_icon("reset"))
        self.reset_btn.setAutoRaise(True)
        self.reset_btn.clicked.connect(self._handle_reset)

        self.close_btn = QToolButton(self)
        self.close_btn.setText("Zavrieť")
        self.close_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.close_btn.setIcon(get_icon("close"))
        self.close_btn.setAutoRaise(True)
        self.close_btn.clicked.connect(self.reject)

        self.save_btn = QToolButton(self)
        self.save_btn.setText("Uložiť Coding Rules")
        self.save_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.save_btn.setIcon(get_icon("check", color="#FFFFFF"))
        self.save_btn.setObjectName("primaryButton")
        self.save_btn.clicked.connect(self._handle_save)

        row.addWidget(self.reset_btn)
        row.addStretch(1)
        row.addWidget(self.close_btn)
        row.addWidget(self.save_btn)
        return row

    def _apply_tooltips(self, enabled: bool) -> None:
        apply_tooltip(self.tabs, "Prepínanie medzi kartami Coding Rules a Inštrukcie.", enabled)
        apply_tooltip(self.rules_edit, "Editovateľné Coding Rules projektu.", enabled)
        apply_tooltip(self.instructions_edit, "Prehľad aktívnych inštrukcií projektu.", enabled)
        apply_tooltip(self.reset_btn, "Obnoví text Coding Rules na predvolenú šablónu.", enabled)
        apply_tooltip(self.close_btn, "Zavrie dialóg bez uloženia zmien.", enabled)
        apply_tooltip(self.save_btn, "Uloží upravené Coding Rules do projektu.", enabled)

    def _handle_reset(self) -> None:
        if self._on_reset_rules is None:
            return
        res = self._on_reset_rules()
        if res.is_ok:
            self.rules_edit.setPlainText(res.unwrap())

    def _handle_save(self) -> None:
        text = self.rules_edit.toPlainText()
        if not text.strip():
            QMessageBox.warning(self, "Neplatné pravidlá", "Coding Rules nesmú byť prázdne.")
            return
        self._result = InstructionsDialogResult(rules_text=text)
        self.accept()

    def result_payload(self) -> InstructionsDialogResult | None:
        """Vráti uložený obsah Coding Rules alebo None pri zrušení."""
        return self._result
