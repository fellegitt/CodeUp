from __future__ import annotations
#FP: [V3|ui:C] | Karta Systém v Nastaveniach (Read-Only) s kopírovaním systémového kontraktu v JSON.

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.domain.constants import SYSTEM_LOCKED_INSTRUCTIONS
from src.domain.models_project import build_system_contract_json
from src.gui.theme.icons import get_icon
from src.gui.theme.stylesheet import apply_tooltip
from src.utils.token_utils import estimate_tokens


def _format_system_text() -> str:
    blocks = [f"[{title}] ({item_id})\n{content}" for item_id, title, content in SYSTEM_LOCKED_INSTRUCTIONS]
    return "\n\n".join(blocks)


class SettingsSystemTab(QWidget):
    # Read-Only karta zobrazujúca uzamknuté systémové pravidlá CodeUp.

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._contract_json = build_system_contract_json()
        self._raw_text = _format_system_text()
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        header = QHBoxLayout()
        lock_lbl = QLabel(self)
        lock_lbl.setPixmap(get_icon("lock", size=16).pixmap(16, 16))
        info = QLabel("Systémové pravidlá sú len na čítanie (menia sa iba patchom kódu).", self)
        self.tokens_label = QLabel(f"~{self.total_tokens()} tokenov", self)
        header.addWidget(lock_lbl)
        header.addWidget(info, 1)
        header.addWidget(self.tokens_label)
        layout.addLayout(header)

        self.viewer = QPlainTextEdit(self)
        self.viewer.setReadOnly(True)
        self.viewer.setPlainText(self._raw_text)
        layout.addWidget(self.viewer, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.copy_contract_btn = QToolButton(self)
        self.copy_contract_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.copy_contract_btn.setIcon(get_icon("copy"))
        self.copy_contract_btn.setText("Kopírovať systémový kontrakt (JSON)")
        self.copy_contract_btn.clicked.connect(self.copy_contract_to_clipboard)
        self.status_label = QLabel("", self)
        btn_row.addWidget(self.status_label)
        btn_row.addWidget(self.copy_contract_btn)
        layout.addLayout(btn_row)

    def copy_contract_to_clipboard(self) -> str:
        # Skopíruje JSON systémový kontrakt do systémovej schránky.
        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.clipboard().setText(self._contract_json)
        self.status_label.setText("Kontrakt skopírovaný.")
        return self._contract_json

    def apply_filter(self, query: str) -> None:
        needle = query.strip().lower()
        if not needle:
            self.viewer.setPlainText(self._raw_text)
            return
        matched = [
            f"[{title}] ({item_id})\n{content}"
            for item_id, title, content in SYSTEM_LOCKED_INSTRUCTIONS
            if needle in title.lower() or needle in content.lower() or needle in item_id.lower()
        ]
        self.viewer.setPlainText("\n\n".join(matched) if matched else "Žiadna zhoda v systémovom kontrakte.")

    def set_tooltips_enabled(self, enabled: bool) -> None:
        apply_tooltip(self.viewer, "Uzamknuté systémové pravidlá a protokol CodeUp (EN).", enabled)
        apply_tooltip(
            self.copy_contract_btn,
            "Skopíruje úplný systémový kontrakt vo formáte JSON do schránky.",
            enabled,
        )

    def total_tokens(self) -> int:
        return estimate_tokens(self._raw_text)
