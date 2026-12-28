from __future__ import annotations
#FP: [V3|ui:C] | Samostatný panel Testy a konzola v ľavej navigácii s progress barom a počítadlami.
#FD: id=ui.tests_panel | triggers=start_run,update_progress,set_finished,set_console_output | inputs=TestProgressEvent,VerifyResult | outputs=run_requested,cancel_requested,fix_requested

from typing import TYPE_CHECKING

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from src.gui.theme.icons import make_icon_button
from src.gui.theme.stylesheet import apply_tooltip

if TYPE_CHECKING:
    from src.domain.models_patch import TestProgressEvent
    from src.workflows.verify_workflow import VerifyResult


class TestsPanel(QWidget):
    """Karta Testy / Konzola v ľavej navigácii pre živý priebeh testov a aplikácie patchov."""

    run_requested = Signal()
    cancel_requested = Signal()
    fix_requested = Signal()

    def __init__(self, show_tooltips: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tooltips_enabled = show_tooltips
        self._running = False
        self._passed_count = self._failed_count = self._total_count = self._percent = 0
        self._build_ui()
        self.set_tooltips_enabled(show_tooltips)

    def _build_ui(self) -> None:
        # FUNCTION-EXCEPTION: tests_panel_layout
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)
        self.status_label = QLabel("Pripravené na spustenie testov alebo aplikáciu patchu.", self)
        self.current_test_label = QLabel("Aktuálny test: —", self)
        self.current_test_label.setObjectName("mutedLabel")
        self.current_test_label.setWordWrap(True)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setObjectName("wipProgressBar")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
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

        self.console_edit = QPlainTextEdit(self)
        self.console_edit.setObjectName("outputLogEdit")
        self.console_edit.setReadOnly(True)
        self.console_edit.setPlaceholderText("Konzolový výstup z aplikácie patchu a priebehu testov...")

        actions = QHBoxLayout()
        self.run_btn = make_icon_button(self, "play", obj_name="primaryButton", icon_color="#FFFFFF")
        self.cancel_btn = make_icon_button(self, "cancel", obj_name="dangerButton", icon_color="#FFFFFF")
        self.cancel_btn.setEnabled(False)
        self.fix_btn = make_icon_button(self, "fix")
        self.fix_btn.setEnabled(False)
        self.clear_btn = make_icon_button(self, "clear")
        self.run_btn.clicked.connect(self.run_requested.emit)
        self.cancel_btn.clicked.connect(self.cancel_requested.emit)
        self.fix_btn.clicked.connect(self.fix_requested.emit)
        self.clear_btn.clicked.connect(self.clear_console)
        for btn in (self.run_btn, self.cancel_btn, self.fix_btn, self.clear_btn):
            actions.addWidget(btn)
        actions.addStretch(1)

        root.addWidget(self.status_label)
        root.addWidget(self.current_test_label)
        root.addWidget(self.progress_bar)
        root.addLayout(counters)
        root.addWidget(self.console_edit, 1)
        root.addLayout(actions)

    def start_run(self, status_text: str = "Spúšťam testy projektu...") -> None:
        self._running = True
        self._passed_count = self._failed_count = self._total_count = self._percent = 0
        self.status_label.setText(status_text)
        self.current_test_label.setText("Aktuálny test: inicializácia...")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setFormat("0 %")
        self.passed_label.setText("Úspešné: 0")
        self.failed_label.setText("Neúspešné: 0")
        self.percent_label.setText("0 %")
        self.run_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.fix_btn.setEnabled(False)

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
            self.console_edit.setPlainText(event.failure_log)

    def set_finished(self, verify_result: VerifyResult | None, error_message: str = "") -> None:
        self._running = False
        self.run_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)
        done = self._passed_count + self._failed_count
        fmt = f"100 % ({done} / {self._total_count})" if self._total_count > 0 else "100 %"
        self.progress_bar.setFormat(fmt)
        self.percent_label.setText(fmt)
        if error_message:
            self.status_label.setText("Beh testov zlyhal.")
            self.current_test_label.setText("Aktuálny test: chyba")
            self.console_edit.setPlainText(error_message)
            self.fix_btn.setEnabled(True)
            return
        if verify_result is None or verify_result.report.passed:
            self.status_label.setText("Všetky testy úspešne prešli.")
            self.current_test_label.setText("Aktuálny test: dokončené")
            self.fix_btn.setEnabled(False)
            return
        self.status_label.setText("Niektoré testy zlyhali.")
        self.current_test_label.setText("Aktuálny test: dokončené so zlyhaniami")
        if self._failed_count == 0:
            self._failed_count = max(1, len(verify_result.report.failed_tests))
            self.failed_label.setText(f"Neúspešné: {self._failed_count}")
        if verify_result.report.error_output:
            self.console_edit.setPlainText(verify_result.report.error_output)
        self.fix_btn.setEnabled(True)

    def set_console_output(self, text: str, *, failed: bool = False, summary: str = "") -> None:
        self.console_edit.setPlainText(text)
        self.fix_btn.setEnabled(failed)
        if summary:
            self.status_label.setText(summary)

    def append_console_line(self, line: str) -> None:
        self.console_edit.appendPlainText(line)

    def set_counts(self, passed: int, failed: int) -> None:
        self._passed_count, self._failed_count = max(0, passed), max(0, failed)
        self.passed_label.setText(f"Úspešné: {self._passed_count}")
        self.failed_label.setText(f"Neúspešné: {self._failed_count}")

    def clear_console(self) -> None:
        self.console_edit.clear()

    def set_tooltips_enabled(self, enabled: bool) -> None:
        self._tooltips_enabled = enabled
        for w, tip in (
            (self.progress_bar, "Priebeh behu testov v percentách."),
            (self.console_edit, "Konzolový výstup aplikácie patchu a testov."),
            (self.run_btn, "Spustiť testy projektu."),
            (self.cancel_btn, "Zrušiť bežiace testy."),
            (self.fix_btn, "Pripraviť opravný prompt pre zlyhané testy."),
            (self.clear_btn, "Vymazať konzolový výstup."),
        ):
            apply_tooltip(w, tip, enabled)
