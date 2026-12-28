from __future__ import annotations
#FP: [V3|ui:C] | Moderné, čisté, icon-only hlavné okno CodeUp s ľavou navigáciou (Prompt, WIP) a kompaktnými 24px ikonkami.
#FD: id=ui.main_window.view | triggers=set_tooltips_enabled,set_wip_badge,show_auto_continue_banner | inputs=Qt_events | outputs=MainWindowSignals

from collections.abc import Sequence

from PySide6.QtCore import QPoint, QTimer, Qt
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QProgressBar,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from src.domain.constants import DEFAULT_PROJECT_ACCENT
from src.domain.enums import PromptTarget
from src.domain.models_project import AppearanceConfig, UiPreferences, deterministic_project_accent, normalize_hex_color
from src.gui.components.collapsible_sidebar import CollapsibleSidebar
from src.gui.components.file_tree import FileTreePanel
from src.gui.components.prompt_editor import PromptEditor
from src.gui.components.round_log_table import RoundLogTable
from src.gui.components.tests_panel import TestsPanel
from src.gui.components.wip_panel import WipPanel
from src.gui.main_window.signals import MainWindowSignals
from src.gui.theme.app_icon import load_app_icon
from src.gui.theme.icons import get_color_dot_icon, get_icon, make_icon_button
from src.gui.theme.stylesheet import apply_dark_title_bar, apply_theme, apply_tooltip, readable_text_on_color


