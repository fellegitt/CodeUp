from __future__ import annotations
#FP: [V3|ui:C] | Jednoduchý About dialóg aplikácie CodeUp s verziou a informáciami o prostredí.
#FD: id=ui.about_dialog | triggers=exec | inputs=parent | outputs=QDialog

import sys

from PySide6.QtCore import Qt, qVersion
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from src.gui.theme.app_icon import load_app_icon
from src.gui.theme.icons import make_icon_button
from src.gui.theme.stylesheet import apply_dark_title_bar, apply_tooltip

APP_VERSION = "0.3.0"


class AboutDialog(QDialog):
    """Informačný dialóg O aplikácii CodeUp."""

    def __init__(self, show_tooltips: bool = True, parent: QWidget | None = None) -> None:
        # FUNCTION-EXCEPTION: about_dialog_layout
        super().__init__(parent)
        self.setWindowTitle("O aplikácii CodeUp")
        self.setFixedSize(420, 240)
        apply_dark_title_bar(self)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(10)

        hdr = QHBoxLayout()
        hdr.setSpacing(12)
        icon_lbl = QLabel(self)
        icon_lbl.setPixmap(load_app_icon().pixmap(48, 48))
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_lbl = QLabel("CodeUp", self)
        title_lbl.setStyleSheet("font-size: 18px; font-weight: 700;")
        ver_lbl = QLabel(f"Verzia {APP_VERSION}", self)
        ver_lbl.setObjectName("mutedLabel")
        title_col.addWidget(title_lbl)
        title_col.addWidget(ver_lbl)
        hdr.addWidget(icon_lbl)
        hdr.addLayout(title_col, 1)
        root.addLayout(hdr)

        desc = QLabel(
            "Pracovný nástroj na zostavovanie AI promptov, správu WIP úloh "
            "a bezpečnú aplikáciu patchov s podporou testov a rollbacku.",
            self,
        )
        desc.setWordWrap(True)
        root.addWidget(desc)

        py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        env_lbl = QLabel(f"Python {py_ver}  ·  Qt {qVersion()}", self)
        env_lbl.setObjectName("mutedLabel")
        env_lbl.setAlignment(Qt.AlignmentFlag.AlignLeft)
        root.addWidget(env_lbl)
        root.addStretch(1)

        btns = QHBoxLayout()
        btns.addStretch(1)
        self.close_btn = make_icon_button(self, "close")
        self.close_btn.clicked.connect(self.accept)
        apply_tooltip(self.close_btn, "Zavrieť dialóg.", show_tooltips)
        btns.addWidget(self.close_btn)
        root.addLayout(btns)
