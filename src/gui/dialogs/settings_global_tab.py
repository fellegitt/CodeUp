from __future__ import annotations
#FP: [V3|ui:C] | Karta Globálne v Nastaveniach pre manifest, sekcie, AI ciele, limity, tooltipy a blacklist.

from collections.abc import Callable
from dataclasses import replace

from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from src.domain.constants import DEFAULT_AI_STUDIO_URL, DEFAULT_GEMINI_URL
from src.domain.enums import PromptTarget
from src.domain.models_project import ContextLimits, GlobalConfig, build_ai_target_profile
from src.gui.dialogs.settings_sections import SectionListEditor
from src.gui.theme.stylesheet import apply_tooltip
from src.utils.token_utils import estimate_tokens


def _target_url(config: GlobalConfig, name: str, fallback: str) -> str:
    for item in config.ai_targets:
        if item.name.lower() == name.lower():
            return item.url
    return fallback


class SettingsGlobalTab(QWidget):
    # Editor globálnej konfigurácie (global_config.json).

    def __init__(
        self,
        global_config: GlobalConfig,
        on_tokens_changed: Callable[[], None] | None = None,
        on_tooltips_toggled: Callable[[bool], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._base = global_config
        self._on_tokens_changed = on_tokens_changed
        self._on_tooltips_toggled = on_tooltips_toggled
        self._build_ui(global_config)

    def _build_ui(self, cfg: GlobalConfig) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(6)
        m_row = QHBoxLayout()
        m_row.addWidget(QLabel("Global Manifest (EN):", self))
        m_row.addStretch(1)
        self.manifest_tokens_label = QLabel("~0 tokenov", self)
        m_row.addWidget(self.manifest_tokens_label)
        root.addLayout(m_row)

        self.manifest_edit = QPlainTextEdit(cfg.global_manifest, self)
        self.manifest_edit.setMaximumHeight(80)
        self.manifest_edit.textChanged.connect(self._update_manifest_tokens)
        root.addWidget(self.manifest_edit)

        self.sections_editor = SectionListEditor(
            cfg.global_sections,
            "Global Instruction Sections (EN):",
            on_tokens_changed=self._notify_tokens,
            parent=self,
        )
        root.addWidget(self.sections_editor, 1)
        root.addLayout(self._build_form(cfg))
        root.addWidget(QLabel("Predvolený Python + Flutter blacklist (1 vzor na riadok):", self))
        self.blacklist_edit = QPlainTextEdit("\n".join(cfg.blacklist_patterns), self)
        self.blacklist_edit.setMaximumHeight(85)
        root.addWidget(self.blacklist_edit)
        self._update_manifest_tokens()

    def _build_form(self, cfg: GlobalConfig) -> QFormLayout:
        form = QFormLayout()
        self.gemini_url_edit = QLineEdit(_target_url(cfg, "Gemini", DEFAULT_GEMINI_URL), self)
        self.ai_studio_url_edit = QLineEdit(_target_url(cfg, "AI Studio", DEFAULT_AI_STUDIO_URL), self)
        self.max_tokens_spin = QSpinBox(self)
        self.max_tokens_spin.setRange(1000, 500000)
        self.max_tokens_spin.setSingleStep(1000)
        self.max_tokens_spin.setValue(cfg.limits.max_tokens_per_file)
        self.max_files_spin = QSpinBox(self)
        self.max_files_spin.setRange(1, 100)
        self.max_files_spin.setValue(cfg.limits.max_files)
        self.timeout_spin = QSpinBox(self)
        self.timeout_spin.setRange(5, 600)
        self.timeout_spin.setValue(cfg.limits.command_timeout_sec)
        self.paste_delay_spin = QDoubleSpinBox(self)
        self.paste_delay_spin.setRange(0.0, 30.0)
        self.paste_delay_spin.setSingleStep(0.5)
        self.paste_delay_spin.setDecimals(1)
        self.paste_delay_spin.setSuffix(" s")
        self.paste_delay_spin.setValue(cfg.paste_delay_ms / 1000.0)
        self.tooltips_check = QCheckBox("Zobrazovať slovenské tooltipy v GUI", self)
        self.tooltips_check.setChecked(cfg.show_tooltips)
        if self._on_tooltips_toggled is not None:
            self.tooltips_check.toggled.connect(self._on_tooltips_toggled)
        form.addRow("URL pre Gemini:", self.gemini_url_edit)
        form.addRow("URL pre AI Studio:", self.ai_studio_url_edit)
        form.addRow("Max. tokenov na súbor:", self.max_tokens_spin)
        form.addRow("Max. súborov v časti:", self.max_files_spin)
        form.addRow("Timeout príkazu (s):", self.timeout_spin)
        form.addRow("Oneskorenie vkladania:", self.paste_delay_spin)
        form.addRow("Tooltipy:", self.tooltips_check)
        return form

    def _update_manifest_tokens(self) -> None:
        count = estimate_tokens(self.manifest_edit.toPlainText())
        self.manifest_tokens_label.setText(f"~{count} tokenov")
        self._notify_tokens()

    def _notify_tokens(self) -> None:
        if self._on_tokens_changed is not None:
            self._on_tokens_changed()

    def apply_filter(self, query: str) -> None:
        self.sections_editor.apply_filter(query)

    def set_tooltips_enabled(self, enabled: bool) -> None:
        self.sections_editor.set_tooltips_enabled(enabled)
        apply_tooltip(self.manifest_edit, "Globálny manifest aplikovaný na všetky projekty (EN).", enabled)
        apply_tooltip(self.gemini_url_edit, "Predvolená adresa služby Gemini.", enabled)
        apply_tooltip(self.ai_studio_url_edit, "Predvolená adresa služby AI Studio.", enabled)
        apply_tooltip(self.max_tokens_spin, "Globálny limit tokenov na jeden súbor.", enabled)
        apply_tooltip(self.max_files_spin, "Globálny limit súborov v jednej časti balíka.", enabled)
        apply_tooltip(self.timeout_spin, "Globálny timeout spúšťaných príkazov v sekundách.", enabled)
        apply_tooltip(
            self.paste_delay_spin,
            "Oneskorenie pred automatickým vložením promptu (Ctrl+V) do prehliadača v sekundách (predvolene 4,0 s).",
            enabled,
        )
        apply_tooltip(self.tooltips_check, "Globálne zapnutie alebo vypnutie slovenských tooltipov.", enabled)
        apply_tooltip(self.blacklist_edit, "Predvolený globálny blacklist súborov a priečinkov.", enabled)

    def total_tokens(self) -> int:
        return estimate_tokens(self.manifest_edit.toPlainText()) + self.sections_editor.total_tokens()

    def collect_global_config(self) -> GlobalConfig:
        gemini_url = self.gemini_url_edit.text().strip() or DEFAULT_GEMINI_URL
        studio_url = self.ai_studio_url_edit.text().strip() or DEFAULT_AI_STUDIO_URL
        patterns = tuple(dict.fromkeys(x.strip() for x in self.blacklist_edit.toPlainText().splitlines() if x.strip()))
        paste_delay_ms = int(round(float(self.paste_delay_spin.value()) * 1000))
        return GlobalConfig(
            global_manifest=self.manifest_edit.toPlainText().strip(),
            global_sections=self.sections_editor.collect_sections(),
            ai_targets=(
                replace(
                    build_ai_target_profile(PromptTarget.GEMINI, gemini_url=gemini_url),
                    paste_delay_ms=paste_delay_ms,
                ),
                replace(
                    build_ai_target_profile(PromptTarget.AI_STUDIO, ai_studio_url=studio_url),
                    paste_delay_ms=paste_delay_ms,
                ),
            ),
            limits=ContextLimits(
                max_tokens_per_file=int(self.max_tokens_spin.value()),
                max_files=int(self.max_files_spin.value()),
                command_timeout_sec=int(self.timeout_spin.value()),
            ),
            show_tooltips=bool(self.tooltips_check.isChecked()),
            blacklist_patterns=patterns,
            paste_delay_ms=paste_delay_ms,
            schema_version=self._base.schema_version,
        )
