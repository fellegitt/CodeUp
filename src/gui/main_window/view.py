from __future__ import annotations
#FP: [V3|ui:C] | Deklaratívne 3-panelové hlavné okno CodeUp (strom, WIP/dotazník, prompt a testy) so slovenskými tooltipmi.
#FD: id=ui.main_window.view | triggers=render_wip_state,set_tooltips_enabled,set_test_output | inputs=WipState,Questionnaire | outputs=MainWindowSignals

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from src.domain.models_wip import ImprovementProposal, Questionnaire, WipTask
from src.gui.components.file_tree import FileTreePanel
from src.gui.components.questionnaire_panel import QuestionnairePanel
from src.gui.components.wip_card_panel import WipCardPanel
from src.gui.main_window.signals import MainWindowSignals
from src.gui.theme.stylesheet import apply_tooltip
from src.services.wip_state_engine import QuestionAnswer, RoundStats


class MainWindowView(QMainWindow):
    """Tri-panelové hlavné okno CodeUp bez biznisovej logiky."""

    def __init__(self, signals: MainWindowSignals, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.signals = signals
        self._tooltips_enabled = True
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

        self.wip_panel = WipCardPanel(panel)
        self.questionnaire_panel = QuestionnairePanel(panel)
        self.center_tabs = QTabWidget(panel)
        self.center_tabs.addTab(self.wip_panel, "WIP úlohy a návrhy")
        self.center_tabs.addTab(self.questionnaire_panel, "Dotazník")
        layout.addWidget(self.center_tabs, 1)
        return panel

    @property
    def wip_list(self) -> QListWidget:
        """Kompatibilný prístup k zoznamu WIP úloh."""
        return self.wip_panel.wip_list

    @property
    def proposals_list(self) -> QListWidget:
        """Kompatibilný prístup k zoznamu návrhov vylepšení."""
        return self.wip_panel.proposals_list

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
        self.wip_panel.add_task_requested.connect(self.signals.add_wip_task_requested.emit)
        self.wip_panel.toggle_priority_requested.connect(self.signals.toggle_priority_requested.emit)
        self.wip_panel.clear_completed_requested.connect(self.signals.clear_completed_requested.emit)
        self.wip_panel.approve_proposal_requested.connect(self.signals.approve_proposal_requested.emit)
        self.wip_panel.reject_proposal_requested.connect(self.signals.reject_proposal_requested.emit)
        self.questionnaire_panel.save_requested.connect(self.signals.save_questionnaire_requested.emit)
        self.pack_btn.clicked.connect(self.signals.pack_requested.emit)
        self.audit_btn.clicked.connect(self.signals.overview_audit_requested.emit)
        self.apply_btn.clicked.connect(self.signals.apply_clipboard_requested.emit)
        self.undo_btn.clicked.connect(self.signals.undo_requested.emit)
        self.run_tests_btn.clicked.connect(self.signals.run_tests_requested.emit)

    def set_tooltips_enabled(self, enabled: bool) -> None:
        """Aplikuje alebo skryje slovenské tooltipy na všetkých ovládacích prvkoch."""
        self._tooltips_enabled = enabled
        self.file_tree.set_tooltips_enabled(enabled)
        self.wip_panel.set_tooltips_enabled(enabled)
        self.questionnaire_panel.set_tooltips_enabled(enabled)
        tooltips = {
            self.open_project_btn: "Otvorí priečinok projektu a zdeteguje profil.",
            self.refresh_map_btn: "Inkrementálne pregeneruje .codeup/map.txt a docs/OVERVIEW.md.",
            self.rules_btn: "Otvorí editor 16 Coding Rules, limitov a testovacích príkazov.",
            self.overview_btn: "Zobrazí súhrn projektu docs/OVERVIEW.md.",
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

    def render_round_stats(self, stats: RoundStats) -> None:
        """Vykreslí horný pruh štatistík kola vo WIP karte."""
        self.wip_panel.render_round_stats(stats)

    def render_wip_tasks(self, tasks: tuple[WipTask, ...]) -> None:
        """Vykreslí WIP úlohy do WIP karty v strednom paneli."""
        self.wip_panel.render_tasks(tasks)

    def render_proposals(self, proposals: tuple[ImprovementProposal, ...]) -> None:
        """Vykreslí čakajúce návrhy na vylepšenie vo WIP karte."""
        self.wip_panel.render_proposals(proposals)

    def render_questionnaire(self, questionnaire: Questionnaire | None) -> None:
        """Dynamicky vyrenderuje otázky dotazníka a pri novom dotazníku prepne kartu."""
        self.questionnaire_panel.render_questionnaire(questionnaire)
        if questionnaire is not None and questionnaire.questions:
            self.center_tabs.setCurrentWidget(self.questionnaire_panel)

    def collect_questionnaire_answers(self) -> tuple[list[QuestionAnswer], str]:
        """Zozbiera odpovede z aktívneho panelu dotazníka."""
        return self.questionnaire_panel.collect_answers()
