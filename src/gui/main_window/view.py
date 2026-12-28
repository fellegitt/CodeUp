from __future__ import annotations
#FP: [V3|ui:C] | Minimalistické hlavné okno CodeUp (Sophisticated Simple) bez Activity Baru a OVERVIEW subsystému.
#FD: id=ui.main_window.view | triggers=set_tooltips_enabled,set_wip_badge,show_auto_continue_banner | inputs=Qt_events | outputs=MainWindowSignals

from collections.abc import Sequence

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPlainTextEdit,
    QSplitter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.domain.constants import DEFAULT_PROJECT_ACCENT
from src.domain.enums import PromptTarget
from src.domain.models_project import deterministic_project_accent, normalize_hex_color
from src.gui.components.collapsible_sidebar import CollapsibleSidebar
from src.gui.components.file_tree import FileTreePanel
from src.gui.components.prompt_editor import PromptEditor
from src.gui.main_window.signals import MainWindowSignals
from src.gui.theme.app_icon import load_app_icon
from src.gui.theme.icons import get_color_dot_icon, get_icon, get_switch_icon
from src.gui.theme.stylesheet import apply_theme, apply_tooltip, readable_text_on_color


class MainWindowView(QMainWindow):
    """Jedna čistá obrazovka CodeUp podľa plan.md kap. 5.8 bez biznisovej logiky."""

    def __init__(self, signals: MainWindowSignals, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.signals = signals
        self._tooltips_enabled = True
        self._accent_color = DEFAULT_PROJECT_ACCENT
        self.setWindowTitle("CodeUp")
        self.setWindowIcon(load_app_icon())
        self.resize(1280, 780)
        self._build_menu_bar()
        self._build_ui()
        self._connect_signals()
        self._setup_shortcuts()
        self.set_tooltips_enabled(True)

    def _build_menu_bar(self) -> None:
        self.file_menu = self.menuBar().addMenu("Súbor")
        self.create_project_action = QAction(get_icon("new_project"), "Vytvoriť projekt...", self)
        self.open_project_action = QAction(get_icon("folder_open"), "Otvoriť projekt...", self)
        self.recent_projects_menu = self.file_menu.addMenu(get_icon("refresh"), "Naposledy otvorené projekty")
        self.refresh_map_action = QAction(get_icon("refresh"), "Obnoviť mapu projektu", self)
        self.wip_action = QAction(get_icon("wip"), "WIP úlohy...", self)
        self.settings_action = QAction(get_icon("settings"), "Nastavenia...", self)
        self.file_menu.addAction(self.create_project_action)
        self.file_menu.addAction(self.open_project_action)
        self.file_menu.addMenu(self.recent_projects_menu)
        self.file_menu.addSeparator()
        self.file_menu.addAction(self.refresh_map_action)
        self.file_menu.addAction(self.wip_action)
        self.file_menu.addAction(self.settings_action)

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        root_layout.addWidget(self._build_top_bar(central))

        self.splitter = QSplitter(Qt.Orientation.Horizontal, central)
        self.splitter.addWidget(self._build_center_workspace())
        self.file_tree = FileTreePanel(self)
        self.right_sidebar = CollapsibleSidebar("Súbory projektu", self.file_tree, parent=self.splitter)
        self.right_sidebar.set_expanded(False)
        self.splitter.addWidget(self.right_sidebar)
        self.splitter.setSizes([1240, 34])
        root_layout.addWidget(self.splitter, 1)

        root_layout.addLayout(self._build_status_bar(central))

    def _build_status_bar(self, parent: QWidget) -> QHBoxLayout:
        status_row = QHBoxLayout()
        status_row.setContentsMargins(8, 4, 8, 4)
        status_row.setSpacing(8)
        self.status_label = QLabel("Pripravené.", parent)
        self.status_label.setObjectName("mutedLabel")
        self.info_budget_label = QLabel("Rozpočet: 0 súborov", parent)
        self.info_budget_label.setObjectName("mutedLabel")
        self.cancel_bg_btn = self._make_tool_btn(parent, "cancel", obj_name="dangerButton", icon_color="#FFFFFF")
        self.cancel_bg_btn.setEnabled(False)
        status_row.addWidget(self.status_label, 1)
        status_row.addWidget(self.info_budget_label)
        status_row.addWidget(self.cancel_bg_btn)
        return status_row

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

    def _make_switch_btn(self, parent: QWidget) -> QToolButton:
        btn = QToolButton(parent)
        btn.setObjectName("iconActionBtn")
        btn.setCheckable(True)
        btn.setChecked(False)
        btn.setAutoRaise(True)
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        btn.setIcon(get_switch_icon(False))
        return btn

    def _build_top_bar(self, parent: QWidget) -> QFrame:
        bar = QFrame(parent)
        bar.setObjectName("topBar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(8, 4, 8, 4)
        row.setSpacing(6)

        self.project_title_label = QLabel("Projekt: (neotvorený)", bar)
        self.recent_projects_combo = QComboBox(bar)
        self.recent_projects_combo.setMinimumWidth(180)
        self.recent_projects_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.recent_projects_combo.activated.connect(self._on_recent_project_activated)
        self.open_project_btn = self._make_tool_btn(bar, "folder_open")

        self.prompt_target_combo = QComboBox(bar)
        self.prompt_target_combo.addItem("Gemini", PromptTarget.GEMINI.value)
        self.prompt_target_combo.addItem("AI Studio", PromptTarget.AI_STUDIO.value)

        self.auto_mode_label = QLabel("Auto", bar)
        self.auto_mode_label.setObjectName("mutedLabel")
        self.auto_mode_btn = self._make_switch_btn(bar)

        self.clipboard_scan_label = QLabel("Schránka", bar)
        self.clipboard_scan_label.setObjectName("mutedLabel")
        self.clipboard_scan_btn = self._make_switch_btn(bar)

        self.wip_btn = self._make_tool_btn(bar, "wip")
        self.wip_badge_label = QLabel("0", bar)
        self.wip_badge_label.setObjectName("wipBadge")
        self.wip_badge_label.setProperty("failed", "false")

        self.settings_btn = self._make_tool_btn(bar, "settings")
        self.undo_btn = self._make_tool_btn(bar, "undo", obj_name="dangerButton", icon_color="#FFFFFF")
        self.run_tests_btn = self._make_tool_btn(bar, "play")
        self.toggle_files_btn = self._make_tool_btn(bar, "sidebar_right")
        self.toggle_files_btn.setCheckable(True)
        self.toggle_files_btn.setChecked(False)

        row.addWidget(self.project_title_label)
        row.addWidget(self.recent_projects_combo)
        row.addWidget(self.open_project_btn)
        row.addWidget(self.prompt_target_combo)
        row.addStretch(1)
        row.addWidget(self.auto_mode_label)
        row.addWidget(self.auto_mode_btn)
        row.addWidget(self.clipboard_scan_label)
        row.addWidget(self.clipboard_scan_btn)
        row.addWidget(self.wip_btn)
        row.addWidget(self.wip_badge_label)
        row.addWidget(self.settings_btn)
        row.addWidget(self.undo_btn)
        row.addWidget(self.run_tests_btn)
        row.addWidget(self.toggle_files_btn)
        return bar

    def _build_auto_continue_banner(self, parent: QWidget) -> QFrame:
        banner = QFrame(parent)
        banner.setObjectName("autoContinueBanner")
        row = QHBoxLayout(banner)
        row.setContentsMargins(8, 4, 8, 4)
        row.setSpacing(8)
        self.auto_continue_label = QLabel("Auto-Continue za 3 s...", banner)
        self.auto_continue_now_btn = self._make_tool_btn(banner, "play", text="Hneď", obj_name="primaryButton", icon_color="#FFFFFF")
        self.auto_continue_cancel_btn = self._make_tool_btn(banner, "close", text="Zrušiť")
        row.addWidget(self.auto_continue_label, 1)
        row.addWidget(self.auto_continue_now_btn)
        row.addWidget(self.auto_continue_cancel_btn)
        banner.setVisible(False)
        return banner

    def _build_center_workspace(self) -> QFrame:
        panel = QFrame(self)
        panel.setObjectName("panelCard")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self.auto_continue_banner = self._build_auto_continue_banner(panel)
        layout.addWidget(self.auto_continue_banner)

        self.prompt_edit = PromptEditor(panel)
        self.screenshot_strip = self.prompt_edit.screenshot_strip
        layout.addWidget(self.prompt_edit, 3)

        action_row = QHBoxLayout()
        action_row.setSpacing(6)
        self.pack_btn = self._make_tool_btn(panel, "pack", text="Štart", obj_name="primaryButton", icon_color="#FFFFFF")
        self.retry_paste_btn = self._make_tool_btn(panel, "refresh", text="Vložiť znova")
        self.retry_paste_btn.setEnabled(False)
        self.apply_btn = self._make_tool_btn(panel, "apply", text="Aplikovať")
        self.copy_as_text_check = QCheckBox("Ako text", panel)
        self.copy_as_text_check.setChecked(False)
        self.token_badge = QLabel("0 tok", panel)
        self.token_badge.setObjectName("tokenBadge")

        action_row.addWidget(self.pack_btn)
        action_row.addWidget(self.retry_paste_btn)
        action_row.addWidget(self.apply_btn)
        action_row.addWidget(self.copy_as_text_check)
        action_row.addStretch(1)
        action_row.addWidget(self.token_badge)
        layout.addLayout(action_row)

        log_hdr = QHBoxLayout()
        log_hdr.addWidget(QLabel("Log posledného kola:", panel), 1)
        self.prepare_fix_btn = self._make_tool_btn(panel, "fix")
        self.prepare_fix_btn.setEnabled(False)
        log_hdr.addWidget(self.prepare_fix_btn)
        layout.addLayout(log_hdr)

        self.test_output_edit = QPlainTextEdit(panel)
        self.test_output_edit.setReadOnly(True)
        layout.addWidget(self.test_output_edit, 1)
        return panel

    def selected_prompt_target(self) -> PromptTarget:
        """Vráti vybraný cieľ prilepenia promptu (Gemini alebo AI Studio)."""
        raw = str(self.prompt_target_combo.currentData() or PromptTarget.GEMINI.value)
        return PromptTarget(raw)

    def _on_auto_mode_toggled(self, checked: bool) -> None:
        self.auto_mode_btn.setIcon(get_switch_icon(checked, active_color=self._accent_color))
        self.signals.auto_mode_toggled.emit(checked)

    def _on_clipboard_scan_toggled(self, checked: bool) -> None:
        self.clipboard_scan_btn.setIcon(get_switch_icon(checked, active_color=self._accent_color))
        self.signals.clipboard_scan_toggled.emit(checked)

    def apply_accent_theme(self, accent_color: str) -> None:
        """Dynamicky aplikuje farbu aktívneho projektu na stylesheet a akcentové ikonky."""
        resolved = normalize_hex_color(accent_color) or DEFAULT_PROJECT_ACCENT
        self._accent_color = resolved
        app = QApplication.instance()
        if isinstance(app, QApplication):
            apply_theme(app, resolved)
        primary_icon_color = readable_text_on_color(resolved)
        self.refresh_map_action.setIcon(get_icon("refresh", accent_color=resolved))
        self.retry_paste_btn.setIcon(get_icon("refresh", accent_color=resolved))
        self.toggle_files_btn.setIcon(get_icon("sidebar_right", accent_color=resolved))
        self.pack_btn.setIcon(get_icon("pack", color=primary_icon_color))
        self.auto_continue_now_btn.setIcon(get_icon("play", color=primary_icon_color))
        self.auto_mode_btn.setIcon(get_switch_icon(self.auto_mode_btn.isChecked(), active_color=resolved))
        self.clipboard_scan_btn.setIcon(
            get_switch_icon(self.clipboard_scan_btn.isChecked(), active_color=resolved)
        )

    def _on_toggle_files_clicked(self, checked: bool) -> None:
        self.right_sidebar.set_expanded(checked)

    def _on_sidebar_toggled(self, expanded: bool) -> None:
        self.toggle_files_btn.blockSignals(True)
        self.toggle_files_btn.setChecked(expanded)
        self.toggle_files_btn.blockSignals(False)
        self.signals.sidebar_toggled.emit(expanded)

    def _connect_signals(self) -> None:
        self.create_project_action.triggered.connect(self.signals.create_project_requested.emit)
        self.open_project_action.triggered.connect(lambda: self.signals.open_project_requested.emit(""))
        self.refresh_map_action.triggered.connect(self.signals.refresh_map_requested.emit)
        self.wip_action.triggered.connect(self.signals.open_wip_dialog_requested.emit)
        self.settings_action.triggered.connect(self.signals.open_settings_dialog_requested.emit)
        self.open_project_btn.clicked.connect(lambda: self.signals.open_project_requested.emit(""))
        self.auto_mode_btn.toggled.connect(self._on_auto_mode_toggled)
        self.clipboard_scan_btn.toggled.connect(self._on_clipboard_scan_toggled)
        self.auto_continue_now_btn.clicked.connect(self.signals.auto_continue_now_requested.emit)
        self.auto_continue_cancel_btn.clicked.connect(self.signals.auto_continue_cancelled.emit)
        self.wip_btn.clicked.connect(self.signals.open_wip_dialog_requested.emit)
        self.settings_btn.clicked.connect(self.signals.open_settings_dialog_requested.emit)
        self.undo_btn.clicked.connect(self.signals.undo_requested.emit)
        self.run_tests_btn.clicked.connect(self.signals.run_tests_requested.emit)
        self.toggle_files_btn.toggled.connect(self._on_toggle_files_clicked)
        self.right_sidebar.toggled.connect(self._on_sidebar_toggled)
        self.prompt_edit.screenshot_pasted.connect(self.signals.screenshot_pasted.emit)
        self.prompt_edit.screenshot_removed.connect(self.signals.screenshot_removed.emit)
        self.pack_btn.clicked.connect(self.signals.pack_requested.emit)
        self.retry_paste_btn.clicked.connect(self.signals.retry_paste_requested.emit)
        self.apply_btn.clicked.connect(self.signals.apply_clipboard_requested.emit)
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

    def set_recent_projects(
        self,
        paths: Sequence[str],
        current_path: str = "",
        project_colors: dict[str, str] | None = None,
    ) -> None:
        """Naplní zoznam nedávnych projektov s farebnými guličkami v comboboxe aj v menu."""
        color_map = project_colors or {}
        self.recent_projects_combo.blockSignals(True)
        self.recent_projects_combo.clear()
        self.recent_projects_menu.clear()
        for idx, raw_path in enumerate(paths):
            label = raw_path.replace("\\", "/").rstrip("/").split("/")[-1] or raw_path
            dot_hex = color_map.get(raw_path) or deterministic_project_accent(raw_path)
            dot_icon = get_color_dot_icon(dot_hex)
            self.recent_projects_combo.addItem(dot_icon, f"{label} — {raw_path}", raw_path)
            if current_path and raw_path == current_path:
                self.recent_projects_combo.setCurrentIndex(idx)
            act = QAction(dot_icon, f"{label} — {raw_path}", self)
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
        tooltips = {
            self.recent_projects_combo: "Rýchle prepnutie medzi nedávno otvorenými projektmi.",
            self.open_project_btn: "Otvorí priečinok projektu a zdeteguje profil.",
            self.prompt_target_combo: "Výber cieľovej AI služby (Gemini alebo AI Studio).",
            self.auto_mode_btn: "Prepne Auto režim (vypnuté = sivé #858585).",
            self.clipboard_scan_btn: "Zapne alebo vypne skener schránky (vypnuté = sivé #858585).",
            self.wip_btn: "Otvorí dialóg WIP úloh projektu.",
            self.wip_badge_label: "Počet otvorených a zlyhaných (test_failed) WIP úloh.",
            self.settings_btn: "Otvorí nastavenia aplikácie a projektu.",
            self.undo_btn: "Rollback: obnoví zdrojové súbory aj wip_state.json zo zálohy.",
            self.run_tests_btn: "Spustí lokálne testy a lint projektu (Ctrl+T).",
            self.toggle_files_btn: "Zobrazí alebo skryje pravý opt-in panel so stromom súborov (Ctrl+F).",
            self.auto_continue_now_btn: "Spustí ďalšie kolo okamžite bez čakania.",
            self.auto_continue_cancel_btn: "Zruší automatické pokračovanie.",
            self.pack_btn: "Štart: zostaví čerstvý balík, otvorí AI a bezpečne vloží cez Ctrl+V (Ctrl+Shift+C).",
            self.retry_paste_btn: "Vložiť znova: zostaví čerstvý balík a znova sa pokúsi vložiť cez Ctrl+V.",
            self.apply_btn: "Aplikuje AI odpoveď zo schránky cez LoopWorkflow (Ctrl+Shift+V).",
            self.copy_as_text_check: "Skopíruje prompt ako čistý text do schránky.",
            self.token_badge: "Odhadovaný celkový počet tokenov vybraného kontextu.",
            self.prepare_fix_btn: "Predvyplní opravný prompt pre zlyhané testy.",
            self.cancel_bg_btn: "Zruší práve bežiacu úlohu na pozadí.",
            self.test_output_edit: "Log posledného kola a výstup lokálnych testov.",
        }
        for widget, text in tooltips.items():
            apply_tooltip(widget, text, enabled)

    def set_project_header(self, name: str, platform: str, accent_color: str = "") -> None:
        """Nastaví titulok otvoreného projektu a voliteľne aplikuje jeho akcentovú farbu."""
        self.project_title_label.setText(f"Projekt: {name} ({platform})")
        if accent_color:
            self.apply_accent_theme(accent_color)

    def set_wip_badge(self, open_count: int, failed_count: int = 0) -> None:
        """Aktualizuje odznak otvorených a zlyhaných úloh pri ikone WIP."""
        text = f"{open_count} ({failed_count}!)" if failed_count > 0 else str(max(0, open_count))
        self.wip_badge_label.setText(text)
        self.wip_badge_label.setProperty("failed", "true" if failed_count > 0 else "false")
        self.wip_badge_label.style().unpolish(self.wip_badge_label)
        self.wip_badge_label.style().polish(self.wip_badge_label)

    def show_auto_continue_banner(self, seconds_remaining: int) -> None:
        """Zobrazí nenásilný Auto-Continue banner s odpočtom."""
        self.auto_continue_label.setText(f"Auto-Continue za {max(0, seconds_remaining)} s...")
        self.auto_continue_banner.setVisible(True)

    def hide_auto_continue_banner(self) -> None:
        """Skryje Auto-Continue banner."""
        self.auto_continue_banner.setVisible(False)

    def set_token_badge(self, tokens: int, summary_text: str = "") -> None:
        """Aktualizuje kompaktný token badge a stav rozpočtu."""
        self.token_badge.setText(f"{max(0, tokens)} tok")
        if summary_text:
            self.info_budget_label.setText(summary_text)

    def set_status_text(self, message: str) -> None:
        """Aktualizuje spodný stavový riadok."""
        self.status_label.setText(message)

    def set_undo_count(self, count: int) -> None:
        """Aktualizuje tooltip tlačidla Rollback s počtom dostupných záloh."""
        tip = f"Rollback: obnoví súbory aj wip_state.json (dostupné zálohy: {max(0, count)})."
        apply_tooltip(self.undo_btn, tip, self._tooltips_enabled)

    def set_retry_paste_enabled(self, enabled: bool) -> None:
        """Aktivuje alebo deaktivuje záložné tlačidlo Vložiť znova."""
        self.retry_paste_btn.setEnabled(enabled)

    def set_busy(self, busy: bool, status_text: str = "") -> None:
        """Prepne zablokovanie akčných tlačidiel počas behu úlohy na pozadí."""
        for btn in (self.pack_btn, self.apply_btn, self.undo_btn, self.run_tests_btn):
            btn.setEnabled(not busy)
        if busy:
            self.retry_paste_btn.setEnabled(False)
        self.cancel_bg_btn.setEnabled(busy)
        if status_text:
            self.set_status_text(status_text)

    def set_test_output(self, text: str, failed: bool = False) -> None:
        """Nastaví text logu posledného kola a aktivuje opravné tlačidlo pri zlyhaní."""
        self.test_output_edit.setPlainText(text)
        self.prepare_fix_btn.setEnabled(failed)
