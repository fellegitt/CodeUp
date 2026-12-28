from __future__ import annotations
#FP: [V3|ui:C] | Karta Projekt v Preferenciách s farbou, platformou, príkazmi a null-inherit prepísaniami.

import shlex
from dataclasses import dataclass, field

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QLineEdit,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from src.domain.constants import DEFAULT_PROJECT_ACCENT
from src.domain.enums import PlatformType
from src.domain.models_project import (
    BlacklistConfig,
    GlobalConfig,
    InstructionSection,
    ProjectOverrides,
    ProjectProfile,
    normalize_hex_color,
)
from src.gui.theme.stylesheet import apply_tooltip


@dataclass(frozen=True, slots=True)
class ProjectTabData:
    platform: PlatformType
    test_command: tuple[str, ...]
    lint_command: tuple[str, ...]
    project_manifest: str
    project_sections: tuple[InstructionSection, ...]
    overrides: ProjectOverrides
    blacklist: BlacklistConfig = field(default_factory=BlacklistConfig)
    blacklist_modified: bool = False
    accent_color: str = DEFAULT_PROJECT_ACCENT


def _parse_cmd(raw: str) -> tuple[str, ...]:
    clean = raw.strip()
    return tuple(shlex.split(clean, posix=False)) if clean else ()


def parse_blacklist_patterns(patterns: tuple[str, ...] | list[str]) -> BlacklistConfig:
    files, dirs, exts = [], [], []
    for raw in patterns:
        clean = raw.strip()
        if not clean:
            continue
        if clean.endswith(("/", "\\")):
            if name := clean.rstrip("/\\"):
                dirs.append(name)
        elif clean.startswith("*.") and "/" not in clean and "\\" not in clean and len(clean) > 2:
            exts.append(clean[1:])
        else:
            files.append(clean)
    return BlacklistConfig(tuple(dict.fromkeys(files)), tuple(dict.fromkeys(dirs)), tuple(dict.fromkeys(exts)))


def format_blacklist_patterns(blacklist: BlacklistConfig) -> tuple[str, ...]:
    lines = [
        *(f"{d.strip().rstrip('/\\')}/" for d in blacklist.dirs if d.strip().rstrip("/\\")),
        *(f.strip() for f in blacklist.files if f.strip()),
        *(f"*{ext}" for ext in blacklist.normalized_extensions()),
    ]
    return tuple(dict.fromkeys(lines))


def _initial_blacklist_lines(profile: ProjectProfile, global_cfg: GlobalConfig) -> tuple[str, ...]:
    src = profile.overrides.blacklist_patterns if profile.overrides.blacklist_patterns is not None else (*global_cfg.blacklist_patterns, *format_blacklist_patterns(profile.blacklist))
    return tuple(dict.fromkeys(x.strip() for x in src if x.strip()))