class _RuntimeErrorBadge(QFrame):
    """Kompaktný indikátor runtime chýb v status bare (2x klik odošle všetky do opravy AI)."""

    def __init__(self, on_double_click: object, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._on_double_click = on_double_click
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        row = QHBoxLayout(self)
        row.setContentsMargins(4, 0, 4, 0)
        row.setSpacing(4)
        self.icon_label = QLabel(self)
        self.icon_label.setPixmap(get_icon("exclamation", color="#E53924", size=12).pixmap(12, 12))
        self.count_label = QLabel("0", self)
        self.count_label.setObjectName("mutedLabel")
        row.addWidget(self.icon_label)
        row.addWidget(self.count_label)

    def mouseDoubleClickEvent(self, event: object) -> None:
        super().mouseDoubleClickEvent(event)  # type: ignore[arg-type]
        if callable(self._on_double_click):
            self._on_double_click()

    def set_count(self, count: int) -> None:
        n = max(0, count)
        self.count_label.setText(str(n))
        self.count_label.setObjectName("dangerLabel" if n > 0 else "mutedLabel")
        self.count_label.style().unpolish(self.count_label)
        self.count_label.style().polish(self.count_label)
        icon_color = "#E53924" if n > 0 else "#6E7681"
        self.icon_label.setPixmap(get_icon("exclamation", color=icon_color, size=12).pixmap(12, 12))


class MainWindowView(QMainWindow):
    """Hlavné okno CodeUp s ľavou navigáciou Prompt / WIP a kompaktnými 24px ikonkami."""

    def __init__(self, signals: MainWindowSignals, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.signals = signals
        self._tooltips_enabled = True
        self._round_running = False
        self._has_incomplete_round = False
        self._failed_wip_count = 0
        self._appearance = AppearanceConfig()
        self._accent_color = self._appearance.accent_color
        self.setWindowTitle("CodeUp")
        self.setWindowIcon(load_app_icon())
        self.resize(1240, 760)
        self._build_menu_bar()
        self._build_ui()
        self._connect_signals()
        self._setup_shortcuts()
        self.set_tooltips_enabled(True)
        apply_dark_title_bar(self)

    def showEvent(self, event: object) -> None:
        super().showEvent(event)  # type: ignore[arg-type]
        QTimer.singleShot(0, lambda: apply_dark_title_bar(self, color_hex=self._title_bar_hex()))

    def _title_bar_hex(self) -> str:
        return self._accent_color if self._appearance.title_bar_tint else "#1F1F1F"

    def _build_menu_bar(self) -> None:
        bar = self.menuBar()
        self.file_menu = bar.addMenu("Projekt")
        self.create_project_action = QAction(get_icon("new_project"), "Vytvoriť projekt...", self)
        self.open_project_action = QAction(get_icon("folder_open"), "Otvoriť projekt...", self)
        self.recent_projects_menu = self.file_menu.addMenu(get_icon("refresh"), "Naposledy otvorené projekty")
        self.refresh_map_action = QAction(get_icon("refresh"), "Obnoviť mapu projektu", self)
        self.rollback_action = QAction(get_icon("undo"), "Rollback poslednej zmeny", self)
        for item in (self.create_project_action, self.open_project_action):
            self.file_menu.addAction(item)
        self.file_menu.addMenu(self.recent_projects_menu)
        self.file_menu.addSeparator()
        for item in (self.refresh_map_action, self.rollback_action):
            self.file_menu.addAction(item)

        self.instructions_action = bar.addAction("Inštrukcie")

        self.settings_menu = bar.addMenu("Nastavenia")
        self.settings_action = QAction(get_icon("settings"), "Preferencie...", self)
        self.about_action = QAction(get_icon("about"), "O aplikácii...", self)
        self.settings_menu.addAction(self.settings_action)
        self.settings_menu.addSeparator()
        self.settings_menu.addAction(self.about_action)

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_top_bar(central))
        self.task_progress_bar = QProgressBar(central)
        self.task_progress_bar.setObjectName("taskProgressBar")
        self.task_progress_bar.setTextVisible(False)
        self.task_progress_bar.setRange(0, 100)
        self.task_progress_bar.setValue(0)
        root.addWidget(self.task_progress_bar)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        self.splitter = QSplitter(Qt.Orientation.Horizontal, central)
        self.left_nav_bar = self._build_left_nav(self.splitter)
        self.splitter.addWidget(self.left_nav_bar)

        self.center_stack = QStackedWidget(self.splitter)
        self.center_stack.addWidget(self._build_center_workspace())
        self.wip_panel = WipPanel(show_tooltips=True, parent=self.center_stack)
        self.center_stack.addWidget(self.wip_panel)
        self.tests_panel = TestsPanel(show_tooltips=True, parent=self.center_stack)
        self.center_stack.addWidget(self.tests_panel)
        self.splitter.addWidget(self.center_stack)

        self.file_tree = FileTreePanel(self)
        self.right_sidebar = CollapsibleSidebar("Súbory projektu", self.file_tree, parent=self.splitter)
        self.right_sidebar.set_expanded(False)
        self.splitter.addWidget(self.right_sidebar)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        self.splitter.setSizes([78, 1082, 34])
        body.addWidget(self.splitter, 1)

        root.addLayout(body, 1)
        root.addWidget(self._build_status_bar(central))

    def _build_left_nav(self, parent: QWidget) -> QFrame:
        rail = QFrame(parent)
        rail.setObjectName("leftNavBar")
        rail.setMinimumWidth(72)
        rail.setMaximumWidth(260)
        col = QVBoxLayout(rail)
        col.setContentsMargins(4, 6, 4, 6)
        col.setSpacing(6)
        col.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)

        self.nav_group = QButtonGroup(rail)
        self.nav_group.setExclusive(True)

        self.nav_prompt_btn = make_icon_button(rail, "prompt", obj_name="navRailBtn", icon_size=16, checkable=True)
        self.nav_prompt_btn.setChecked(True)
        self.nav_group.addButton(self.nav_prompt_btn, 0)
        col.addWidget(self.nav_prompt_btn, 0, Qt.AlignmentFlag.AlignLeft)

        wip_row = QHBoxLayout()
        wip_row.setContentsMargins(0, 0, 0, 0)
        wip_row.setSpacing(2)
        self.nav_wip_btn = make_icon_button(rail, "wip", obj_name="navRailBtn", icon_size=16, checkable=True)
        self.nav_group.addButton(self.nav_wip_btn, 1)
        self.wip_badge_label = QLabel("(0)", rail)
        self.wip_badge_label.setObjectName("wipBadge")
        self.wip_badge_label.setProperty("failed", "false")
        self.wip_badge_label.setWordWrap(False)
        self.wip_badge_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.wip_badge_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        wip_row.addWidget(self.nav_wip_btn, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        wip_row.addWidget(self.wip_badge_label, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        wip_row.addStretch(1)
        col.addLayout(wip_row)

        self.nav_tests_btn = make_icon_button(rail, "test_run", obj_name="navRailBtn", icon_size=16, checkable=True)
        self.nav_group.addButton(self.nav_tests_btn, 2)
        col.addWidget(self.nav_tests_btn, 0, Qt.AlignmentFlag.AlignLeft)

        col.addStretch(1)
        return rail

    def _build_top_bar(self, parent: QWidget) -> QFrame:
        bar = QFrame(parent)
        bar.setObjectName("topBar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(10, 5, 10, 5)
        row.setSpacing(8)

        self.project_title_label = QLabel("Projekt", bar)
        self.recent_projects_combo = QComboBox(bar)
        self.recent_projects_combo.setMinimumWidth(360)
        self.recent_projects_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.recent_projects_combo.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.recent_projects_combo.activated.connect(self._on_recent_project_activated)
        self.recent_projects_combo.customContextMenuRequested.connect(self._show_project_combo_context_menu)

        self.ai_target_label = QLabel("AI", bar)
        self.prompt_target_combo = QComboBox(bar)
        self.prompt_target_combo.addItem("Gemini", PromptTarget.GEMINI.value)
        self.prompt_target_combo.addItem("AI Studio", PromptTarget.AI_STUDIO.value)

        self.cancel_bg_btn = make_icon_button(bar, "cancel", icon_color="#8A8F9C", icon_size=14)
        self.cancel_bg_btn.setEnabled(False)
        self.run_project_btn = make_icon_button(bar, "play", icon_color="#4EC9B0")
        self.run_tests_btn = make_icon_button(bar, "test_run")

        for w in (self.project_title_label, self.recent_projects_combo, self.ai_target_label, self.prompt_target_combo):
            row.addWidget(w)
        row.addStretch(1)
        for w in (self.cancel_bg_btn, self.run_project_btn, self.run_tests_btn):
            row.addWidget(w)
        return bar

    def _show_project_combo_context_menu(self, pos: QPoint) -> None:
        menu = QMenu(self.recent_projects_combo)
        open_act = QAction(get_icon("folder_open"), "Otvoriť nový projekt...", menu)
        open_act.triggered.connect(lambda: self.signals.open_project_requested.emit(""))
        menu.addAction(open_act)

        current_path = str(self.recent_projects_combo.currentData() or "").strip()
        menu.addSeparator()
        remove_act = QAction(get_icon("trash"), "Odstrániť projekt zo zoznamu", menu)
        remove_act.setEnabled(bool(current_path))
        remove_act.triggered.connect(lambda: self.signals.remove_recent_project_requested.emit(current_path))
        menu.addAction(remove_act)
        menu.exec(self.recent_projects_combo.mapToGlobal(pos))

    def _build_center_workspace(self) -> QFrame:
        panel = QFrame(self)
        panel.setObjectName("panelCard")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.auto_continue_banner = QFrame(panel)
        self.auto_continue_banner.setObjectName("autoContinueBanner")
        b_row = QHBoxLayout(self.auto_continue_banner)
        b_row.setContentsMargins(10, 5, 10, 5)
        b_row.setSpacing(6)
        self.auto_continue_label = QLabel("Auto-Continue za 3 s...", self.auto_continue_banner)
        self.auto_continue_now_btn = make_icon_button(self.auto_continue_banner, "play", obj_name="primaryButton", icon_color="#FFFFFF")
        self.auto_continue_cancel_btn = make_icon_button(self.auto_continue_banner, "close")
        b_row.addWidget(self.auto_continue_label, 1)
        b_row.addWidget(self.auto_continue_now_btn)
        b_row.addWidget(self.auto_continue_cancel_btn)
        self.auto_continue_banner.setVisible(False)
        layout.addWidget(self.auto_continue_banner)

        self.prompt_edit = PromptEditor(panel)
        self.screenshot_strip = self.prompt_edit.screenshot_strip

        cmd_bar = QFrame(panel)
        cmd_bar.setObjectName("commandBar")
        action_row = QHBoxLayout(cmd_bar)
        action_row.setContentsMargins(8, 3, 10, 3)
        action_row.setSpacing(4)
        muted_icon = "#9AA4B2"
        self.pack_btn = make_icon_button(cmd_bar, "play", obj_name="primaryButton", icon_color="#FFFFFF", icon_size=14)
        self.retry_paste_btn = make_icon_button(cmd_bar, "refresh", obj_name="cmdActionBtn", icon_color=muted_icon, icon_size=14)
        self.retry_paste_btn.setEnabled(False)
        self.apply_btn = make_icon_button(cmd_bar, "apply", obj_name="cmdActionBtn", icon_color=muted_icon, icon_size=14)
        self.copy_as_text_check = make_icon_button(cmd_bar, "copy", obj_name="cmdActionBtn", icon_color=muted_icon, icon_size=14, checkable=True)
        self.copy_as_text_check.setChecked(False)
        self.prepare_fix_btn = make_icon_button(cmd_bar, "fix", obj_name="cmdActionBtn", icon_color=muted_icon, icon_size=14)
        self.prepare_fix_btn.setEnabled(False)
        self.github_publish_btn = make_icon_button(cmd_bar, "git", obj_name="cmdActionBtn", icon_color=muted_icon, icon_size=14)
        self.token_badge = QLabel("0 tok", cmd_bar)
        self.token_badge.setObjectName("tokenBadge")

        for w in (self.pack_btn, self.retry_paste_btn, self.apply_btn, self.copy_as_text_check, self.prepare_fix_btn, self.github_publish_btn):
            action_row.addWidget(w)
        action_row.addStretch(1)
        action_row.addWidget(self.token_badge)

        top_pane = QWidget(panel)
        top_layout = QVBoxLayout(top_pane)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.setSpacing(0)
        top_layout.addWidget(self.prompt_edit, 1)
        top_layout.addWidget(cmd_bar)

        self.test_output_edit = RoundLogTable(panel)
        self.test_output_edit.setVisible(False)

        self.center_splitter = QSplitter(Qt.Orientation.Vertical, panel)
        self.center_splitter.addWidget(top_pane)
        self.center_splitter.addWidget(self.test_output_edit)
        self.center_splitter.setSizes([520, 160])
        layout.addWidget(self.center_splitter, 1)
        return panel

    def _build_status_bar(self, parent: QWidget) -> QFrame:
        bar = QFrame(parent)
        bar.setObjectName("statusBarFrame")
        row = QHBoxLayout(bar)
        row.setContentsMargins(10, 3, 10, 3)
        row.setSpacing(8)
        self.status_label = QLabel("Pripravené.", bar)
        self.status_label.setObjectName("mutedLabel")
        self.runtime_errors_badge = _RuntimeErrorBadge(self.signals.fix_runtime_errors_requested.emit, bar)
        self.info_budget_label = QLabel("0 súborov", bar)
        self.info_budget_label.setObjectName("mutedLabel")
        row.addWidget(self.status_label, 1)
        row.addWidget(self.runtime_errors_badge)
        row.addWidget(self.info_budget_label)
        return bar

    def selected_prompt_target(self) -> PromptTarget:
        return PromptTarget(str(self.prompt_target_combo.currentData() or PromptTarget.GEMINI.value))

    def switch_to_tests_tab(self) -> None:
        self.center_stack.setCurrentIndex(2)
        self.nav_tests_btn.setChecked(True)

    def collect_ui_preferences(self) -> UiPreferences:
        return UiPreferences(
            prompt_target=self.selected_prompt_target().value,
            copy_as_text=bool(self.copy_as_text_check.isChecked()),
            right_sidebar_expanded=bool(self.right_sidebar.is_expanded()),
            active_nav_index=max(0, min(2, self.center_stack.currentIndex())),
            main_splitter_sizes=tuple(int(x) for x in self.splitter.sizes()),
            center_splitter_sizes=tuple(int(x) for x in self.center_splitter.sizes()),
        )

    def apply_ui_preferences(self, prefs: UiPreferences) -> None:
        self.prompt_target_combo.blockSignals(True)
        if (idx := self.prompt_target_combo.findData(prefs.prompt_target)) >= 0:
            self.prompt_target_combo.setCurrentIndex(idx)
        self.prompt_target_combo.blockSignals(False)
        self.copy_as_text_check.blockSignals(True)
        self.copy_as_text_check.setChecked(prefs.copy_as_text)
        self.copy_as_text_check.blockSignals(False)
        self.right_sidebar.blockSignals(True)
        self.right_sidebar.set_expanded(prefs.right_sidebar_expanded)
        self.right_sidebar.blockSignals(False)
        if len(prefs.main_splitter_sizes) == 3 and sum(prefs.main_splitter_sizes) > 0:
            self.splitter.setSizes(list(prefs.main_splitter_sizes))
        elif len(prefs.main_splitter_sizes) == 2 and sum(prefs.main_splitter_sizes) > 0:
            self.splitter.setSizes([78, int(prefs.main_splitter_sizes[0]), int(prefs.main_splitter_sizes[1])])
        if len(prefs.center_splitter_sizes) == 2 and sum(prefs.center_splitter_sizes) > 0:
            self.center_splitter.setSizes(list(prefs.center_splitter_sizes))
        nav_idx = max(0, min(2, prefs.active_nav_index))
        self.center_stack.setCurrentIndex(nav_idx)
        if (btn := self.nav_group.button(nav_idx)) is not None:
            btn.setChecked(True)

    def apply_appearance(self, appearance: AppearanceConfig) -> None:
        self._appearance = appearance
        resolved = normalize_hex_color(appearance.accent_color) or DEFAULT_PROJECT_ACCENT
        self._accent_color = resolved
        if isinstance(app := QApplication.instance(), QApplication):
            apply_theme(app, appearance=appearance)
        fg = readable_text_on_color(resolved)
        self.refresh_map_action.setIcon(get_icon("refresh", accent_color=resolved))
        self.retry_paste_btn.setIcon(get_icon("refresh", color="#9AA4B2", size=14))
        self.right_sidebar.set_accent_color(resolved)
        self.copy_as_text_check.setIcon(get_icon("copy", color="#9AA4B2", size=14))
        self.nav_prompt_btn.setIcon(get_icon("prompt", accent_color=resolved))
        self.pack_btn.setIcon(get_icon("play", color=fg, size=14))
        self.auto_continue_now_btn.setIcon(get_icon("play", color=fg, size=14))
        apply_dark_title_bar(self, color_hex=self._title_bar_hex())

    def apply_accent_theme(self, accent_color: str) -> None:
        resolved = normalize_hex_color(accent_color) or DEFAULT_PROJECT_ACCENT
        self.apply_appearance(AppearanceConfig(
            accent_color=resolved,
            bg_color=self._appearance.bg_color,
            surface_color=self._appearance.surface_color,
            surface_tint=self._appearance.surface_tint,
            ui_font_size=self._appearance.ui_font_size,
            editor_font_family=self._appearance.editor_font_family,
            editor_font_size=self._appearance.editor_font_size,
            border_radius=self._appearance.border_radius,
            density=self._appearance.density,
            title_bar_tint=self._appearance.title_bar_tint,
        ))

    def _on_sidebar_toggled(self, expanded: bool) -> None:
        self.signals.sidebar_toggled.emit(expanded)

    def _connect_signals(self) -> None:
        s = self.signals
        self.create_project_action.triggered.connect(s.create_project_requested.emit)
        self.open_project_action.triggered.connect(lambda: s.open_project_requested.emit(""))
        self.refresh_map_action.triggered.connect(s.refresh_map_requested.emit)
        self.rollback_action.triggered.connect(s.undo_requested.emit)
        self.instructions_action.triggered.connect(s.open_instructions_dialog_requested.emit)
        self.settings_action.triggered.connect(s.open_settings_dialog_requested.emit)
        self.about_action.triggered.connect(s.open_about_dialog_requested.emit)
        self.nav_group.idClicked.connect(self.center_stack.setCurrentIndex)
        self.auto_continue_now_btn.clicked.connect(s.auto_continue_now_requested.emit)
        self.auto_continue_cancel_btn.clicked.connect(s.auto_continue_cancelled.emit)
        self.run_project_btn.clicked.connect(s.run_project_requested.emit)
        self.run_tests_btn.clicked.connect(s.run_tests_requested.emit)
        self.right_sidebar.toggled.connect(self._on_sidebar_toggled)
        self.prompt_edit.screenshot_pasted.connect(s.screenshot_pasted.emit)
        self.prompt_edit.screenshot_removed.connect(s.screenshot_removed.emit)
        self.pack_btn.clicked.connect(s.pack_requested.emit)
        self.retry_paste_btn.clicked.connect(s.retry_paste_requested.emit)
        self.apply_btn.clicked.connect(s.apply_clipboard_requested.emit)
        self.prepare_fix_btn.clicked.connect(s.prepare_fix_prompt_requested.emit)
        self.github_publish_btn.clicked.connect(s.github_publish_requested.emit)
        self.cancel_bg_btn.clicked.connect(s.cancel_background_requested.emit)

    def _setup_shortcuts(self) -> None:
        s = self.signals
        for key, fn in (
            ("Ctrl+Shift+C", s.pack_requested.emit),
            ("Ctrl+Shift+V", s.apply_clipboard_requested.emit),
            ("Ctrl+T", s.run_tests_requested.emit),
            ("Ctrl+R", s.refresh_map_requested.emit),
            ("Ctrl+F", self._focus_file_filter),
        ):
            QShortcut(QKeySequence(key), self, fn)

    def _focus_file_filter(self) -> None:
        if not self.right_sidebar.is_expanded():
            self.right_sidebar.set_expanded(True)
        self.file_tree.filter_edit.setFocus()
        self.file_tree.filter_edit.selectAll()

    def _on_recent_project_activated(self, index: int) -> None:
        if path := str(self.recent_projects_combo.itemData(index) or "").strip():
            self.signals.open_project_requested.emit(path)

    def set_recent_projects(self, paths: Sequence[str], current_path: str = "", project_colors: dict[str, str] | None = None) -> None:
        colors = project_colors or {}
        self.recent_projects_combo.blockSignals(True)
        self.recent_projects_combo.clear()
        self.recent_projects_menu.clear()
        for idx, raw_path in enumerate(paths):
            label = raw_path.replace("\\", "/").rstrip("/").split("/")[-1] or raw_path
            icon = get_color_dot_icon(colors.get(raw_path) or deterministic_project_accent(raw_path))
            self.recent_projects_combo.addItem(icon, f"{label} — {raw_path}", raw_path)
            if current_path and raw_path == current_path:
                self.recent_projects_combo.setCurrentIndex(idx)
            act = QAction(icon, f"{label} — {raw_path}", self)
            act.triggered.connect(lambda _=False, p=raw_path: self.signals.open_project_requested.emit(p))
            self.recent_projects_menu.addAction(act)
        if not paths:
            empty_act = QAction("(Žiadne nedávne projekty)", self)
            empty_act.setEnabled(False)
            self.recent_projects_menu.addAction(empty_act)
        self.recent_projects_combo.blockSignals(False)

    def set_tooltips_enabled(self, enabled: bool) -> None:
        self._tooltips_enabled = enabled
        self.file_menu.setToolTipsVisible(enabled)
        self.settings_menu.setToolTipsVisible(enabled)
        for act, text in (
            (self.create_project_action, "Vytvorí nový projekt vo vybranom priečinku."),
            (self.open_project_action, "Otvorí existujúci priečinok projektu."),
            (self.refresh_map_action, "Aktualizuje mapu súborov projektu (Ctrl+R)."),
            (self.rollback_action, "Rollback: obnoví zdrojové súbory aj wip_state.json zo zálohy."),
            (self.instructions_action, "Otvorí dialóg inštrukcií (Systém, Globálne, Projekt)."),
            (self.settings_action, "Otvorí dialóg preferencií projektu a aplikácie."),
            (self.about_action, "Zobrazí informácie o aplikácii CodeUp."),
        ):
            act.setToolTip(text if enabled else "")
        for child in (self.file_tree, self.right_sidebar, self.prompt_edit, self.wip_panel, self.tests_panel):
            child.set_tooltips_enabled(enabled)
        for widget, text in (
            (self.recent_projects_combo, "Prepnutie medzi projektmi. Pravý klik: otvoriť alebo odstrániť projekt."),
            (self.prompt_target_combo, "Výber cieľovej AI služby (Gemini alebo AI Studio)."),
            (self.nav_prompt_btn, "Prompt — zostavenie a odoslanie promptu."),
            (self.nav_wip_btn, "WIP — prehľad a správa aktívnych úloh."),
            (self.nav_tests_btn, "Testy a konzola — priebeh testov a aplikácie patchov."),
            (self.wip_badge_label, "Počet aktívnych a zlyhaných (test_failed) WIP úloh."),
            (self.run_project_btn, "Spustiť projekt (src/main.py) s predbežnou kontrolou importov a monitoringom chýb."),
            (self.run_tests_btn, "Spustí všetky testy v projekte a zobrazí priebeh (Ctrl+T)."),
            (self.auto_continue_now_btn, "Spustí ďalšie kolo okamžite bez čakania."),
            (self.auto_continue_cancel_btn, "Zruší automatické pokračovanie."),
            (self.pack_btn, "Štart: zostaví čerstvý balík, otvorí AI a vloží cez Ctrl+V (Ctrl+Shift+C)."),
            (self.retry_paste_btn, "Vložiť znova: zostaví čerstvý balík a znova vloží do AI."),
            (self.apply_btn, "Aplikuje AI odpoveď zo schránky cez LoopWorkflow (Ctrl+Shift+V)."),
            (self.copy_as_text_check, "Prepnúť režim kopírovania promptu ako čistý text do schránky."),
            (self.token_badge, "Odhadovaný celkový počet tokenov vybraného kontextu."),
            (self.prepare_fix_btn, "Predvyplní opravný prompt pre zlyhané testy."),
            (self.github_publish_btn, "Publikovať zmeny na GitHub (pravidelný auto-publish je v Nastaveniach)."),
            (self.cancel_bg_btn, "Zruší práve bežiacu úlohu na pozadí."),
            (self.test_output_edit, "Log posledného kola a výstup lokálnych testov."),
            (self.runtime_errors_badge, "Počet runtime chýb. Dvojklik odošle všetky do opravy AI."),
        ):
            apply_tooltip(widget, text, enabled)

    def set_project_header(self, name: str, platform: str, accent_color: str = "") -> None:
        del accent_color
        self.project_title_label.setText("Projekt")
        self.setWindowTitle(f"CodeUp — {name} · {platform}")

    def set_wip_badge(self, open_count: int, failed_count: int = 0) -> None:
        count = max(0, open_count)
        self._failed_wip_count = max(0, failed_count)
        self.wip_badge_label.setText(f"({count} / {failed_count}!)" if failed_count > 0 else f"({count})")
        self.wip_badge_label.setProperty("failed", "true" if failed_count > 0 else "false")
        self.wip_badge_label.style().unpolish(self.wip_badge_label)
        self.wip_badge_label.style().polish(self.wip_badge_label)
        apply_tooltip(self.nav_wip_btn, f"WIP ({count}) — prehľad a správa aktívnych úloh.", self._tooltips_enabled)
        self._refresh_log_visibility()

    def show_auto_continue_banner(self, seconds_remaining: int) -> None:
        self.auto_continue_label.setText(f"Auto-Continue za {max(0, seconds_remaining)} s...")
        self.auto_continue_banner.setVisible(True)

    def hide_auto_continue_banner(self) -> None:
        self.auto_continue_banner.setVisible(False)

    def set_token_badge(self, tokens: int, summary_text: str = "") -> None:
        self.token_badge.setText(f"{max(0, tokens)} tok")
        if summary_text:
            self.info_budget_label.setText(summary_text)

    def set_runtime_error_count(self, count: int) -> None:
        self.runtime_errors_badge.set_count(count)
        apply_tooltip(
            self.runtime_errors_badge,
            f"Runtime chyby: {max(0, count)}. Dvojklik odošle všetky do opravy AI.",
            self._tooltips_enabled,
        )

    def set_status_text(self, message: str) -> None:
        self.status_label.setText(message)

    def set_undo_count(self, count: int) -> None:
        self.rollback_action.setToolTip(
            f"Rollback: obnoví súbory aj wip_state.json (dostupné zálohy: {max(0, count)})."
            if self._tooltips_enabled else ""
        )

    def set_retry_paste_enabled(self, enabled: bool) -> None:
        self.retry_paste_btn.setEnabled(enabled)

    def _refresh_log_visibility(self) -> None:
        visible = self._round_running or self._has_incomplete_round or self._failed_wip_count > 0
        self.test_output_edit.setVisible(visible)

    def set_busy(self, busy: bool, status_text: str = "") -> None:
        self._round_running = busy
        for btn in (self.pack_btn, self.apply_btn, self.run_tests_btn):
            btn.setEnabled(not busy)
        self.rollback_action.setEnabled(not busy)
        if busy:
            self.retry_paste_btn.setEnabled(False)
        self.cancel_bg_btn.setEnabled(busy)
        self.task_progress_bar.setRange(0, 0 if busy else 100)
        if not busy:
            self.task_progress_bar.setValue(0)
        if status_text:
            self.set_status_text(status_text)
        self._refresh_log_visibility()

    def set_test_output(self, text: str, failed: bool = False) -> None:
        self.test_output_edit.set_log_text(text, failed=failed)
        self._has_incomplete_round = failed
        self.prepare_fix_btn.setEnabled(failed)
        self._refresh_log_visibility()
