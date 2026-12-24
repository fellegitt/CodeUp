from __future__ import annotations
#FP: [V3|ui:C] | Dialóg Nastavenia pre konfiguráciu URL odkazov Gemini a AI Studio a globálnych tooltipov.
#FD: id=ui.settings_dialog | triggers=result_payload | inputs=StoredProjectConfig | outputs=SettingsDialogResult

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.gui.theme.icons import get_icon
from src.gui.theme.stylesheet import apply_tooltip
from src.repositories.config_repo import StoredProjectConfig


@dataclass(frozen=True, slots=True)
class SettingsDialogResult:
    """Výsledné hodnoty uložené používateľom v dialógu Nastavenia."""

    gemini_url: str
    ai_studio_url: str
    show_tooltips: bool


def _is_valid_http_url(url: str) -> bool:
    lowered = url.strip().lower()
    return lowered.startswith("https://") or lowered.startswith("http://")


class SettingsDialog(QDialog):
    """Dialóg Nastavenia s editovateľnými URL odkazmi pre Gemini a AI Studio."""

    def __init__(self, config: StoredProjectConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Nastavenia")
        self.resize(540, 220)
        self._result: SettingsDialogResult | None = None
        self._build_ui(config)
        self._apply_tooltips(config.show_tooltips)

    def _build_ui(self, config: StoredProjectConfig) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        form = QFormLayout()
        self.gemini_url_edit = QLineEdit(config.gemini_url, self)
        self.ai_studio_url_edit = QLineEdit(config.ai_studio_url, self)
        self.tooltips_check = QCheckBox("Zobrazovať slovenské tooltipy v GUI", self)
        self.tooltips_check.setChecked(config.show_tooltips)
        self.tooltips_check.toggled.connect(self._apply_tooltips)
        form.addRow("URL odkaz pre Gemini:", self.gemini_url_edit)
        form.addRow("URL odkaz pre AI Studio:", self.ai_studio_url_edit)
        form.addRow("Tooltipy:", self.tooltips_check)
        layout.addLayout(form)
        layout.addStretch(1)
        layout.addLayout(self._build_buttons())

    def _build_buttons(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addStretch(1)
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
        row.addWidget(self.cancel_btn)
        row.addWidget(self.save_btn)
        return row

    def _apply_tooltips(self, enabled: bool) -> None:
        apply_tooltip(self.gemini_url_edit, "Webová adresa cieľovej služby Gemini.", enabled)
        apply_tooltip(self.ai_studio_url_edit, "Webová adresa cieľovej služby Google AI Studio.", enabled)
        apply_tooltip(self.tooltips_check, "Globálne zapnutie alebo vypnutie slovenských tooltipov.", enabled)
        apply_tooltip(self.cancel_btn, "Zavrie okno nastavení bez uloženia zmien.", enabled)
        apply_tooltip(self.save_btn, "Uloží URL odkazy a nastavenia do konfigurácie projektu.", enabled)

    def _handle_save(self) -> None:
        gemini_url = self.gemini_url_edit.text().strip()
        ai_studio_url = self.ai_studio_url_edit.text().strip()
        if not _is_valid_http_url(gemini_url) or not _is_valid_http_url(ai_studio_url):
            QMessageBox.warning(self, "Neplatná URL", "Oba odkazy musia začínať na http:// alebo https://.")
            return
        self._result = SettingsDialogResult(
            gemini_url=gemini_url,
            ai_studio_url=ai_studio_url,
            show_tooltips=bool(self.tooltips_check.isChecked()),
        )
        self.accept()

    def result_payload(self) -> SettingsDialogResult | None:
        """Vráti uložené nastavenia alebo None pri zrušení."""
        return self._result
