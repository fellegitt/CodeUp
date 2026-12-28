from __future__ import annotations
#FP: [V3|ui:C] | Moderný icon-only dialóg priebehu testov s odoslaním opravy do AI.
#FD: id=ui.test_runner_dialog | triggers=update_progress,set_finished | inputs=TestProgressEvent,VerifyResult | outputs=send_failed_to_ai_requested,cancel_requested

from typing import TYPE_CHECKING

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar, QVBoxLayout, QWidget

from src.domain.models_patch import TestProgressEvent
from src.gui.theme.icons import get_icon, make_icon_button
from src.gui.theme.stylesheet import apply_dark_title_bar, apply_tooltip

if TYPE_CHECKING:
    from src.workflows.verify_workflow import VerifyResult


class TestRunnerDialog(QDialog):
    """Dialóg priebehu všetkých testov v projekte s icon-only akciami."""

    send_failed_to_ai_requested = Signal()
    cancel_requested = Signal()

    def __init__(self, show_tooltips: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tooltips_enabled, self._running = show_tooltips, True
        self._passed_count = self._failed_count = self._total_count = self._percent = 0
        self.setWindowTitle("Priebeh testov")
        self.resize(660, 420)
        apply_dark_title_bar(self)
        self._build_ui()
        self.set_tooltips_enabled(show_tooltips)

    def _build_ui(self) -> None:
        # FUNCTION-EXCEPTION: test_runner_dialog_layout
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)
        self.status_label = QLabel("Spúšťam testy projektu...", self)
        self.current_test_label = QLabel("Aktuálny test: (inicializácia)", self)
        self.current_test_label.setObjectName("mutedLabel")
        self.current_test_label.setWordWrap(True)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setObjectName("wipProgressBar")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setFormat("0 %")

        counters = QHBoxLayout()
        self.passed_label = QLabel("Úspešné: 0", self)
        self.passed_label.setObjectName("successLabel")
        self.failed_label = QLabel("Neúspešné: 0", self)
        self.failed_label.setObjectName("dangerLabel")
        self.percent_label = QLabel("0 %", self)
        self.percent_label.setObjectName("mutedLabel")
        counters.addWidget(self.passed_label)
        counters.addWidget(self.failed_label)
        counters.addStretch(1)
        counters.addWidget(self.percent_label)

        self.failure_log_edit = QPlainTextEdit(self)
        self.failure_log_edit.setReadOnly(True)
        self.failure_log_edit.setPlaceholderText("Log zlyhaní testov...")

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.send_to_ai_btn = make_icon_button(self, "fix", obj_name="primaryButton", icon_color="#FFFFFF")
        self.send_to_ai_btn.setEnabled(False)
        self.send_to_ai_btn.clicked.connect(lambda: (self.send_failed_to_ai_requested.emit(), self.accept()))
        self.close_btn = make_icon_button(self, "cancel", obj_name="dangerButton", icon_color="#FFFFFF")
        self.close_btn.clicked.connect(self._on_close_or_cancel)
        btn_row.addWidget(self.send_to_ai_btn)
        btn_row.addWidget(self.close_btn)

        layout.addWidget(self.status_label)
        layout.addWidget(self.current_test_label)
        layout.addWidget(self.progress_bar)
        layout.addLayout(counters)
        layout.addWidget(self.failure_log_edit, 1)
        layout.addLayout(btn_row)

    def update_progress(self, event: TestProgressEvent) -> None:
        self._passed_count = max(self._passed_count, event.passed_count)
        self._failed_count = max(self._failed_count, event.failed_count)
        self._total_count = max(self._total_count, event.total_count)
        done = self._passed_count + self._failed_count
        if event.percent > 0:
            self._percent = max(self._percent, min(100, event.percent))
        elif self._total_count > 0:
            self._percent = max(self._percent, min(100, int(round((done / self._total_count) * 100))))
        if self._total_count > 0 or self._percent > 0:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(self._percent)
            fmt = f"{self._percent} % ({done} / {self._total_count})" if self._total_count > 0 else f"{self._percent} %"
            self.progress_bar.setFormat(fmt)
            self.percent_label.setText(fmt)
        if event.current_test:
            self.current_test_label.setText(f"Aktuálny test: {event.current_test}")
        self.passed_label.setText(f"Úspešné: {self._passed_count}")
        self.failed_label.setText(f"Neúspešné: {self._failed_count}")
        if event.failure_log:
            self.failure_log_edit.setPlainText(event.failure_log)

    def set_finished(self, verify_result: VerifyResult | None, error_message: str = "") -> None:
        self._running = False
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)
        done = self._passed_count + self._failed_count
        fmt = f"100 % ({done} / {self._total_count})" if self._total_count > 0 else "100 %"
        self.progress_bar.setFormat(fmt)
        self.percent_label.setText(fmt)
        self.close_btn.setObjectName("iconActionBtn")
        self.close_btn.setIcon(get_icon("close"))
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

    def _on_close_or_cancel(self) -> None:
        if self._running:
            self.cancel_requested.emit()
            self.reject()
            return
        self.accept()

    def set_tooltips_enabled(self, enabled: bool) -> None:
        self._tooltips_enabled = enabled
        apply_tooltip(self.send_to_ai_btn, "Odoslať neúspešné testy na opravu do AI.", enabled)
        apply_tooltip(self.close_btn, "Zrušiť bežiace testy / Zavrieť dialóg.", enabled)
        apply_tooltip(self.failure_log_edit, "Podrobný výstup a log zlyhaných testov.", enabled)
