from __future__ import annotations
#FP: [V3|ui:C] | Karta Globálne v Preferenciách pre AI ciele, limity, oneskorenie, tooltipy a blacklist.

from collections.abc import Callable
from dataclasses import replace

from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFormLayout,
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
from src.gui.theme.stylesheet import apply_tooltip


def _target_url(config: GlobalConfig, name: str, fallback: str) -> str:
    return next((t.url for t in config.ai_targets if t.name.lower() == name.lower()), fallback)


class SettingsGlobalTab(QWidget):
    """Editor globálnych preferencií aplikácie (global_config.json)."""

    def __init__(
        self,
        global_config: GlobalConfig,
        on_tooltips_toggled: Callable[[bool], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._base = global_config
        self._on_tooltips_toggled = on_tooltips_toggled
        root = QVBoxLayout(self)
        root.setSpacing(8)
        root.addLayout(self._build_form(global_config))
        root.addWidget(QLabel("Predvolený Python + Flutter blacklist (1 vzor na riadok):", self))
        self.blacklist_edit = QPlainTextEdit("\n".join(global_config.blacklist_patterns), self)
        root.addWidget(self.blacklist_edit, 1)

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
        for lbl, w in (
            ("URL pre Gemini:", self.gemini_url_edit), ("URL pre AI Studio:", self.ai_studio_url_edit),
            ("Max. tokenov na súbor:", self.max_tokens_spin), ("Max. súborov v časti:", self.max_files_spin),
            ("Timeout príkazu (s):", self.timeout_spin), ("Oneskorenie vkladania:", self.paste_delay_spin),
            ("Tooltipy:", self.tooltips_check),
        ):
            form.addRow(lbl, w)
        self._add_github_form_rows(form, cfg)
        return form

    def _add_github_form_rows(self, form: QFormLayout, cfg: GlobalConfig) -> None:
        self.github_token_edit = QLineEdit(cfg.github_token, self)
        self.github_token_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.github_token_edit.setPlaceholderText("ghp_... alebo github_pat_... (plné oprávnenia)")
        self.github_auto_publish_check = QCheckBox("Pravidelne publikovať zmeny na GitHub", self)
        self.github_auto_publish_check.setChecked(cfg.github_auto_publish_enabled)
        self.github_interval_spin = QSpinBox(self)
        self.github_interval_spin.setRange(30, 86400)
        self.github_interval_spin.setSingleStep(30)
        self.github_interval_spin.setSuffix(" s")
        self.github_interval_spin.setValue(cfg.github_auto_publish_interval_sec)
        for lbl, w in (
            ("GitHub master kľúč:", self.github_token_edit),
            ("Auto-publish GitHub:", self.github_auto_publish_check),
            ("Interval publikovania:", self.github_interval_spin),
        ):
            form.addRow(lbl, w)

    def set_tooltips_enabled(self, enabled: bool) -> None:
        for w, tip in (
            (self.gemini_url_edit, "Predvolená adresa služby Gemini."),
            (self.ai_studio_url_edit, "Predvolená adresa služby AI Studio."),
            (self.max_tokens_spin, "Globálny limit tokenov na jeden súbor."),
            (self.max_files_spin, "Globálny limit súborov v jednej časti balíka."),
            (self.timeout_spin, "Globálny timeout spúšťaných príkazov v sekundách."),
            (self.paste_delay_spin, "Oneskorenie pred automatickým vložením (Ctrl+V) v sekundách."),
            (self.tooltips_check, "Globálne zapnutie/vypnutie slovenských tooltipov."),
            (self.github_token_edit, "Osobný prístupový token GitHub (repo oprávnenia) pre vytváranie repozitárov a publikovanie zmien."),
            (self.github_auto_publish_check, "Automaticky commitne a pushne zmeny na GitHub v pravidelnom intervale."),
            (self.github_interval_spin, "Interval pravidelného publikovania zmien na GitHub v sekundách."),
            (self.blacklist_edit, "Predvolený globálny blacklist súborov a priečinkov."),
        ):
            apply_tooltip(w, tip, enabled)

    def collect_global_config(self) -> GlobalConfig:
        gem_url = self.gemini_url_edit.text().strip() or DEFAULT_GEMINI_URL
        stu_url = self.ai_studio_url_edit.text().strip() or DEFAULT_AI_STUDIO_URL
        patterns = tuple(dict.fromkeys(x.strip() for x in self.blacklist_edit.toPlainText().splitlines() if x.strip()))
        delay_ms = int(round(float(self.paste_delay_spin.value()) * 1000))
        return GlobalConfig(
            global_manifest=self._base.global_manifest,
            global_sections=self._base.global_sections,
            ai_targets=(
                replace(build_ai_target_profile(PromptTarget.GEMINI, gemini_url=gem_url), paste_delay_ms=delay_ms),
                replace(build_ai_target_profile(PromptTarget.AI_STUDIO, ai_studio_url=stu_url), paste_delay_ms=delay_ms),
            ),
            limits=ContextLimits(int(self.max_tokens_spin.value()), int(self.max_files_spin.value()), int(self.timeout_spin.value())),
            show_tooltips=bool(self.tooltips_check.isChecked()),
            blacklist_patterns=patterns, paste_delay_ms=delay_ms,
            appearance=self._base.appearance, ui_prefs=self._base.ui_prefs,
            github_token=self.github_token_edit.text().strip(),
            github_auto_publish_enabled=bool(self.github_auto_publish_check.isChecked()),
            github_auto_publish_interval_sec=int(self.github_interval_spin.value()),
            schema_version=self._base.schema_version,
        )
