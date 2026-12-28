from __future__ import annotations
#FP: [V3|ui:C] | Samostatný dialóg pre pridanie alebo úpravu WIP úlohy (názov, kritérium, poznámka, priorita).
#FD: id=ui.wip_task_edit_dialog | triggers=result_payload | inputs=title,done_criteria,note,priority | outputs=WipTaskEditResult

from dataclasses import dataclass

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from src.gui.theme.icons import make_icon_button
from src.gui.theme.stylesheet import apply_dark_title_bar, apply_tooltip


@dataclass(frozen=True, slots=True)
class WipTaskEditResult:
    """Výsledok pridania alebo úpravy WIP úlohy."""

    title: str
    done_criteria: str
    note: str
    priority: bool


class WipTaskEditDialog(QDialog):
    """Samostatný dialóg pre vytvorenie alebo úpravu jednej WIP úlohy."""

    def __init__(
        self,
        *,
        window_title: str = "Upraviť WIP úlohu",
        title: str = "",
        done_criteria: str = "",
        note: str = "",
        priority: bool = False,
        show_tooltips: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        # FUNCTION-EXCEPTION: wip_task_edit_dialog_layout
        super().__init__(parent)
        self.setWindowTitle(window_title)
        self.resize(480, 300)
        apply_dark_title_bar(self)
        self._result: WipTaskEditResult | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        form = QFormLayout()
        self.title_edit = QLineEdit(title, self)
        self.title_edit.setPlaceholderText("Názov úlohy...")
        self.criteria_edit = QLineEdit(done_criteria, self)
        self.criteria_edit.setPlaceholderText("Overiteľné kritérium dokončenia...")
        self.note_edit = QPlainTextEdit(note, self)
        self.note_edit.setPlaceholderText("Poznámka k úlohe...")
        self.note_edit.setMaximumHeight(96)
        self.priority_check = QCheckBox("Vysoká priorita (!)", self)
        self.priority_check.setChecked(priority)
        form.addRow("Názov:", self.title_edit)
        form.addRow("Kritérium:", self.criteria_edit)
        form.addRow("Poznámka:", self.note_edit)
        form.addRow("Priorita:", self.priority_check)
        root.addLayout(form, 1)

        btns = QHBoxLayout()
        btns.addStretch(1)
        self.cancel_btn = make_icon_button(self, "close")
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn = make_icon_button(self, "save", obj_name="primaryButton", icon_color="#FFFFFF")
        self.save_btn.clicked.connect(self._handle_save)
        apply_tooltip(self.cancel_btn, "Zavrieť bez uloženia.", show_tooltips)
        apply_tooltip(self.save_btn, "Uložiť WIP úlohu.", show_tooltips)
        btns.addWidget(self.cancel_btn)
        btns.addWidget(self.save_btn)
        root.addLayout(btns)

    def _handle_save(self) -> None:
        clean_title = self.title_edit.text().strip()
        if not clean_title:
            QMessageBox.warning(self, "Chýbajúci názov", "Názov WIP úlohy nesmie byť prázdny.")
            return
        self._result = WipTaskEditResult(
            title=clean_title,
            done_criteria=self.criteria_edit.text().strip(),
            note=self.note_edit.toPlainText().strip(),
            priority=bool(self.priority_check.isChecked()),
        )
        self.accept()

    def result_payload(self) -> WipTaskEditResult | None:
        return self._result
