from __future__ import annotations
#FP: [V3|ui:C] | 3-kartový dialóg Inštrukcie (Systém, Globálne, Projekt) oddelený od Nastavení.
#FD: id=ui.instructions_dialog | triggers=result_payload,filter_all | inputs=ProjectProfile,GlobalConfig | outputs=InstructionsDialogResult

from dataclasses import dataclass

from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QTabWidget, QVBoxLayout, QWidget

from src.domain.models_project import GlobalConfig, InstructionSection, ProjectProfile
from src.gui.dialogs.instructions_sections_tab import ManifestSectionsTab
from src.gui.dialogs.settings_system_tab import SettingsSystemTab
from src.gui.theme.icons import get_icon, make_icon_button
from src.gui.theme.stylesheet import apply_dark_title_bar, apply_tooltip


@dataclass(frozen=True, slots=True)
class InstructionsDialogResult:
    """Výsledok úprav inštrukcií (globálne a projektové manifesty aj sekcie)."""

    global_manifest: str
    global_sections: tuple[InstructionSection, ...]
    project_manifest: str
    project_sections: tuple[InstructionSection, ...]


class InstructionsDialog(QDialog):
    """Samostatný 3-kartový dialóg Inštrukcie: Systém (Read-Only), Globálne a Projekt."""

    def __init__(
        self,
        profile: ProjectProfile,
        global_config: GlobalConfig,
        show_tooltips: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Inštrukcie")
        self.resize(860, 580)
        apply_dark_title_bar(self)
        self._result: InstructionsDialogResult | None = None
        self._ui_ready = False
        self._build_ui(profile, global_config)
        self._ui_ready = True
        self._apply_tooltips(show_tooltips)
        self._refresh_total_tokens()

    def _build_ui(self, profile: ProjectProfile, global_config: GlobalConfig) -> None:
        # FUNCTION-EXCEPTION: instructions_dialog_layout
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(8)
        top = QHBoxLayout()
        icon_lbl = QLabel(self)
        icon_lbl.setPixmap(get_icon("search", size=14).pixmap(14, 14))
        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("Hľadať v kontrakte a sekciách inštrukcií...")
        self.search_edit.textChanged.connect(self._filter_all)
        self.total_tokens_label = QLabel("~0 tokenov", self)
        self.total_tokens_label.setObjectName("tokenBadge")
        top.addWidget(icon_lbl)
        top.addWidget(self.search_edit, 1)
        top.addWidget(self.total_tokens_label)
        root.addLayout(top)

        self.tabs = QTabWidget(self)
        self.system_tab = SettingsSystemTab(self)
        self.global_tab = ManifestSectionsTab(
            global_config.global_manifest, global_config.global_sections,
            "Global Manifest (EN):", "Globálne inštrukcie:",
            "Globálny manifest aplikovaný na všetky projekty (EN).",
            on_tokens_changed=self._refresh_total_tokens, parent=self,
        )
        self.project_tab = ManifestSectionsTab(
            profile.project_manifest, profile.project_sections,
            "Project Manifest (EN):", "Projektové inštrukcie:",
            "Projektový manifest špecifický pre tento projekt (EN).",
            on_tokens_changed=self._refresh_total_tokens, parent=self,
        )
        self.tabs.addTab(self.system_tab, get_icon("lock", size=14), "Systém")
        self.tabs.addTab(self.global_tab, get_icon("rules", size=14), "Globálne")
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

    def _filter_all(self, query: str) -> None:
        for tab in (self.system_tab, self.global_tab, self.project_tab):
            tab.apply_filter(query)

    def _refresh_total_tokens(self) -> None:
        if self._ui_ready:
            total = self.system_tab.total_tokens() + self.global_tab.total_tokens() + self.project_tab.total_tokens()
            self.total_tokens_label.setText(f"Odhad spolu: ~{total} tokenov")

    def _apply_tooltips(self, enabled: bool) -> None:
        for w, tip in (
            (self.search_edit, "Vyhľadávanie v systémovom kontrakte a sekciách."),
            (self.total_tokens_label, "Živý odhad tokenov manifestov a aktívnych sekcií."),
            (self.cancel_btn, "Zavrieť bez uloženia."),
            (self.save_btn, "Uložiť inštrukcie."),
        ):
            apply_tooltip(w, tip, enabled)
        for tab in (self.system_tab, self.global_tab, self.project_tab):
            tab.set_tooltips_enabled(enabled)

    def _handle_save(self) -> None:
        g_manifest, g_sections = self.global_tab.collect()
        p_manifest, p_sections = self.project_tab.collect()
        self._result = InstructionsDialogResult(g_manifest, g_sections, p_manifest, p_sections)
        self.accept()

    def result_payload(self) -> InstructionsDialogResult | None:
        return self._result
