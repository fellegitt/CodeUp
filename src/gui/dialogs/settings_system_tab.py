from __future__ import annotations
#FP: [V3|ui:C] | Karta Systém v Nastaveniach (Read-Only) s icon-only kopírovaním systémového kontraktu v JSON.

from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPlainTextEdit, QVBoxLayout, QWidget

from src.domain.constants import SYSTEM_LOCKED_INSTRUCTIONS
from src.domain.models_project import build_system_contract_json
from src.gui.theme.icons import get_icon, make_icon_button
from src.gui.theme.stylesheet import apply_tooltip
from src.utils.token_utils import estimate_tokens


class SettingsSystemTab(QWidget):
    """Read-Only karta zobrazujúca uzamknuté systémové pravidlá CodeUp."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._contract_json = build_system_contract_json()
        self._raw_text = "\n\n".join(f"[{t}] ({i})\n{c}" for i, t, c in SYSTEM_LOCKED_INSTRUCTIONS)
        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        hdr = QHBoxLayout()
        lock_lbl = QLabel(self)
        lock_lbl.setPixmap(get_icon("lock", size=16).pixmap(16, 16))
        self.tokens_label = QLabel(f"~{self.total_tokens()} tokenov", self)
        self.tokens_label.setObjectName("mutedLabel")
        hdr.addWidget(lock_lbl)
        hdr.addWidget(QLabel("Systémové pravidlá sú len na čítanie.", self), 1)
        hdr.addWidget(self.tokens_label)
        layout.addLayout(hdr)

        self.viewer = QPlainTextEdit(self._raw_text, self)
        self.viewer.setReadOnly(True)
        layout.addWidget(self.viewer, 1)

        row = QHBoxLayout()
        row.addStretch(1)
        self.status_label = QLabel("", self)
        self.status_label.setObjectName("mutedLabel")
        self.copy_contract_btn = make_icon_button(self, "copy")
        self.copy_contract_btn.clicked.connect(self.copy_contract_to_clipboard)
        row.addWidget(self.status_label)
        row.addWidget(self.copy_contract_btn)
        layout.addLayout(row)

    def copy_contract_to_clipboard(self) -> str:
        if isinstance(app := QApplication.instance(), QApplication):
            app.clipboard().setText(self._contract_json)
        self.status_label.setText("Kontrakt skopírovaný.")
        return self._contract_json

    def apply_filter(self, query: str) -> None:
        needle = query.strip().lower()
        if not needle:
            self.viewer.setPlainText(self._raw_text)
            return
        matched = [f"[{t}] ({i})\n{c}" for i, t, c in SYSTEM_LOCKED_INSTRUCTIONS if needle in f"{t} {c} {i}".lower()]
        self.viewer.setPlainText("\n\n".join(matched) if matched else "Žiadna zhoda v systémovom kontrakte.")

    def set_tooltips_enabled(self, enabled: bool) -> None:
        apply_tooltip(self.viewer, "Uzamknuté systémové pravidlá a protokol CodeUp (EN).", enabled)
        apply_tooltip(self.copy_contract_btn, "Kopírovať systémový kontrakt (JSON) do schránky.", enabled)

    def total_tokens(self) -> int:
        return estimate_tokens(self._raw_text)
