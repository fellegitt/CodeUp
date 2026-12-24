from __future__ import annotations
#FP: [V3|ui:C] | Dialóg Inštrukcie s ľavou navigáciou kategórií a read-only systémovými inštrukciami so zámkom.
#FD: id=ui.instructions_dialog | triggers=result_payload,reset_rules,category_changed | inputs=rules_text,instructions_text,bundle | outputs=InstructionsDialogResult

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.domain.models_project import InstructionsBundle
from src.domain.result import Result
from src.gui.theme.icons import get_icon
from src.gui.theme.stylesheet import apply_tooltip


@dataclass(frozen=True, slots=True)
class InstructionsDialogResult:
    """Výsledok uložený z dialógu Inštrukcie."""

    rules_text: str
    global_coding_rules: str = ""
    global_design_rules: str = ""
    project_rules: str = ""
    project_design_rules: str = ""


def _format_system_instructions(bundle: InstructionsBundle | None, fallback: str) -> str:
    if bundle is not None and bundle.system_instructions:
        blocks = [f"[{item.title}]\n{item.content.strip()}" for item in bundle.system_instructions]
        return "\n\n".join(blocks)
    return fallback.strip() or "Žiadne systémové inštrukcie nie sú k dispozícii."


class InstructionsDialog(QDialog):
    """Dialóg Inštrukcie s ľavou navigáciou kategórií a pravou obsahovou časťou."""

    def __init__(
        self,
        rules_text: str,
        instructions_text: str = "",
        show_tooltips: bool = True,
        on_reset_rules: Callable[[], Result[str]] | None = None,
        bundle: InstructionsBundle | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Inštrukcie")
        self.resize(840, 580)
        self._on_reset_rules = on_reset_rules
        self._result: InstructionsDialogResult | None = None
        self._build_ui(rules_text, instructions_text, bundle)
        self._apply_tooltips(show_tooltips)

    def _build_ui(self, rules_text: str, instructions_text: str, bundle: InstructionsBundle | None) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(8)
        body = QHBoxLayout()
        body.setSpacing(10)

        self.category_list = QListWidget(self)
        self.category_list.setFixedWidth(220)
        self._populate_categories()

        self.content_stack = QStackedWidget(self)
        global_code = bundle.global_coding_rules if bundle and bundle.global_coding_rules else rules_text
        project_code = bundle.project_rules if bundle else ""
        global_design = bundle.global_design_rules if bundle else ""
        project_design = bundle.project_design_rules if bundle else ""

        self.rules_edit = QPlainTextEdit(self)
        self.rules_edit.setPlainText(global_code)
        self.project_rules_edit = QPlainTextEdit(self)
        self.project_rules_edit.setPlainText(project_code)
        self.global_design_edit = QPlainTextEdit(self)
        self.global_design_edit.setPlainText(global_design)
        self.project_design_edit = QPlainTextEdit(self)
        self.project_design_edit.setPlainText(project_design)

        self.content_stack.addWidget(self._wrap_editor("Globálne Coding Rules:", self.rules_edit))
        self.content_stack.addWidget(self._wrap_editor("Projektové inštrukcie:", self.project_rules_edit))
        self.content_stack.addWidget(self._build_design_page())
        self.content_stack.addWidget(self._build_system_page(bundle, instructions_text))

        self.category_list.currentRowChanged.connect(self.content_stack.setCurrentIndex)
        self.category_list.setCurrentRow(0)

        body.addWidget(self.category_list)
        body.addWidget(self.content_stack, 1)
        root.addLayout(body, 1)
        root.addLayout(self._build_buttons())

    def _populate_categories(self) -> None:
        items = [
            ("Globálne inštrukcie", "edit"),
            ("Projektové inštrukcie", "new_project"),
            ("Dizajnové inštrukcie", "ai"),
            ("Systémové inštrukcie", "lock"),
        ]
        for label, icon_name in items:
            self.category_list.addItem(QListWidgetItem(get_icon(icon_name), label))

    def _wrap_editor(self, title: str, editor: QPlainTextEdit) -> QWidget:
        page = QWidget(self)
        vbox = QVBoxLayout(page)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.addWidget(QLabel(title, page))
        vbox.addWidget(editor, 1)
        return page

    def _build_design_page(self) -> QWidget:
        page = QWidget(self)
        vbox = QVBoxLayout(page)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.addWidget(QLabel("Globálne dizajnové inštrukcie:", page))
        vbox.addWidget(self.global_design_edit, 1)
        vbox.addWidget(QLabel("Projektové dizajnové inštrukcie:", page))
        vbox.addWidget(self.project_design_edit, 1)
        return page

    def _build_system_page(self, bundle: InstructionsBundle | None, fallback: str) -> QWidget:
        page = QWidget(self)
        vbox = QVBoxLayout(page)
        vbox.setContentsMargins(0, 0, 0, 0)
        header = QHBoxLayout()
        lock_lbl = QLabel(page)
        lock_lbl.setPixmap(get_icon("lock", size=16).pixmap(16, 16))
        info_lbl = QLabel("Systémové inštrukcie sú uzamknuté (len na čítanie).", page)
        header.addWidget(lock_lbl)
        header.addWidget(info_lbl, 1)
        vbox.addLayout(header)
        self.instructions_edit = QPlainTextEdit(page)
        self.instructions_edit.setReadOnly(True)
        self.instructions_edit.setPlainText(_format_system_instructions(bundle, fallback))
        vbox.addWidget(self.instructions_edit, 1)
        return page

    def _build_buttons(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self.reset_btn = QToolButton(self)
        self.reset_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.reset_btn.setIcon(get_icon("reset"))
        self.reset_btn.setAutoRaise(True)
        self.reset_btn.clicked.connect(self._handle_reset)

        self.close_btn = QToolButton(self)
        self.close_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.close_btn.setIcon(get_icon("close"))
        self.close_btn.setAutoRaise(True)
        self.close_btn.clicked.connect(self.reject)

        self.save_btn = QToolButton(self)
        self.save_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.save_btn.setIcon(get_icon("save", color="#FFFFFF"))
        self.save_btn.setObjectName("primaryButton")
        self.save_btn.clicked.connect(self._handle_save)

        row.addWidget(self.reset_btn)
        row.addStretch(1)
        row.addWidget(self.close_btn)
        row.addWidget(self.save_btn)
        return row

    def _apply_tooltips(self, enabled: bool) -> None:
        apply_tooltip(self.category_list, "Kategórie inštrukcií projektu a systému.", enabled)
        apply_tooltip(self.rules_edit, "Editovateľné globálne Coding Rules.", enabled)
        apply_tooltip(self.project_rules_edit, "Editovateľné projektové inštrukcie.", enabled)
        apply_tooltip(self.global_design_edit, "Editovateľné globálne dizajnové inštrukcie.", enabled)
        apply_tooltip(self.project_design_edit, "Editovateľné projektové dizajnové inštrukcie.", enabled)
        apply_tooltip(self.instructions_edit, "Uzamknuté systémové inštrukcie len na čítanie.", enabled)
        apply_tooltip(self.reset_btn, "Obnoví text globálnych Coding Rules na predvolenú šablónu.", enabled)
        apply_tooltip(self.close_btn, "Zavrie dialóg bez uloženia zmien.", enabled)
        apply_tooltip(self.save_btn, "Uloží upravené inštrukcie.", enabled)

    def _handle_reset(self) -> None:
        if self._on_reset_rules is None:
            return
        res = self._on_reset_rules()
        if res.is_ok:
            self.rules_edit.setPlainText(res.unwrap())

    def _handle_save(self) -> None:
        text = self.rules_edit.toPlainText()
        if not text.strip():
            QMessageBox.warning(self, "Neplatné pravidlá", "Globálne Coding Rules nesmú byť prázdne.")
            return
        self._result = InstructionsDialogResult(
            rules_text=text,
            global_coding_rules=text,
            global_design_rules=self.global_design_edit.toPlainText(),
            project_rules=self.project_rules_edit.toPlainText(),
            project_design_rules=self.project_design_edit.toPlainText(),
        )
        self.accept()

    def result_payload(self) -> InstructionsDialogResult | None:
        """Vráti uložený obsah inštrukcií alebo None pri zrušení."""
        return self._result
