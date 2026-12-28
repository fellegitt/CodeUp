from __future__ import annotations
#FP: [V3|ui:C] | 3-kartový dialóg Nastavenia (Systém, Globálne, Projekt) s vyhľadávaním a živým odhadom tokenov.
#FD: id=ui.settings_dialog | triggers=result_payload,filter_all | inputs=StoredProjectConfig,GlobalConfig | outputs=SettingsDialogResult

from dataclasses import dataclass, field
from typing import Protocol

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.domain.constants import MAX_FILES, MAX_TOKENS_PER_FILE
from src.domain.enums import PlatformType
from src.domain.models_project import (
    BlacklistConfig,
    GlobalConfig,
    InstructionSection,
    ProjectOverrides,
    ProjectProfile,
    resolve_effective_blacklist,
)
from src.gui.dialogs.settings_global_tab import SettingsGlobalTab
from src.gui.dialogs.settings_project_tab import SettingsProjectTab, parse_blacklist_patterns
from src.gui.dialogs.settings_system_tab import SettingsSystemTab
from src.gui.theme.icons import get_icon
from src.gui.theme.stylesheet import apply_tooltip


class StoredProjectConfig(Protocol):
    # Minimálny kontrakt projektovej konfigurácie bez importu z repositories.
    @property
    def profile(self) -> ProjectProfile: ...

    @property
    def gemini_url(self) -> str: ...

    @property
    def ai_studio_url(self) -> str: ...

    @property
    def show_tooltips(self) -> bool: ...


@dataclass(frozen=True, slots=True)
class SettingsDialogResult:
    # Výsledné dáta uložené používateľom z 3-kartového dialógu Nastavenia.
    gemini_url: str
    ai_studio_url: str
    show_tooltips: bool
    blacklist: BlacklistConfig = field(default_factory=BlacklistConfig)
    max_tokens_per_file: int = MAX_TOKENS_PER_FILE
    max_files: int = MAX_FILES
    test_command: tuple[str, ...] = ()
    lint_command: tuple[str, ...] = ()
    platform: PlatformType = PlatformType.PYTHON
    accent_color: str = ""
    project_manifest: str = ""
    project_sections: tuple[InstructionSection, ...] = ()
    overrides: ProjectOverrides = field(default_factory=ProjectOverrides)
    global_config: GlobalConfig | None = None


def _is_valid_http_url(url: str) -> bool:
    lowered = url.strip().lower()
    return lowered.startswith("https://") or lowered.startswith("http://")


