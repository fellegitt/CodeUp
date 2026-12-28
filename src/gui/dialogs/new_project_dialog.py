from __future__ import annotations
#FP: [V3|ui:C] | Vlastný dialóg pre vytvorenie nového projektu (názov, priečinok, .venv, GIT).
#FD: id=ui.new_project_dialog | triggers=result_payload | inputs=default_parent_dir | outputs=NewProjectDialogResult

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from src.gui.theme.icons import make_icon_button
from src.gui.theme.stylesheet import apply_dark_title_bar, apply_tooltip


@dataclass(frozen=True, slots=True)
class NewProjectDialogResult:
    """Výsledok dialógu vytvorenia nového projektu."""

    name: str
    parent_dir: Path
    create_venv: bool
    create_git: bool


class NewProjectDialog(QDialog):
    """Dialóg pre vytvorenie projektu s možnosťou .venv a GIT repozitára."""

    def __init__(self, default_parent_dir: Path | None = None, show_tooltips: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Vytvoriť nový projekt")
        self.resize(480, 230)
        apply_dark_title_bar(self)
        self._result: NewProjectDialogResult | None = None
        self._build_ui(default_parent_dir)
        self._apply_tooltips(show_tooltips)
        self._update_preview()

    def _build_ui(self, default_parent_dir: Path | None) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        form = QFormLayout()
        self.name_edit = QLineEdit(self)
        self.name_edit.setPlaceholderText("napr. MojProjekt")
        self.name_edit.textChanged.connect(self._update_preview)

        folder_row = QHBoxLayout()
        self.folder_edit = QLineEdit(str(default_parent_dir or ""), self)
        self.folder_edit.setPlaceholderText("Vyberte rodičovský priečinok...")
        self.folder_edit.textChanged.connect(self._update_preview)
        self.browse_btn = make_icon_button(self, "folder_open")
        self.browse_btn.clicked.connect(self._browse_folder)
        folder_row.addWidget(self.folder_edit, 1)
        folder_row.addWidget(self.browse_btn)

        form.addRow("Názov projektu:", self.name_edit)
        form.addRow("Priečinok:", folder_row)
        root.addLayout(form)

        self.preview_label = QLabel("", self)
        self.preview_label.setObjectName("mutedLabel")
        self.preview_label.setWordWrap(True)
        root.addWidget(self.preview_label)

        self.create_venv_check = QCheckBox("Vytvoriť .venv (virtuálne prostredie Python)", self)
        self.create_venv_check.setChecked(True)
        self.create_git_check = QCheckBox("Vytvoriť GIT repozitár (git init + .gitignore)", self)
        self.create_git_check.setChecked(True)
        root.addWidget(self.create_venv_check)
        root.addWidget(self.create_git_check)

        root.addStretch(1)
        btns = QHBoxLayout()
        btns.addStretch(1)
        self.cancel_btn = make_icon_button(self, "close")
        self.cancel_btn.clicked.connect(self.reject)
        self.create_btn = make_icon_button(self, "check", obj_name="primaryButton", icon_color="#FFFFFF")
        self.create_btn.clicked.connect(self._handle_create)
        btns.addWidget(self.cancel_btn)
        btns.addWidget(self.create_btn)
        root.addLayout(btns)

    def _apply_tooltips(self, enabled: bool) -> None:
        for w, tip in (
            (self.name_edit, "Názov nového projektu (použije sa aj ako názov priečinka)."),
            (self.folder_edit, "Rodičovský priečinok, v ktorom sa projekt vytvorí."),
            (self.browse_btn, "Vybrať priečinok na disku."),
            (self.create_venv_check, "Automaticky vytvorí virtuálne prostredie .venv."),
            (self.create_git_check, "Automaticky inicializuje GIT repozitár a vytvorí .gitignore."),
            (self.cancel_btn, "Zrušiť vytvorenie projektu."),
            (self.create_btn, "Vytvoriť projekt."),
        ):
            apply_tooltip(w, tip, enabled)

    def _browse_folder(self) -> None:
        start = self.folder_edit.text().strip()
        if chosen := QFileDialog.getExistingDirectory(self, "Vyberte priečinok pre nový projekt", start):
            self.folder_edit.setText(chosen)

    def _update_preview(self) -> None:
        name = self.name_edit.text().strip()
        folder = self.folder_edit.text().strip()
        if name and folder:
            self.preview_label.setText(f"Cieľ: {Path(folder) / name}")
        else:
            self.preview_label.setText("Cieľ: —")

    def _handle_create(self) -> None:
        name = self.name_edit.text().strip()
        folder = self.folder_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "Chýba názov", "Zadajte názov projektu.")
            return
        if any(ch in name for ch in ("/", "\\", ":", "*", "?", '"', "<", ">", "|")) or name in (".", ".."):
            QMessageBox.warning(self, "Neplatný názov", "Názov projektu obsahuje nepovolené znaky.")
            return
        if not folder:
            QMessageBox.warning(self, "Chýba priečinok", "Vyberte priečinok pre nový projekt.")
            return
        self._result = NewProjectDialogResult(
            name=name,
            parent_dir=Path(folder),
            create_venv=bool(self.create_venv_check.isChecked()),
            create_git=bool(self.create_git_check.isChecked()),
        )
        self.accept()

    def result_payload(self) -> NewProjectDialogResult | None:
        return self._result
