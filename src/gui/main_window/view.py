from __future__ import annotations
#FP: [V3|ui:C] | Deklaratívne 3-panelové hlavné okno CodeUp (strom, WIP/dotazník, prompt a testy) so slovenskými tooltipmi.
#FD: id=ui.main_window.view | triggers=render_wip_state,set_tooltips_enabled,set_test_output | inputs=WipState,Questionnaire | outputs=MainWindowSignals

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from src.domain.enums import QuestionType
from src.domain.models_wip import ImprovementProposal, Questionnaire, QuestionItem, WipTask
from src.gui.components.file_tree import FileTreePanel
from src.gui.main_window.signals import MainWindowSignals
from src.gui.theme.stylesheet import apply_tooltip
from src.services.wip_state_engine import QuestionAnswer


class MainWindowView(QMainWindow):
    """Tri-panelové hlavné okno CodeUp bez biznisovej logiky."""

    def __init__(self, signals: MainWindowSignals, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.signals = signals
        self._tooltips_enabled = True
        self._question_controls: list[tuple[QuestionItem, object, QLineEdit]] = []
        self.setWindowTitle("CodeUp")
        self.resize(1280, 780)
        self._build_ui()
        self._connect_signals()
        self.set_tooltips_enabled(True)

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(8, 8, 8, 8)
        root_layout.setSpacing(6)

        self.splitter = QSplitter(Qt.Orientation.Horizontal, central)
        self.splitter.addWidget(self._build_left_panel())
        self.splitter.addWidget(self._build_center_panel())
        self.splitter.addWidget(self._build_right_panel())
        self.splitter.setSizes([340, 440, 500])
        root_layout.addWidget(self.splitter, 1)

        self.status_label = QLabel("Pripravené.", central)
        self.status_label.setObjectName("mutedLabel")
        root_layout.addWidget(self.status_label)

    def _build_left_panel(self) -> QFrame:
        panel = QFrame(self)
        panel.setObjectName("panelCard")
        layout = QVBoxLayout(panel)
        layout.setSpacing(6)

        self.project_title_label = QLabel("Projekt: (neotvorený)", panel)
        layout.addWidget(self.project_title_label)

        top_btns = QHBoxLayout()
        self.open_project_btn = QPushButton("Otvoriť", panel)
        self.refresh_map_btn = QPushButton("Obnoviť mapu", panel)
        self.rules_btn = QPushButton("Pravidlá", panel)
        self.overview_btn = QPushButton("Prehľad", panel)
        for btn in (self.open_project_btn, self.refresh_map_btn, self.rules_btn, self.overview_btn):
            top_btns.addWidget(btn)
        layout.addLayout(top_btns)

        self.file_tree = FileTreePanel(panel)
        layout.addWidget(self.file_tree, 1)
        return panel

    def _build_center_panel(self) -> QFrame:
        panel = QFrame(self)
        panel.setObjectName("panelCard")
        layout = QVBoxLayout(panel)
        layout.setSpacing(6)

        self.center_tabs = QTabWidget(panel)
        self.center_tabs.addTab(self._build_wip_tab(), "WIP úlohy a návrhy")
        self.center_tabs.addTab(self._build_questionnaire_tab(), "Dotazník")
        layout.addWidget(self.center_tabs, 1)
        return panel

    def _build_wip_tab(self) -> QWidget:
        tab = QWidget(self)
        layout = QVBoxLayout(tab)
        layout.setSpacing(6)

        layout.addWidget(QLabel("Aktívna WIP fronta:", tab))
        self.wip_list = QListWidget(tab)
        layout.addWidget(self.wip_list, 2)

        wip_btns = QHBoxLayout()
        self.toggle_priority_btn = QPushButton("Prepnúť prioritu [!]", tab)
        self.clear_completed_btn = QPushButton("Vyčistiť dokončené", tab)
        wip_btns.addWidget(self.toggle_priority_btn)
        wip_btns.addWidget(self.clear_completed_btn)
        layout.addLayout(wip_btns)

        layout.addWidget(QLabel("Návrhy na vylepšenie:", tab))
        self.proposals_list = QListWidget(tab)
        layout.addWidget(self.proposals_list, 1)

        prop_btns = QHBoxLayout()
        self.approve_proposal_btn = QPushButton("Schváliť návrh", tab)
        self.reject_proposal_btn = QPushButton("Zamietnuť návrh", tab)
        prop_btns.addWidget(self.approve_proposal_btn)
        prop_btns.addWidget(self.reject_proposal_btn)
        layout.addLayout(prop_btns)
        return tab

    def _build_questionnaire_tab(self) -> QWidget:
        tab = QWidget(self)
        layout = QVBoxLayout(tab)
        layout.setSpacing(6)

        self.questionnaire_title = QLabel("Žiadny aktívny dotazník.", tab)
        layout.addWidget(self.questionnaire_title)

        self.q_scroll = QScrollArea(tab)
        self.q_scroll.setWidgetResizable(True)
        self.q_container = QWidget(self.q_scroll)
        self.q_layout = QVBoxLayout(self.q_container)
        self.q_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.q_scroll.setWidget(self.q_container)
        layout.addWidget(self.q_scroll, 1)

        self.global_comment_edit = QLineEdit(tab)
        self.global_comment_edit.setPlaceholderText("Globálny komentár k dotazníku...")
        layout.addWidget(self.global_comment_edit)

        self.save_questionnaire_btn = QPushButton("Uložiť odpovede dotazníka", tab)
        self.save_questionnaire_btn.setObjectName("primaryButton")
        layout.addWidget(self.save_questionnaire_btn)
        return tab

    def _build_right_panel(self) -> QFrame:
        panel = QFrame(self)
        panel.setObjectName("panelCard")
        layout = QVBoxLayout(panel)
        layout.setSpacing(6)

        layout.addWidget(QLabel("Zadanie pre AI (Prompt):", panel))
        self.prompt_edit = QPlainTextEdit(panel)
        self.prompt_edit.setPlaceholderText("Popíšte úlohu alebo zmenu, ktorú má AI navrhnúť...")
        layout.addWidget(self.prompt_edit, 2)

        row1 = QHBoxLayout()
        self.pack_btn = QPushButton("Pack to Clipboard", panel)
        self.pack_btn.setObjectName("primaryButton")
        self.audit_btn = QPushButton("Overview Audit", panel)
        self.apply_btn = QPushButton("Apply from Clipboard", panel)
        row1.addWidget(self.pack_btn)
        row1.addWidget(self.audit_btn)
        row1.addWidget(self.apply_btn)
        layout.addLayout(row1)

        row2 = QHBoxLayout()
        self.undo_btn = QPushButton("Undo", panel)
        self.undo_btn.setObjectName("dangerButton")
        self.run_tests_btn = QPushButton("Run Tests", panel)
        row2.addWidget(self.undo_btn)
        row2.addWidget(self.run_tests_btn)
        layout.addLayout(row2)

        layout.addWidget(QLabel("Výstup lokálnych testov:", panel))
        self.test_output_edit = QPlainTextEdit(panel)
        self.test_output_edit.setReadOnly(True)
        layout.addWidget(self.test_output_edit, 1)
        return panel

    def _connect_signals(self) -> None:
        self.open_project_btn.clicked.connect(lambda: self.signals.open_project_requested.emit(""))
        self.refresh_map_btn.clicked.connect(self.signals.refresh_map_requested.emit)
        self.rules_btn.clicked.connect(self.signals.open_rules_editor_requested.emit)
        self.overview_btn.clicked.connect(self.signals.open_overview_dialog_requested.emit)
        self.file_tree.auto_select_requested.connect(self.signals.auto_select_wip_requested.emit)
        self.toggle_priority_btn.clicked.connect(self._emit_toggle_priority)
        self.clear_completed_btn.clicked.connect(self.signals.clear_completed_requested.emit)
        self.approve_proposal_btn.clicked.connect(self._emit_approve_proposal)
        self.reject_proposal_btn.clicked.connect(self._emit_reject_proposal)
        self.save_questionnaire_btn.clicked.connect(self.signals.save_questionnaire_requested.emit)
        self.pack_btn.clicked.connect(self.signals.pack_requested.emit)
        self.audit_btn.clicked.connect(self.signals.overview_audit_requested.emit)
        self.apply_btn.clicked.connect(self.signals.apply_clipboard_requested.emit)
        self.undo_btn.clicked.connect(self.signals.undo_requested.emit)
        self.run_tests_btn.clicked.connect(self.signals.run_tests_requested.emit)

    def _emit_toggle_priority(self) -> None:
        item = self.wip_list.currentItem()
        if item is not None:
            self.signals.toggle_priority_requested.emit(str(item.data(Qt.ItemDataRole.UserRole) or ""))

    def _emit_approve_proposal(self) -> None:
        item = self.proposals_list.currentItem()
        if item is not None:
            self.signals.approve_proposal_requested.emit(str(item.data(Qt.ItemDataRole.UserRole) or ""))

    def _emit_reject_proposal(self) -> None:
        item = self.proposals_list.currentItem()
        if item is not None:
            self.signals.reject_proposal_requested.emit(str(item.data(Qt.ItemDataRole.UserRole) or ""))

    def set_tooltips_enabled(self, enabled: bool) -> None:
        """Aplikuje alebo skryje slovenské tooltipy na všetkých ovládacích prvkoch."""
        self._tooltips_enabled = enabled
        self.file_tree.set_tooltips_enabled(enabled)
        tooltips = {
            self.open_project_btn: "Otvorí priečinok projektu a zdeteguje profil.",
            self.refresh_map_btn: "Inkrementálne pregeneruje .codeup/map.txt a docs/OVERVIEW.md.",
            self.rules_btn: "Otvorí editor 16 Coding Rules, limitov a testovacích príkazov.",
            self.overview_btn: "Zobrazí súhrn projektu docs/OVERVIEW.md.",
            self.wip_list: "Zoznam WIP úloh projektu zoradený podľa priority.",
            self.toggle_priority_btn: "Prepne vysokú prioritu [!] vybranej WIP úlohy.",
            self.clear_completed_btn: "Odstráni dokončené úlohy zo zobrazenej WIP fronty.",
            self.proposals_list: "Čakajúce návrhy na vylepšenie projektu.",
            self.approve_proposal_btn: "Schváli vybraný návrh a pridá ho medzi WIP úlohy.",
            self.reject_proposal_btn: "Zamietne a odstráni vybraný návrh vylepšenia.",
            self.global_comment_edit: "Voliteľný globálny komentár priložený k odpovediam dotazníka.",
            self.save_questionnaire_btn: "Uloží odpovede aktívneho dotazníka do .codeup/wip.json.",
            self.prompt_edit: "Textové zadanie úlohy, ktoré sa zabalí do prompt_01..N.txt.",
            self.pack_btn: "Zabalí zadanie, pravidlá, WIP a vybrané súbory do schránky.",
            self.audit_btn: "Pripraví Overview / Audit balenie projektu do schránky.",
            self.apply_btn: "Načíta AI odpoveď zo schránky, zvaliduje patch a uloží Undo snapshot.",
            self.undo_btn: "Obnoví pôvodný stav súborov z posledného Undo snapshotu.",
            self.run_tests_btn: "Spustí lokálne testy a lint projektu a aktualizuje WIP stavy.",
            self.test_output_edit: "Kompaktný výstup posledného behu lokálnych testov.",
        }
        for widget, text in tooltips.items():
            apply_tooltip(widget, text, enabled)

    def set_project_header(self, name: str, platform: str) -> None:
        """Nastaví titulok otvoreného projektu v ľavom paneli."""
        self.project_title_label.setText(f"Projekt: {name} ({platform})")

    def set_status_text(self, message: str) -> None:
        """Aktualizuje spodný stavový riadok."""
        self.status_label.setText(message)

    def set_busy(self, busy: bool, status_text: str = "") -> None:
        """Prepne zablokovanie akčných tlačidiel počas behu úlohy na pozadí."""
        for btn in (self.pack_btn, self.audit_btn, self.apply_btn, self.undo_btn, self.run_tests_btn):
            btn.setEnabled(not busy)
        if status_text:
            self.set_status_text(status_text)

    def set_test_output(self, text: str) -> None:
        """Nastaví text kompaktného výstupu lokálnych testov."""
        self.test_output_edit.setPlainText(text)

    def render_wip_tasks(self, tasks: tuple[WipTask, ...]) -> None:
        """Vykreslí WIP úlohy do zoznamu v strednom paneli."""
        self.wip_list.clear()
        for task in tasks:
            prio = "[!] " if task.priority > 1 else ""
            item = QListWidgetItem(f"{prio}[{task.status.value}] {task.title}")
            item.setData(Qt.ItemDataRole.UserRole, task.task_id)
            self.wip_list.addItem(item)

    def render_proposals(self, proposals: tuple[ImprovementProposal, ...]) -> None:
        """Vykreslí čakajúce návrhy na vylepšenie."""
        self.proposals_list.clear()
        for prop in proposals:
            if prop.accepted:
                continue
            item = QListWidgetItem(f"[{prop.category.value}] {prop.title}")
            item.setData(Qt.ItemDataRole.UserRole, prop.proposal_id)
            self.proposals_list.addItem(item)

    def render_questionnaire(self, questionnaire: Questionnaire | None) -> None:
        """Dynamicky vyrenderuje otázky dotazníka do stredného panelu."""
        self._question_controls.clear()
        while self.q_layout.count():
            child = self.q_layout.takeAt(0)
            if child.widget() is not None:
                child.widget().deleteLater()
        if questionnaire is None or not questionnaire.questions:
            self.questionnaire_title.setText("Žiadny aktívny dotazník.")
            return
        self.questionnaire_title.setText(questionnaire.title)
        for question in questionnaire.questions:
            self._add_question_widget(question)

    def _add_question_widget(self, question: QuestionItem) -> None:
        box = QFrame(self.q_container)
        box.setObjectName("panelCard")
        vbox = QVBoxLayout(box)
        vbox.addWidget(QLabel(question.prompt, box))
        control: object
        if question.question_type == QuestionType.YES_NO:
            group = QButtonGroup(box)
            yes_btn = QRadioButton("Áno", box)
            no_btn = QRadioButton("Nie", box)
            group.addButton(yes_btn)
            group.addButton(no_btn)
            vbox.addWidget(yes_btn)
            vbox.addWidget(no_btn)
            control = (yes_btn, no_btn)
        elif question.question_type == QuestionType.SINGLE_CHOICE:
            group = QButtonGroup(box)
            radios: list[tuple[str, QRadioButton]] = []
            for opt in question.options:
                rb = QRadioButton(opt.label, box)
                group.addButton(rb)
                vbox.addWidget(rb)
                radios.append((opt.option_id, rb))
            control = radios
        else:
            checks: list[tuple[str, QCheckBox]] = []
            for opt in question.options:
                cb = QCheckBox(opt.label, box)
                vbox.addWidget(cb)
                checks.append((opt.option_id, cb))
            control = checks
        comment_edit = QLineEdit(box)
        comment_edit.setPlaceholderText("Komentár k otázke...")
        apply_tooltip(comment_edit, "Voliteľný doplňujúci komentár k odpovedi.", self._tooltips_enabled)
        vbox.addWidget(comment_edit)
        self.q_layout.addWidget(box)
        self._question_controls.append((question, control, comment_edit))

    def collect_questionnaire_answers(self) -> tuple[list[QuestionAnswer], str]:
        """Zozbiera odpovede z aktívnych ovládacích prvkov dotazníka."""
        collected: list[QuestionAnswer] = []
        for question, control, comment_edit in self._question_controls:
            comment = comment_edit.text().strip()
            if question.question_type == QuestionType.YES_NO:
                yes_btn, no_btn = control  # type: ignore[misc]
                val = True if yes_btn.isChecked() else (False if no_btn.isChecked() else None)
                collected.append(QuestionAnswer(question_id=question.question_id, yes_no_value=val, comment=comment))
            else:
                pairs: list[tuple[str, object]] = control  # type: ignore[assignment]
                chosen = tuple(opt_id for opt_id, widget in pairs if widget.isChecked())  # type: ignore[attr-defined]
                collected.append(QuestionAnswer(question_id=question.question_id, selected_option_ids=chosen, comment=comment))
        return collected, self.global_comment_edit.text().strip()
