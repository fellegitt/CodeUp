from __future__ import annotations
#FP: [V3|ui:C] | Karta Projekt v Nastaveniach s manifestom, sekciami, platformou, príkazmi a null-inherit prepísaniami.

import shlex
from collections.abc import Callable
from dataclasses import dataclass, field

from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from src.domain.constants import DEFAULT_PROJECT_ACCENT, PROJECT_ACCENT_PALETTE
from src.domain.enums import PlatformType
from src.domain.models_project import (
    BlacklistConfig,
    GlobalConfig,
    InstructionSection,
    ProjectOverrides,
    ProjectProfile,
    normalize_hex_color,
)
from src.gui.dialogs.settings_sections import SectionListEditor
from src.gui.theme.icons import get_color_dot_icon
from src.gui.theme.stylesheet import apply_tooltip
from src.utils.token_utils import estimate_tokens

CUSTOM_COLOR_DATA = "__custom__"
CUSTOM_COLOR_LABEL = "Vlastná..."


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
    """Rozdelí textové vzory blacklistu na priečinky, prípony a súbory."""
    files: list[str] = []
    dirs: list[str] = []
    extensions: list[str] = []
    for raw in patterns:
        clean = raw.strip()
        if not clean:
            continue
        if clean.endswith(("/", "\\")):
            name = clean.rstrip("/\\")
            if name:
                dirs.append(name)
        elif clean.startswith("*.") and "/" not in clean and "\\" not in clean and len(clean) > 2:
            extensions.append(clean[1:])
        else:
            files.append(clean)
    return BlacklistConfig(
        files=tuple(dict.fromkeys(files)),
        dirs=tuple(dict.fromkeys(dirs)),
        extensions=tuple(dict.fromkeys(extensions)),
    )


def format_blacklist_patterns(blacklist: BlacklistConfig) -> tuple[str, ...]:
    """Konvertuje štruktúrovaný BlacklistConfig na textové riadky pre editor."""
    lines: list[str] = []
    for d in blacklist.dirs:
        clean_dir = d.strip().rstrip("/\\")
        if clean_dir:
            lines.append(f"{clean_dir}/")
    for f in blacklist.files:
        clean_file = f.strip()
        if clean_file:
            lines.append(clean_file)
    for ext in blacklist.normalized_extensions():
        lines.append(f"*{ext}")
    return tuple(dict.fromkeys(lines))


def _initial_blacklist_lines(profile: ProjectProfile, global_cfg: GlobalConfig) -> tuple[str, ...]:
    if profile.overrides.blacklist_patterns is not None:
        return tuple(dict.fromkeys(x.strip() for x in profile.overrides.blacklist_patterns if x.strip()))
    merged = (*global_cfg.blacklist_patterns, *format_blacklist_patterns(profile.blacklist))
    return tuple(dict.fromkeys(x.strip() for x in merged if x.strip()))


