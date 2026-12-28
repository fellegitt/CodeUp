from __future__ import annotations
#FP: [V3|ui:C] | 2-kartový dialóg Preferencie (Globálne, Projekt) oddelený od inštrukcií.
#FD: id=ui.settings_dialog | triggers=result_payload | inputs=StoredProjectConfig,GlobalConfig | outputs=SettingsDialogResult

from dataclasses import dataclass, field
from typing import Protocol

from PySide6.QtWidgets import QDialog, QHBoxLayout, QMessageBox, QTabWidget, QVBoxLayout, QWidget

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
from dataclasses import replace

from src.gui.dialogs.settings_appearance_tab import SettingsAppearanceTab
from src.gui.dialogs.settings_global_tab import SettingsGlobalTab
from src.gui.dialogs.settings_project_tab import SettingsProjectTab, parse_blacklist_patterns
from src.gui.theme.icons import get_icon, make_icon_button
from src.gui.theme.stylesheet import apply_dark_title_bar, apply_tooltip


class StoredProjectConfig(Protocol):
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
    return url.strip().lower().startswith(("https://", "http://"))


class SettingsDialog(QDialog):
    """2-kartový dialóg Preferencie: Globálne a Projekt (bez inštrukcií)."""

    def __init__(self, config: StoredProjectConfig, global_config: GlobalConfig | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Preferencie")
        self.resize(680, 520)
        apply_dark_title_bar(self)
        self._result: SettingsDialogResult | None = None
        self._config = config
        self._global_config = global_config or GlobalConfig(show_tooltips=config.show_tooltips)
        self._build_ui()
        self._apply_tooltips(self._global_config.show_tooltips)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(8)

        self.tabs = QTabWidget(self)
        self.global_tab = SettingsGlobalTab(self._global_config, on_tooltips_toggled=self._apply_tooltips, parent=self)
        self.appearance_tab = SettingsAppearanceTab(self._global_config.appearance, parent=self)
        self.project_tab = SettingsProjectTab(self._config.profile, self._global_config, parent=self)
        self.tabs.addTab(self.global_tab, get_icon("settings", size=14), "Globálne")
        self.tabs.addTab(self.appearance_tab, get_icon("overview", size=14), "Vzhľad")
        self.tabs.addTab(self.project_tab, get_icon("new_project", size=14), "Projekt")
        root.addWidget(self.tabs, 1)

        btns = QHBoxLayout()
        btns.addStretch(1)
        self.cancel_btn = make_icon_button(self, "close")
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn = make_icon_button(self, "save", obj_name="primaryButton", icon_color="#FFFFFF")
        self.save_btn.clicked.connect(self._handle_save)
        btns.addWidget(self.cancel_btn)
        btns.addWidget(self.save_btn)
        root.addLayout(btns)

    def _apply_tooltips(self, enabled: bool) -> None:
        apply_tooltip(self.cancel_btn, "Zavrieť bez uloženia.", enabled)
        apply_tooltip(self.save_btn, "Uložiť preferencie.", enabled)
        for tab in (self.global_tab, self.appearance_tab, self.project_tab):
            tab.set_tooltips_enabled(enabled)

    def _handle_save(self) -> None:
        g_cfg = replace(self.global_tab.collect_global_config(), appearance=self.appearance_tab.collect_appearance())
        gem_url, stu_url = self.global_tab.gemini_url_edit.text().strip(), self.global_tab.ai_studio_url_edit.text().strip()
        if not _is_valid_http_url(gem_url) or not _is_valid_http_url(stu_url):
            QMessageBox.warning(self, "Neplatná URL", "Oba odkazy musia začínať na http:// alebo https://.")
            return
        try:
            p = self.project_tab.collect_project_data()
        except ValueError as exc:
            QMessageBox.warning(self, "Neplatný príkaz", f"Príkaz obsahuje neuzavreté úvodzovky: {exc}")
            return
        eff_bl = (
            parse_blacklist_patterns(p.overrides.blacklist_patterns) if p.overrides.blacklist_patterns is not None
            else (p.blacklist if p.blacklist_modified else parse_blacklist_patterns(resolve_effective_blacklist(g_cfg, p.overrides)))
        )
        self._result = SettingsDialogResult(
            gem_url, stu_url, g_cfg.show_tooltips, eff_bl,
            p.overrides.max_tokens_per_file or g_cfg.limits.max_tokens_per_file,
            p.overrides.max_files or g_cfg.limits.max_files,
            p.test_command, p.lint_command, p.platform, p.accent_color,
            p.project_manifest, p.project_sections, p.overrides, g_cfg,
        )
        self.accept()

    def result_payload(self) -> SettingsDialogResult | None:
        return self._result
