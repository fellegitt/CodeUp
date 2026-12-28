from __future__ import annotations
#FP: [V3|ui:C] | Deklaratívne hlavné okno CodeUp vo VS Code štýle s ikonovým Activity Barom, File menu a dropdownom cieľa.
#FD: id=ui.main_window.view | triggers=render_wip_state,set_tooltips_enabled,set_test_output | inputs=WipState,Questionnaire | outputs=MainWindowSignals

from collections.abc import Sequence

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMainWindow,
    QPlainTextEdit,
    QSplitter,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.domain.constants import CODING_RULES_COUNT
from src.domain.enums import PromptTarget
from src.domain.models_wip import (
    ImprovementProposal,
    QuestionAnswerInput,
    Questionnaire,
    StoredQuestionAnswer,
    WipRoundStats,
    WipTask,
)
from src.gui.components.collapsible_sidebar import CollapsibleSidebar
from src.gui.components.file_tree import FileTreePanel
from src.gui.components.prompt_editor import PromptEditor
from src.gui.components.questionnaire_panel import QuestionnairePanel
from src.gui.components.wip_card_panel import WipCardPanel
from src.gui.main_window.signals import MainWindowSignals
from src.gui.theme.app_icon import load_app_icon
from src.gui.theme.icons import get_icon, get_switch_icon
from src.gui.theme.stylesheet import apply_tooltip