class SettingsProjectTab(QWidget):
    # Editor projektovej konfigurácie s null-inherit prepísaniami globálnych hodnôt.

    def __init__(
        self,
        profile: ProjectProfile,
        global_config: GlobalConfig,
        on_tokens_changed: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_tokens_changed = on_tokens_changed
        self._original_command_timeout_sec = profile.overrides.command_timeout_sec
        self._selected_accent_color = normalize_hex_color(profile.accent_color) or DEFAULT_PROJECT_ACCENT
        self._previous_accent_index = 0
        self._build_ui(profile, global_config)

    def _build_ui(self, profile: ProjectProfile, global_cfg: GlobalConfig) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(6)
        m_row = QHBoxLayout()
        m_row.addWidget(QLabel("Project Manifest (EN):", self))
        m_row.addStretch(1)
        self.manifest_tokens_label = QLabel("~0 tokenov", self)
        m_row.addWidget(self.manifest_tokens_label)
        root.addLayout(m_row)

        self.manifest_edit = QPlainTextEdit(profile.project_manifest, self)
        self.manifest_edit.setMaximumHeight(80)
        self.manifest_edit.textChanged.connect(self._update_manifest_tokens)
        root.addWidget(self.manifest_edit)

        self.sections_editor = SectionListEditor(
            profile.project_sections,
            "Project Instruction Sections (EN):",
            on_tokens_changed=self._notify_tokens,
            parent=self,
        )
        root.addWidget(self.sections_editor, 1)
        root.addLayout(self._build_form(profile, global_cfg))
        self.override_bl_check = QCheckBox("Prepísať globálny blacklist (nezaškrtnuté = dediť globálny)", self)
        has_bl = profile.overrides.blacklist_patterns is not None
        self.override_bl_check.setChecked(has_bl)
        self._initial_blacklist_text = "\n".join(_initial_blacklist_lines(profile, global_cfg))
        self.blacklist_edit = QPlainTextEdit(self._initial_blacklist_text, self)
        self.blacklist_edit.setMaximumHeight(75)
        self.blacklist_edit.setEnabled(has_bl)
        self.override_bl_check.toggled.connect(self.blacklist_edit.setEnabled)
        root.addWidget(self.override_bl_check)
        root.addWidget(self.blacklist_edit)
        self._update_manifest_tokens()

    def _build_form(self, profile: ProjectProfile, global_cfg: GlobalConfig) -> QFormLayout:
        form = QFormLayout()
        self.platform_combo = QComboBox(self)
        for plat in PlatformType:
            self.platform_combo.addItem(plat.value, plat.value)
        idx = self.platform_combo.findData(profile.platform.value)
        if idx >= 0:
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

        self.accent_color_combo = self._build_accent_color_combo()
        form.addRow("Farba projektu:", self.accent_color_combo)
        form.addRow("Platforma projektu:", self.platform_combo)
        form.addRow("Príkaz pre testy:", self.test_cmd_edit)
        form.addRow("Príkaz pre lint:", self.lint_cmd_edit)
        form.addRow(self.override_tokens_check, self.override_tokens_spin)
        form.addRow(self.override_files_check, self.override_files_spin)
        return form

    def _build_accent_color_combo(self) -> QComboBox:
        combo = QComboBox(self)
        for color_hex in PROJECT_ACCENT_PALETTE:
            combo.addItem(get_color_dot_icon(color_hex), color_hex, color_hex)
        combo.addItem(get_color_dot_icon(self._selected_accent_color), CUSTOM_COLOR_LABEL, CUSTOM_COLOR_DATA)
        idx = combo.findData(self._selected_accent_color)
        if idx >= 0:
            combo.setCurrentIndex(idx)
            self._previous_accent_index = idx
        else:
            custom_idx = combo.count() - 1
            combo.setCurrentIndex(custom_idx)
            self._previous_accent_index = custom_idx
        combo.activated.connect(self._on_accent_color_activated)
        return combo

    def _on_accent_color_activated(self, index: int) -> None:
        raw_data = str(self.accent_color_combo.itemData(index) or "")
        custom_idx = self.accent_color_combo.count() - 1
        if raw_data == CUSTOM_COLOR_DATA:
            chosen = QColorDialog.getColor(
                QColor(self._selected_accent_color),
                self,
                "Vybrať vlastnú farbu projektu",
            )
            if not chosen.isValid():
                self.accent_color_combo.setCurrentIndex(self._previous_accent_index)
                return
            resolved = normalize_hex_color(chosen.name()) or DEFAULT_PROJECT_ACCENT
            self._selected_accent_color = resolved
            self.accent_color_combo.setItemIcon(custom_idx, get_color_dot_icon(resolved))
            self._previous_accent_index = custom_idx
            return
        resolved = normalize_hex_color(raw_data) or DEFAULT_PROJECT_ACCENT
        self._selected_accent_color = resolved
        self.accent_color_combo.setItemIcon(custom_idx, get_color_dot_icon(resolved))
        self._previous_accent_index = index

    def selected_accent_color(self) -> str:
        """Vráti aktuálne zvolenú hex farbu projektu."""
        return self._selected_accent_color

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
        apply_tooltip(self.manifest_edit, "Projektový manifest špecifický pre tento projekt (EN).", enabled)
        apply_tooltip(
            self.accent_color_combo,
            "Výber farby projektu z palety 12 farieb alebo vlastnej farby. Používa sa ako hlavný akcent aplikácie.",
            enabled,
        )
        apply_tooltip(self.platform_combo, "Cieľová platforma projektu (python, flutter, android, generic).", enabled)
        apply_tooltip(self.test_cmd_edit, "Používateľský príkaz na spustenie testov.", enabled)
        apply_tooltip(self.lint_cmd_edit, "Používateľský príkaz na spustenie lintu.", enabled)
        apply_tooltip(self.override_tokens_check, "Prepíše globálny limit tokenov (inak dedí).", enabled)
        apply_tooltip(self.override_tokens_spin, "Projektová hodnota max. tokenov na súbor.", enabled)
        apply_tooltip(self.override_files_check, "Prepíše globálny limit súborov (inak dedí).", enabled)
        apply_tooltip(self.override_files_spin, "Projektová hodnota max. súborov v časti.", enabled)
        apply_tooltip(self.override_bl_check, "Prepíše globálny blacklist (inak dedí).", enabled)
        apply_tooltip(self.blacklist_edit, "Projektové vzory blacklistu (1 na riadok).", enabled)

    def total_tokens(self) -> int:
        return estimate_tokens(self.manifest_edit.toPlainText()) + self.sections_editor.total_tokens()

    def collect_project_data(self) -> ProjectTabData:
        plat = PlatformType(str(self.platform_combo.currentData()))
        raw_text = self.blacklist_edit.toPlainText()
        raw_lines = tuple(dict.fromkeys(x.strip() for x in raw_text.splitlines() if x.strip()))
        bl_override = raw_lines if self.override_bl_check.isChecked() else None
        blacklist_modified = raw_text != self._initial_blacklist_text
        overrides = ProjectOverrides(
            max_tokens_per_file=int(self.override_tokens_spin.value()) if self.override_tokens_check.isChecked() else None,
            max_files=int(self.override_files_spin.value()) if self.override_files_check.isChecked() else None,
            command_timeout_sec=self._original_command_timeout_sec,
            blacklist_patterns=bl_override,
        )
        return ProjectTabData(
            platform=plat,
            test_command=_parse_cmd(self.test_cmd_edit.text()),
            lint_command=_parse_cmd(self.lint_cmd_edit.text()),
            project_manifest=self.manifest_edit.toPlainText().strip(),
            project_sections=self.sections_editor.collect_sections(),
            overrides=overrides,
            blacklist=parse_blacklist_patterns(raw_lines),
            blacklist_modified=blacklist_modified,
            accent_color=self._selected_accent_color,
        )
