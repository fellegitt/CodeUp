from __future__ import annotations
#FP: [V3|ui:C] | Dialóg na prehľadné zobrazenie docs/OVERVIEW.md a rýchle spustenie Overview / Audit balenia.
#FD: id=ui.overview_dialog | triggers=audit_requested | inputs=overview_markdown,show_tooltips | outputs=audit_requested

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QTextBrowser,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.gui.theme.icons import get_icon
from src.gui.theme.stylesheet import apply_tooltip


class OverviewDialog(QDialog):
    """Dialóg zobrazujúci docs/OVERVIEW.md s akciou na spustenie Overview Auditu."""

    def __init__(
        self,
        overview_markdown: str,
        show_tooltips: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Prehľad projektu (OVERVIEW.md)")
        self.resize(740, 560)
        self.audit_requested = False
        self._build_ui(overview_markdown)
        self._apply_tooltips(show_tooltips)

    def _build_ui(self, overview_markdown: str) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        self.viewer = QTextBrowser(self)
        content = overview_markdown.strip() or "Súbor docs/OVERVIEW.md zatiaľ neobsahuje žiadny prehľad."
        self.viewer.setMarkdown(content)
        layout.addWidget(self.viewer, 1)

        btn_row = QHBoxLayout()
        self.audit_btn = QToolButton(self)
        self.audit_btn.setText("Spustiť Overview / Audit balenie")
        self.audit_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.audit_btn.setIcon(get_icon("audit", color="#FFFFFF"))
        self.audit_btn.setObjectName("primaryButton")
        self.audit_btn.clicked.connect(self._request_audit)
        self.close_btn = QToolButton(self)
        self.close_btn.setText("Zavrieť")
        self.close_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.close_btn.setIcon(get_icon("close"))
        self.close_btn.setAutoRaise(True)
        self.close_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.audit_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.close_btn)
        layout.addLayout(btn_row)

    def _apply_tooltips(self, enabled: bool) -> None:
        apply_tooltip(self.viewer, "Renderovaný prehľad architektúry projektu zo súboru docs/OVERVIEW.md.", enabled)
        apply_tooltip(self.audit_btn, "Zabalí kompletný prehľad, mapu a vybrané súbory na audit do schránky.", enabled)
        apply_tooltip(self.close_btn, "Zavrie okno prehľadu projektu.", enabled)

    def _request_audit(self) -> None:
        self.audit_requested = True
        self.accept()