class SettingsProjectTab(QWidget):
    """Editor projektových preferencií s null-inherit prepísaniami globálnych hodnôt."""

    def __init__(
        self,
        profile: ProjectProfile,
        global_config: GlobalConfig,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._profile = profile
        self._original_command_timeout_sec = profile.overrides.command_timeout_sec
        self._selected_accent_color = normalize_hex_color(profile.accent_color) or DEFAULT_PROJECT_ACCENT
        root = QVBoxLayout(self)
        root.setSpacing(8)
        root.addLayout(self._build_form(profile, global_config))
        self.override_bl_check = QCheckBox("Prepísať globálny blacklist (nezaškrtnuté = dediť globálny)", self)
        has_bl = profile.overrides.blacklist_patterns is not None
        self.override_bl_check.setChecked(has_bl)
        self._initial_blacklist_text = "\n".join(_initial_blacklist_lines(profile, global_config))
        self.blacklist_edit = QPlainTextEdit(self._initial_blacklist_text, self)
        self.blacklist_edit.setEnabled(has_bl)
        self.override_bl_check.toggled.connect(self.blacklist_edit.setEnabled)
        root.addWidget(self.override_bl_check)
        root.addWidget(self.blacklist_edit, 1)

    def _build_form(self, profile: ProjectProfile, global_cfg: GlobalConfig) -> QFormLayout:
        form = QFormLayout()
        self.platform_combo = QComboBox(self)
        for plat in PlatformType:
            self.platform_combo.addItem(plat.value, plat.value)
        if (idx := self.platform_combo.findData(profile.platform.value)) >= 0:
            self.platform_combo.setCurrentIndex(idx)
        self.test_cmd_edit = QLineEdit(" ".join(profile.commands.test_command), self)
        self.lint_cmd_edit = QLineEdit(" ".join(profile.commands.lint_command), self)
        ov = profile.overrides
        self.override_tokens_check = QCheckBox("Prepísať max. tokenov:", self)
        self.override_tokens_spin = QSpinBox(self)
        self.override_tokens_spin.setRange(1000, 500000)
        self.override_tokens_spin.setSingleStep(1000)
        self.override_tokens_spin.setValue(ov.max_tokens_per_file or global_cfg.limits.max_tokens_per_file)
        self.override_tokens_spin.setEnabled(ov.max_tokens_per_file is not None)
        self.override_tokens_check.setChecked(ov.max_tokens_per_file is not None)
        self.override_tokens_check.toggled.connect(self.override_tokens_spin.setEnabled)
        self.override_files_check = QCheckBox("Prepísať max. súborov:", self)
        self.override_files_spin = QSpinBox(self)
        self.override_files_spin.setRange(1, 100)
        self.override_files_spin.setValue(ov.max_files or global_cfg.limits.max_files)
        self.override_files_spin.setEnabled(ov.max_files is not None)
        self.override_files_check.setChecked(ov.max_files is not None)
        self.override_files_check.toggled.connect(self.override_files_spin.setEnabled)
        for lbl, w in (
            ("Platforma projektu:", self.platform_combo),
            ("Príkaz pre testy:", self.test_cmd_edit), ("Príkaz pre lint:", self.lint_cmd_edit),
            (self.override_tokens_check, self.override_tokens_spin), (self.override_files_check, self.override_files_spin),
        ):
            form.addRow(lbl, w)
        return form

    def selected_accent_color(self) -> str:
        return self._selected_accent_color

    def set_tooltips_enabled(self, enabled: bool) -> None:
        for w, tip in (
            (self.platform_combo, "Cieľová platforma projektu."),
            (self.test_cmd_edit, "Používateľský príkaz na spustenie testov."),
            (self.lint_cmd_edit, "Používateľský príkaz na spustenie lintu."),
            (self.override_tokens_check, "Prepíše globálny limit tokenov."),
            (self.override_tokens_spin, "Projektová hodnota max. tokenov na súbor."),
            (self.override_files_check, "Prepíše globálny limit súborov."),
            (self.override_files_spin, "Projektová hodnota max. súborov v časti."),
            (self.override_bl_check, "Prepíše globálny blacklist."),
            (self.blacklist_edit, "Projektové vzory blacklistu (1 na riadok)."),
        ):
            apply_tooltip(w, tip, enabled)

    def collect_project_data(self) -> ProjectTabData:
        raw_text = self.blacklist_edit.toPlainText()
        raw_lines = tuple(dict.fromkeys(x.strip() for x in raw_text.splitlines() if x.strip()))
        overrides = ProjectOverrides(
            max_tokens_per_file=int(self.override_tokens_spin.value()) if self.override_tokens_check.isChecked() else None,
            max_files=int(self.override_files_spin.value()) if self.override_files_check.isChecked() else None,
            command_timeout_sec=self._original_command_timeout_sec,
            blacklist_patterns=raw_lines if self.override_bl_check.isChecked() else None,
        )
        return ProjectTabData(
            PlatformType(str(self.platform_combo.currentData())),
            _parse_cmd(self.test_cmd_edit.text()), _parse_cmd(self.lint_cmd_edit.text()),
            self._profile.project_manifest, self._profile.project_sections,
            overrides, parse_blacklist_patterns(raw_lines), raw_text != self._initial_blacklist_text,
            self._selected_accent_color,
        )