class MainWindowView(QMainWindow):
    """Hlavné okno CodeUp vo VS Code štýle bez biznisovej logiky."""

    def __init__(self, signals: MainWindowSignals, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.signals = signals
        self._tooltips_enabled = True
        self._last_questionnaire_id: str | None = None
        self.setWindowTitle("CodeUp")
        self.setWindowIcon(load_app_icon())
        self.resize(1340, 820)
        self._build_menu_bar()
        self._build_ui()
        self._connect_signals()
        self._setup_shortcuts()
        self.set_tooltips_enabled(True)

    def _build_menu_bar(self) -> None:
        self.file_menu = self.menuBar().addMenu("Súbor")
        self.project_menu = self.file_menu.addMenu(get_icon("folder_open"), "Projekt")
        self.create_project_action = QAction(get_icon("new_project"), "Vytvoriť projekt...", self)
        self.open_project_action = QAction(get_icon("folder_open"), "Otvoriť projekt...", self)
        self.recent_projects_menu = self.project_menu.addMenu(get_icon("refresh"), "Naposledy otvorené projekty")
        self.project_menu.addAction(self.create_project_action)
        self.project_menu.addAction(self.open_project_action)
        self.project_menu.addMenu(self.recent_projects_menu)
        self.instructions_action = QAction(get_icon("book"), "Inštrukcie", self)
        self.settings_action = QAction(get_icon("settings"), "Nastavenia...", self)
        self.file_menu.addSeparator()
        self.file_menu.addAction(self.instructions_action)
        self.file_menu.addAction(self.settings_action)

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        root_layout.addWidget(self._build_top_bar(central))

        self.splitter = QSplitter(Qt.Orientation.Horizontal, central)
        self.splitter.addWidget(self._build_left_nav_panel())
        self.splitter.addWidget(self._build_center_workspace())
        self.file_tree = FileTreePanel(self)
        self.right_sidebar = CollapsibleSidebar("Súbory projektu", self.file_tree, parent=self.splitter)
        self.splitter.addWidget(self.right_sidebar)
        self.splitter.setSizes([48, 932, 360])
        root_layout.addWidget(self.splitter, 1)

        status_row = QHBoxLayout()
        status_row.setContentsMargins(8, 4, 8, 4)
        status_row.setSpacing(8)
        self.status_label = QLabel("Pripravené.", central)
        self.status_label.setObjectName("mutedLabel")
        self.info_budget_label = QLabel("Rozpočet: 0 súborov", central)
        self.info_budget_label.setObjectName("mutedLabel")
        self.cancel_bg_btn = self._make_tool_btn(central, "cancel", obj_name="dangerButton", icon_color="#FFFFFF")
        self.cancel_bg_btn.setEnabled(False)
        status_row.addWidget(self.status_label, 1)
        status_row.addWidget(self.info_budget_label)
        status_row.addWidget(self.cancel_bg_btn)
        root_layout.addLayout(status_row)

    def _make_tool_btn(
        self,
        parent: QWidget,
        icon_name: str,
        text: str = "",
        obj_name: str = "iconActionBtn",
        icon_color: str | None = None,
    ) -> QToolButton:
        btn = QToolButton(parent)
        btn.setObjectName(obj_name)
        btn.setIcon(get_icon(icon_name, color=icon_color))
        btn.setAutoRaise(True)
        if text:
            btn.setText(text)
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        else:
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        return btn

    def _build_top_bar(self, parent: QWidget) -> QFrame:
        bar = QFrame(parent)
        bar.setObjectName("topBar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(8, 4, 8, 4)
        row.setSpacing(6)

        self.project_title_label = QLabel("Projekt: (neotvorený)", bar)
        self.recent_projects_combo = QComboBox(bar)
        self.recent_projects_combo.setMinimumWidth(220)
        self.recent_projects_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.recent_projects_combo.activated.connect(self._on_recent_project_activated)

        self.token_badge = QLabel("0 tok", bar)
        self.token_badge.setObjectName("tokenBadge")

        self.open_project_btn = self._make_tool_btn(bar, "folder_open")
        self.refresh_map_btn = self._make_tool_btn(bar, "refresh")
        self.rules_btn = self._make_tool_btn(bar, "rules")
        self.overview_btn = self._make_tool_btn(bar, "overview")
        self.run_tests_btn = self._make_tool_btn(bar, "play")
        self.settings_btn = self._make_tool_btn(bar, "settings")

        row.addWidget(self.project_title_label)
        row.addWidget(self.recent_projects_combo)
        row.addWidget(self.token_badge)
        for btn in (
            self.open_project_btn,
            self.refresh_map_btn,
            self.rules_btn,
            self.overview_btn,
            self.run_tests_btn,
            self.settings_btn,
        ):
            row.addWidget(btn)
        row.addStretch(1)
        return bar

    def _build_left_nav_panel(self) -> QFrame:
        panel = QFrame(self)
        panel.setObjectName("navSidebar")
        panel.setFixedWidth(48)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(2, 6, 2, 6)
        layout.setSpacing(4)

        self.nav_prompt_btn = self._make_tool_btn(panel, "prompt", obj_name="navButton")
        self.nav_wip_btn = self._make_tool_btn(panel, "wip", obj_name="navButton")
        self.nav_questionnaire_btn = self._make_tool_btn(panel, "questionnaire", obj_name="navButton")
        self._nav_buttons = [self.nav_prompt_btn, self.nav_wip_btn, self.nav_questionnaire_btn]
        for idx, btn in enumerate(self._nav_buttons):
            btn.setIconSize(QSize(22, 22))
            btn.setFixedSize(42, 42)
            btn.clicked.connect(lambda _=False, i=idx: self._select_nav_index(i))
            layout.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)

        layout.addStretch(1)
        return panel

    def _build_center_workspace(self) -> QFrame:
        panel = QFrame(self)
        panel.setObjectName("panelCard")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self.center_stack = QStackedWidget(panel)
        self.center_stack.addWidget(self._build_prompt_page())
        self.wip_panel = WipCardPanel(panel)
        self.questionnaire_panel = QuestionnairePanel(panel)
        self.center_stack.addWidget(self.wip_panel)
        self.center_stack.addWidget(self.questionnaire_panel)
        self.center_stack.currentChanged.connect(self._sync_nav_buttons)
        self._sync_nav_buttons(0)
        layout.addWidget(self.center_stack, 1)
        return panel

    def _build_prompt_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)
        self.include_overview_check = QCheckBox("Pripojiť OVERVIEW.md", page)
        self.include_overview_check.setChecked(True)
        self.copy_as_text_check = QCheckBox("Kopírovať ako text", page)
        self.copy_as_text_check.setChecked(False)
        self.prompt_target_combo = QComboBox(page)
        self.prompt_target_combo.addItem("Gemini", PromptTarget.GEMINI.value)
        self.prompt_target_combo.addItem("AI Studio", PromptTarget.AI_STUDIO.value)

        toolbar.addWidget(self.include_overview_check)
        toolbar.addWidget(self.copy_as_text_check)
        toolbar.addWidget(self.prompt_target_combo)
        toolbar.addStretch(1)

        self.clipboard_scan_btn = QToolButton(page)
        self.clipboard_scan_btn.setObjectName("iconActionBtn")
        self.clipboard_scan_btn.setCheckable(True)
        self.clipboard_scan_btn.setChecked(False)
        self.clipboard_scan_btn.setAutoRaise(True)
        self.clipboard_scan_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.clipboard_scan_btn.setIcon(get_switch_icon(False))
        self.clipboard_scan_btn.toggled.connect(self._on_clipboard_scan_toggled)

        self.pack_btn = self._make_tool_btn(page, "pack", obj_name="primaryButton", icon_color="#FFFFFF")
        self.retry_paste_btn = self._make_tool_btn(page, "refresh")
        self.retry_paste_btn.setEnabled(False)
        self.audit_btn = self._make_tool_btn(page, "audit")
        self.apply_btn = self._make_tool_btn(page, "apply")
        self.undo_btn = self._make_tool_btn(page, "undo", obj_name="dangerButton", icon_color="#FFFFFF")
        for btn in (self.clipboard_scan_btn, self.pack_btn, self.retry_paste_btn, self.audit_btn, self.apply_btn, self.undo_btn):
            toolbar.addWidget(btn)
        layout.addLayout(toolbar)

        self.prompt_edit = PromptEditor(page)
        layout.addWidget(self.prompt_edit, 3)

        tests_hdr = QHBoxLayout()
        tests_hdr.addWidget(QLabel("Výstup lokálnych testov:", page), 1)
        self.prepare_fix_btn = self._make_tool_btn(page, "fix")
        self.prepare_fix_btn.setEnabled(False)
        tests_hdr.addWidget(self.prepare_fix_btn)
        layout.addLayout(tests_hdr)

        self.test_output_edit = QPlainTextEdit(page)
        self.test_output_edit.setReadOnly(True)
        layout.addWidget(self.test_output_edit, 1)
        return page

    @property
    def center_tabs(self) -> QStackedWidget:
        """Kompatibilný prístup k prepínaču stredných pohľadov."""
        return self.center_stack

    @property
    def wip_list(self) -> QListWidget:
        """Kompatibilný prístup k zoznamu WIP úloh."""
        return self.wip_panel.wip_list

    @property
    def proposals_list(self) -> QListWidget:
        """Kompatibilný prístup k zoznamu návrhov vylepšení."""
        return self.wip_panel.proposals_list

    def selected_prompt_target(self) -> PromptTarget:
        """Vráti vybraný cieľ prilepenia promptu zo schránky."""
        raw = str(self.prompt_target_combo.currentData() or PromptTarget.GEMINI.value)
        return PromptTarget(raw)

    def _select_nav_index(self, index: int) -> None:
        self.center_stack.setCurrentIndex(index)
        self.signals.navigation_changed.emit(index)

    def _sync_nav_buttons(self, active_idx: int) -> None:
        for idx, btn in enumerate(self._nav_buttons):
            btn.setProperty("active", "true" if idx == active_idx else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _on_clipboard_scan_toggled(self, checked: bool) -> None:
        self.clipboard_scan_btn.setIcon(get_switch_icon(checked))
        self.signals.clipboard_scan_toggled.emit(checked)

    def _connect_signals(self) -> None:
        self.create_project_action.triggered.connect(self.signals.create_project_requested.emit)
        self.open_project_action.triggered.connect(lambda: self.signals.open_project_requested.emit(""))
        self.instructions_action.triggered.connect(self.signals.open_instructions_dialog_requested.emit)
        self.settings_action.triggered.connect(self.signals.open_settings_dialog_requested.emit)
        self.open_project_btn.clicked.connect(lambda: self.signals.open_project_requested.emit(""))
        self.refresh_map_btn.clicked.connect(self.signals.refresh_map_requested.emit)
        self.rules_btn.clicked.connect(self.signals.open_rules_editor_requested.emit)
        self.overview_btn.clicked.connect(self.signals.open_overview_dialog_requested.emit)
        self.settings_btn.clicked.connect(self.signals.open_settings_dialog_requested.emit)
        self.file_tree.auto_select_requested.connect(self.signals.auto_select_wip_requested.emit)
        self.file_tree.git_select_requested.connect(self.signals.git_select_requested.emit)
        self.right_sidebar.toggled.connect(self.signals.sidebar_toggled.emit)
        self.prompt_edit.screenshot_pasted.connect(self.signals.screenshot_pasted.emit)
        self.prompt_edit.screenshot_removed.connect(self.signals.screenshot_removed.emit)
        self.wip_panel.add_task_requested.connect(self.signals.add_wip_task_requested.emit)
        self.wip_panel.toggle_priority_requested.connect(self.signals.toggle_priority_requested.emit)
        self.wip_panel.delete_task_requested.connect(self.signals.delete_wip_task_requested.emit)
        self.wip_panel.clear_completed_requested.connect(self.signals.clear_completed_requested.emit)
        self.wip_panel.approve_proposal_requested.connect(self.signals.approve_proposal_requested.emit)
        self.wip_panel.reject_proposal_requested.connect(self.signals.reject_proposal_requested.emit)
        self.questionnaire_panel.save_requested.connect(self.signals.save_questionnaire_requested.emit)
        self.pack_btn.clicked.connect(self.signals.pack_requested.emit)
        self.retry_paste_btn.clicked.connect(self.signals.retry_paste_requested.emit)
        self.audit_btn.clicked.connect(self.signals.overview_audit_requested.emit)
        self.apply_btn.clicked.connect(self.signals.apply_clipboard_requested.emit)
        self.undo_btn.clicked.connect(self.signals.undo_requested.emit)
        self.run_tests_btn.clicked.connect(self.signals.run_tests_requested.emit)
        self.prepare_fix_btn.clicked.connect(self.signals.prepare_fix_prompt_requested.emit)
        self.cancel_bg_btn.clicked.connect(self.signals.cancel_background_requested.emit)

    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+Shift+C"), self, self.signals.pack_requested.emit)
        QShortcut(QKeySequence("Ctrl+Shift+V"), self, self.signals.apply_clipboard_requested.emit)
        QShortcut(QKeySequence("Ctrl+T"), self, self.signals.run_tests_requested.emit)
        QShortcut(QKeySequence("Ctrl+R"), self, self.signals.refresh_map_requested.emit)
        QShortcut(QKeySequence("Ctrl+F"), self, self._focus_file_filter)

    def _focus_file_filter(self) -> None:
        if not self.right_sidebar.is_expanded():
            self.right_sidebar.set_expanded(True)
        self.file_tree.filter_edit.setFocus()
        self.file_tree.filter_edit.selectAll()

    def _on_recent_project_activated(self, index: int) -> None:
        path = str(self.recent_projects_combo.itemData(index) or "").strip()
        if path:
            self.signals.open_project_requested.emit(path)

    def set_recent_projects(self, paths: Sequence[str], current_path: str = "") -> None:
        """Naplní zoznam nedávnych projektov v comboboxe aj vo File menu."""
        self.recent_projects_combo.blockSignals(True)
        self.recent_projects_combo.clear()
        self.recent_projects_menu.clear()
        for idx, raw_path in enumerate(paths):
            label = raw_path.replace("\\", "/").rstrip("/").split("/")[-1] or raw_path
            self.recent_projects_combo.addItem(f"{label} — {raw_path}", raw_path)
            if current_path and raw_path == current_path:
                self.recent_projects_combo.setCurrentIndex(idx)
            act = QAction(f"{label} — {raw_path}", self)
            act.triggered.connect(lambda _=False, p=raw_path: self.signals.open_project_requested.emit(p))
            self.recent_projects_menu.addAction(act)
        if not paths:
            empty_act = QAction("(Žiadne nedávne projekty)", self)
            empty_act.setEnabled(False)
            self.recent_projects_menu.addAction(empty_act)
        self.recent_projects_combo.setVisible(bool(paths))
        self.recent_projects_combo.blockSignals(False)

    def set_tooltips_enabled(self, enabled: bool) -> None:
        """Aplikuje alebo skryje slovenské tooltipy na všetkých ovládacích prvkoch."""
        self._tooltips_enabled = enabled
        self.file_tree.set_tooltips_enabled(enabled)
        self.right_sidebar.set_tooltips_enabled(enabled)
        self.prompt_edit.set_tooltips_enabled(enabled)
        self.wip_panel.set_tooltips_enabled(enabled)
        self.questionnaire_panel.set_tooltips_enabled(enabled)
        tooltips = {
            self.recent_projects_combo: "Rýchle prepnutie medzi nedávno otvorenými projektmi.",
            self.token_badge: "Odhadovaný celkový počet tokenov vybraného kontextu.",
            self.open_project_btn: "Otvorí priečinok projektu a zdeteguje profil.",
            self.refresh_map_btn: "Inkrementálne pregeneruje .codeup/map.txt a docs/OVERVIEW.md (Ctrl+R).",
            self.rules_btn: f"Otvorí editor {CODING_RULES_COUNT} Coding Rules, limitov a testovacích príkazov.",
            self.overview_btn: "Zobrazí súhrn projektu docs/OVERVIEW.md.",
            self.settings_btn: "Otvorí nastavenia URL odkazov pre Gemini a AI Studio.",
            self.nav_prompt_btn: "Zobrazí editor zadania, screenshoty a výstup lokálnych testov.",
            self.nav_wip_btn: "Zobrazí frontu WIP úloh a návrhy na vylepšenie.",
            self.nav_questionnaire_btn: "Zobrazí interaktívny dotazník od AI.",
            self.include_overview_check: "Zahrnie obsah docs/OVERVIEW.md do hlavičky vygenerovaného promptu.",
            self.copy_as_text_check: "Skopíruje prompt ako čistý text do schránky (vhodné pre webové chaty).",
            self.prompt_target_combo: "Výber cieľovej služby pre prilepenie promptu zo schránky (Gemini alebo AI Studio).",
            self.clipboard_scan_btn: "Zapne alebo vypne 1-sekundové automatické skenovanie schránky (vypnuté = sivé).",
            self.pack_btn: "Štart: zostaví čerstvý balík, otvorí zvolenú AI službu a bezpečne vloží cez Ctrl+V (Ctrl+Shift+C).",
            self.retry_paste_btn: "Vložiť znova: zostaví čerstvý balík a znova sa pokúsi vložiť ho do prehliadača cez Ctrl+V.",
            self.audit_btn: "Pripraví Overview / Audit balenie projektu do schránky.",
            self.apply_btn: "Načíta AI odpoveď zo schránky, zvaliduje patch a uloží Undo snapshot (Ctrl+Shift+V).",
            self.undo_btn: "Obnoví pôvodný stav súborov z posledného Undo snapshotu.",
            self.run_tests_btn: "Spustí lokálne testy a lint projektu a aktualizuje WIP stavy (Ctrl+T).",
            self.prepare_fix_btn: "Zaškrtne zlyhané testy a test_failed WIP súbory a predvyplní opravný prompt.",
            self.cancel_bg_btn: "Zruší práve bežiacu úlohu na pozadí.",
            self.test_output_edit: "Kompaktný výstup posledného behu lokálnych testov.",
        }
        for widget, text in tooltips.items():
            apply_tooltip(widget, text, enabled)

    def set_project_header(self, name: str, platform: str) -> None:
        """Nastaví titulok otvoreného projektu v hornej lište."""
        self.project_title_label.setText(f"Projekt: {name} ({platform})")

    def set_token_badge(self, tokens: int, summary_text: str = "") -> None:
        """Aktualizuje token badge v hornej lište aj informačnú kartu vľavo."""
        self.token_badge.setText(f"{max(0, tokens)} tok")
        if summary_text:
            self.info_budget_label.setText(summary_text)

    def set_status_text(self, message: str) -> None:
        """Aktualizuje spodný stavový riadok."""
        self.status_label.setText(message)

    def set_undo_count(self, count: int) -> None:
        """Aktualizuje tooltip tlačidla Undo s počtom dostupných krokov."""
        tip = f"Obnoví pôvodný stav súborov z posledného Undo snapshotu (dostupné: {max(0, count)})."
        apply_tooltip(self.undo_btn, tip, self._tooltips_enabled)

    def set_retry_paste_enabled(self, enabled: bool) -> None:
        """Aktivuje alebo deaktivuje záložné tlačidlo Vložiť znova."""
        self.retry_paste_btn.setEnabled(enabled)

    def set_busy(self, busy: bool, status_text: str = "") -> None:
        """Prepne zablokovanie akčných tlačidiel a povolí zrušenie počas behu úlohy."""
        for btn in (self.pack_btn, self.audit_btn, self.apply_btn, self.undo_btn, self.run_tests_btn):
            btn.setEnabled(not busy)
        if busy:
            self.retry_paste_btn.setEnabled(False)
        self.cancel_bg_btn.setEnabled(busy)
        if status_text:
            self.set_status_text(status_text)

    def set_test_output(self, text: str, failed: bool = False) -> None:
        """Nastaví text výstupu testov a aktivuje tlačidlo Pripraviť Fix prompt pri zlyhaní."""
        self.test_output_edit.setPlainText(text)
        self.prepare_fix_btn.setEnabled(failed)

    def render_round_stats(self, stats: WipRoundStats) -> None:
        """Vykreslí horný pruh štatistík kola vo WIP karte."""
        self.wip_panel.render_round_stats(stats)

    def render_wip_tasks(self, tasks: tuple[WipTask, ...]) -> None:
        """Vykreslí WIP úlohy do WIP karty."""
        self.wip_panel.render_tasks(tasks)

    def render_proposals(self, proposals: tuple[ImprovementProposal, ...]) -> None:
        """Vykreslí čakajúce návrhy na vylepšenie vo WIP karte."""
        self.wip_panel.render_proposals(proposals)

    def render_questionnaire(
        self,
        questionnaire: Questionnaire | None,
        saved_answers: Sequence[StoredQuestionAnswer] = (),
    ) -> None:
        """Vyrenderuje dotazník s predvyplnenými odpoveďami a prepne pohľad len pri novom ID."""
        self.questionnaire_panel.render_questionnaire(questionnaire, saved_answers=saved_answers)
        if questionnaire is not None and questionnaire.questions:
            if questionnaire.questionnaire_id != self._last_questionnaire_id:
                self._last_questionnaire_id = questionnaire.questionnaire_id
                self.center_stack.setCurrentWidget(self.questionnaire_panel)
        else:
            self._last_questionnaire_id = None

    def collect_questionnaire_answers(self) -> tuple[list[QuestionAnswerInput], str]:
        """Zozbiera odpovede z aktívneho panelu dotazníka."""
        return self.questionnaire_panel.collect_answers()