class SettingsDialog(QDialog):
    # 3-kartový dialóg Nastavenia: Systém (Read-Only), Globálne a Projekt.

    def __init__(
        self,
        config: StoredProjectConfig,
        global_config: GlobalConfig | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Nastavenia")
        self.resize(860, 620)
        self._result: SettingsDialogResult | None = None
        self._ui_ready = False
        self._config = config
        self._global_config = global_config if global_config is not None else GlobalConfig(
            show_tooltips=config.show_tooltips,
        )
        self._build_ui()
        self._ui_ready = True
        self._apply_tooltips(self._global_config.show_tooltips)
        self._refresh_total_tokens()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(8)
        root.addLayout(self._build_top_bar())
        self.tabs = QTabWidget(self)
        self.system_tab = SettingsSystemTab(self)
        self.global_tab = SettingsGlobalTab(
            self._global_config,
            on_tokens_changed=self._refresh_total_tokens,
            on_tooltips_toggled=self._apply_tooltips,
            parent=self,
        )
        self.project_tab = SettingsProjectTab(
            self._config.profile,
            self._global_config,
            on_tokens_changed=self._refresh_total_tokens,
            parent=self,
        )
        self.tabs.addTab(self.system_tab, get_icon("lock"), "Systém")
        self.tabs.addTab(self.global_tab, get_icon("settings"), "Globálne")
        self.tabs.addTab(self.project_tab, get_icon("new_project"), "Projekt")
        root.addWidget(self.tabs, 1)
        root.addLayout(self._build_buttons())

    def _build_top_bar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        icon_lbl = QLabel(self)
        icon_lbl.setPixmap(get_icon("search", size=16).pixmap(16, 16))
        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("Hľadať v kontrakte a sekciách inštrukcií...")
        self.search_edit.textChanged.connect(self._filter_all)
        self.total_tokens_label = QLabel("~0 tokenov spolu", self)
        row.addWidget(icon_lbl)
        row.addWidget(self.search_edit, 1)
        row.addWidget(self.total_tokens_label)
        return row

    def _build_buttons(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addStretch(1)
        self.cancel_btn = QToolButton(self)
        self.cancel_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.cancel_btn.setIcon(get_icon("close"))
        self.cancel_btn.setAutoRaise(True)
        self.cancel_btn.clicked.connect(self.reject)

        self.save_btn = QToolButton(self)
        self.save_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.save_btn.setIcon(get_icon("save", color="#FFFFFF"))
        self.save_btn.setObjectName("primaryButton")
        self.save_btn.clicked.connect(self._handle_save)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.save_btn)
        return row

    def _filter_all(self, query: str) -> None:
        self.system_tab.apply_filter(query)
        self.global_tab.apply_filter(query)
        self.project_tab.apply_filter(query)

    def _refresh_total_tokens(self) -> None:
        if not self._ui_ready:
            return
        total = self.system_tab.total_tokens() + self.global_tab.total_tokens() + self.project_tab.total_tokens()
        self.total_tokens_label.setText(f"Odhad spolu: ~{total} tokenov")

    def _apply_tooltips(self, enabled: bool) -> None:
        apply_tooltip(self.search_edit, "Vyhľadávanie v systémovom kontrakte a sekciách.", enabled)
        apply_tooltip(self.total_tokens_label, "Živý odhad tokenov manifestov a aktívnych sekcií.", enabled)
        apply_tooltip(self.cancel_btn, "Zavrie nastavenia bez uloženia zmien.", enabled)
        apply_tooltip(self.save_btn, "Uloží globálnu aj projektovú konfiguráciu.", enabled)
        self.system_tab.set_tooltips_enabled(enabled)
        self.global_tab.set_tooltips_enabled(enabled)
        self.project_tab.set_tooltips_enabled(enabled)

    def _handle_save(self) -> None:
        g_cfg = self.global_tab.collect_global_config()
        gemini_url = self.global_tab.gemini_url_edit.text().strip()
        studio_url = self.global_tab.ai_studio_url_edit.text().strip()
        if not _is_valid_http_url(gemini_url) or not _is_valid_http_url(studio_url):
            QMessageBox.warning(self, "Neplatná URL", "Oba odkazy musia začínať na http:// alebo https://.")
            return
        try:
            p_data = self.project_tab.collect_project_data()
        except ValueError as exc:
            QMessageBox.warning(self, "Neplatný príkaz", f"Príkaz obsahuje neuzavreté úvodzovky: {exc}")
            return
        eff_tokens = p_data.overrides.max_tokens_per_file or g_cfg.limits.max_tokens_per_file
        eff_files = p_data.overrides.max_files or g_cfg.limits.max_files
        if p_data.overrides.blacklist_patterns is not None:
            eff_blacklist = parse_blacklist_patterns(p_data.overrides.blacklist_patterns)
        elif p_data.blacklist_modified:
            eff_blacklist = p_data.blacklist
        else:
            eff_blacklist = parse_blacklist_patterns(resolve_effective_blacklist(g_cfg, p_data.overrides))
        self._result = SettingsDialogResult(
            gemini_url=gemini_url,
            ai_studio_url=studio_url,
            show_tooltips=g_cfg.show_tooltips,
            blacklist=eff_blacklist,
            max_tokens_per_file=eff_tokens,
            max_files=eff_files,
            test_command=p_data.test_command,
            lint_command=p_data.lint_command,
            platform=p_data.platform,
            accent_color=p_data.accent_color,
            project_manifest=p_data.project_manifest,
            project_sections=p_data.project_sections,
            overrides=p_data.overrides,
            global_config=g_cfg,
        )
        self.accept()

    def result_payload(self) -> SettingsDialogResult | None:
        # Vráti uložené nastavenia alebo None pri zrušení dialógu.
        return self._result
