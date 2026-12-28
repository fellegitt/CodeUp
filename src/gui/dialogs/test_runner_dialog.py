from __future__ import annotations
#FP: [V3|ui:C] | Dialóg priebehu testov zobrazujúci aktuálny test, počty úspešných/neúspešných a odoslanie opravy do AI.
#FD: id=ui.test_runner_dialog | triggers=update_progress,set_finished | inputs=TestProgressEvent,VerifyResult | outputs=send_failed_to_ai_requested,cancel_requested

from typing import TYPE_CHECKING

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.domain.models_patch import TestProgressEvent
from src.gui.theme.icons import get_icon
from src.gui.theme.stylesheet import apply_dark_title_bar, apply_tooltip

if TYPE_CHECKING:
    from src.workflows.verify_workflow import VerifyResult


class TestRunnerDialog(QDialog):
    """Dialóg priebehu všetkých testov v projekte s možnosťou odoslania zlyhaní do AI."""

    send_failed_to_ai_requested = Signal()
    cancel_requested = Signal()

    def __init__(self, show_tooltips: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tooltips_enabled = show_tooltips
        self._running = True
        self._passed_count = 0
        self._failed_count = 0
        self.setWindowTitle("Priebeh testov projektu")
        self.resize(680, 440)
        apply_dark_title_bar(self)
        self._build_ui()
        self.set_tooltips_enabled(show_tooltips)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        self.status_label = QLabel("Spúšťam testy projektu...", self)
        self.current_test_label = QLabel("Aktuálny test: (inicializácia)", self)
        self.current_test_label.setObjectName("mutedLabel")
        self.current_test_label.setWordWrap(True)

        counters = QHBoxLayout()
        counters.setSpacing(16)
        self.passed_label = QLabel("Úspešné: 0", self)
        self.passed_label.setObjectName("successLabel")
        self.failed_label = QLabel("Neúspešné: 0", self)
        self.failed_label.setObjectName("dangerLabel")
        counters.addWidget(self.passed_label)
        counters.addWidget(self.failed_label)
        counters.addStretch(1)

        log_lbl = QLabel("Log zlyhaní:", self)
        self.failure_log_edit = QPlainTextEdit(self)
        self.failure_log_edit.setReadOnly(True)
        self.failure_log_edit.setPlaceholderText("Zatiaľ neboli zaznamenané žiadne zlyhania.")

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.send_to_ai_btn = QToolButton(self)
        self.send_to_ai_btn.setObjectName("primaryButton")
        self.send_to_ai_btn.setIcon(get_icon("fix", color="#FFFFFF"))
        self.send_to_ai_btn.setText("Odoslať neúspešné testy na opravu do AI")
        self.send_to_ai_btn.setToolButtonStyle(self.send_to_ai_btn.toolButtonStyle().ToolButtonTextBesideIcon)
        self.send_to_ai_btn.setEnabled(False)
        self.send_to_ai_btn.clicked.connect(self._on_send_to_ai)

        self.close_btn = QToolButton(self)
        self.close_btn.setObjectName("dangerButton")
        self.close_btn.setIcon(get_icon("cancel", color="#FFFFFF"))
        self.close_btn.setText("Zrušiť")
        self.close_btn.setToolButtonStyle(self.close_btn.toolButtonStyle().ToolButtonTextBesideIcon)
        self.close_btn.clicked.connect(self._on_close_or_cancel)

        btn_row.addStretch(1)
        btn_row.addWidget(self.send_to_ai_btn)
        btn_row.addWidget(self.close_btn)

        layout.addWidget(self.status_label)
        layout.addWidget(self.current_test_label)
        layout.addLayout(counters)
        layout.addWidget(log_lbl)
        layout.addWidget(self.failure_log_edit, 1)
        layout.addLayout(btn_row)

    def update_progress(self, event: TestProgressEvent) -> None:
        """Aktualizuje názov aktuálneho testu, priebežné počítadlá a log zlyhaní."""
        self._passed_count = max(self._passed_count, event.passed_count)
        self._failed_count = max(self._failed_count, event.failed_count)
        if event.current_test:
            self.current_test_label.setText(f"Aktuálny test: {event.current_test}")
        self.passed_label.setText(f"Úspešné: {self._passed_count}")
        self.failed_label.setText(f"Neúspešné: {self._failed_count}")
        if event.failure_log:
            self.failure_log_edit.setPlainText(event.failure_log)

    def set_finished(self, verify_result: VerifyResult | None, error_message: str = "") -> None:
        """Prepne dialóg do ukončeného stavu a povolí odoslanie zlyhaní do AI."""
        self._running = False
        self.close_btn.setObjectName("iconActionBtn")
        self.close_btn.setIcon(get_icon("close"))
        self.close_btn.setText("Zavrieť")
        self.close_btn.style().unpolish(self.close_btn)
        self.close_btn.style().polish(self.close_btn)

        if error_message:
            self.status_label.setText("Beh testov zlyhal.")
            self.failure_log_edit.setPlainText(error_message)
            self.send_to_ai_btn.setEnabled(True)
            return

        if verify_result is None or verify_result.report.passed:
            self.status_label.setText("Všetky testy úspešne prešli.")
            self.current_test_label.setText("Aktuálny test: dokončené")
            self.send_to_ai_btn.setEnabled(False)
            return

        self.status_label.setText("Niektoré testy zlyhali.")
        self.current_test_label.setText("Aktuálny test: dokončené so zlyhaniami")
        if verify_result.report.error_output:
            self.failure_log_edit.setPlainText(verify_result.report.error_output)
        if self._failed_count == 0:
            self._failed_count = max(1, len(verify_result.report.failed_tests))
            self.failed_label.setText(f"Neúspešné: {self._failed_count}")
        self.send_to_ai_btn.setEnabled(True)

    def _on_send_to_ai(self) -> None:
        self.send_failed_to_ai_requested.emit()
        self.accept()

    def _on_close_or_cancel(self) -> None:
        if self._running:
            self.cancel_requested.emit()
            self.reject()
            return
        self.accept()

    def set_tooltips_enabled(self, enabled: bool) -> None:
        """Nastaví alebo skryje slovenské tooltipy ovládacích prvkov dialógu."""
        self._tooltips_enabled = enabled
        apply_tooltip(self.send_to_ai_btn, "Pripraví opravný prompt zo zlyhaných testov a odošle ho do AI.", enabled)
        apply_tooltip(self.close_btn, "Zruší bežiace testy alebo zavrie dialóg priebehu.", enabled)
        apply_tooltip(self.failure_log_edit, "Podrobný výstup a log zlyhaných testov.", enabled)
