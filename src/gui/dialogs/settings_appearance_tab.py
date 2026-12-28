from __future__ import annotations
#FP: [V3|ui:C] | Karta Vzhľad v Preferenciách pre globálne nastavenie tmavej témy, akcentu, písiem a hustoty UI.
#FD: id=ui.settings_appearance_tab | triggers=collect_appearance,reset_defaults | inputs=AppearanceConfig | outputs=AppearanceConfig

from typing import Final

from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from src.domain.constants import DEFAULT_PROJECT_ACCENT, PROJECT_ACCENT_PALETTE
from src.domain.models_project import AppearanceConfig, normalize_hex_color
from src.gui.theme.icons import get_color_dot_icon, make_icon_button
from src.gui.theme.stylesheet import apply_tooltip, build_palette, readable_text_on_color

CUSTOM_COLOR_DATA: Final[str] = "__custom__"
CUSTOM_COLOR_LABEL: Final[str] = "Vlastná..."

_TINT_OPTIONS: Final[tuple[tuple[str, str], ...]] = (
    ("neutral", "Neutrálna tmavá (bez tónovania)"),
    ("subtle", "Jemné tónovanie podľa akcentu"),
    ("tinted", "Výraznejšie tónovanie podľa akcentu"),
)
_FONT_OPTIONS: Final[tuple[str, ...]] = (
    "Cascadia Code",
    "Consolas",
    "JetBrains Mono",
    "Fira Code",
    "Courier New",
)
_DENSITY_OPTIONS: Final[tuple[tuple[str, str], ...]] = (
    ("compact", "Kompaktná"),
    ("normal", "Štandardná"),
    ("comfortable", "Vzdušná"),
)
_RADIUS_OPTIONS: Final[tuple[tuple[int, str], ...]] = (
    (0, "Ostré rohy (0 px)"),
    (2, "Minimálne (2 px)"),
    (4, "Štandardné (4 px)"),
    (6, "Jemné (6 px)"),
    (8, "Zaoblené (8 px)"),
)


def _select_combo_data(combo: QComboBox, value: object) -> None:
    if (idx := combo.findData(value)) >= 0:
        combo.setCurrentIndex(idx)


class SettingsAppearanceTab(QWidget):
    """Editor globálneho vzhľadu (iba tmavá téma — akcent, tónovanie, písma, rohy, hustota)."""

    def __init__(self, appearance: AppearanceConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._selected_accent = normalize_hex_color(appearance.accent_color) or DEFAULT_PROJECT_ACCENT
        self._previous_accent_index = 0
        root = QVBoxLayout(self)
        root.setSpacing(10)
        info = QLabel("Téma aplikácie je vždy tmavá. Nastavenia vzhľadu platia globálne pre všetky projekty.", self)
        info.setObjectName("mutedLabel")
        root.addWidget(info)
        root.addLayout(self._build_form(appearance))
        root.addWidget(self._build_preview_card())
        bar = QHBoxLayout()
        bar.addStretch(1)
        self.reset_btn = make_icon_button(self, "reset")
        self.reset_btn.clicked.connect(self.reset_defaults)
        bar.addWidget(self.reset_btn)
        root.addLayout(bar)
        root.addStretch(1)
        self._refresh_preview()

    def _build_form(self, cfg: AppearanceConfig) -> QFormLayout:
        form = QFormLayout()
        form.setSpacing(8)
        self.accent_color_combo = self._build_accent_combo()
        self.surface_tint_combo = self._make_combo(_TINT_OPTIONS, cfg.surface_tint)
        self.density_combo = self._make_combo(_DENSITY_OPTIONS, cfg.density)
        self.radius_combo = self._make_combo(_RADIUS_OPTIONS, cfg.border_radius)
        self.editor_font_combo = QComboBox(self)
        for font_name in _FONT_OPTIONS:
            self.editor_font_combo.addItem(font_name, font_name)
        if self.editor_font_combo.findData(cfg.editor_font_family) < 0:
            self.editor_font_combo.addItem(cfg.editor_font_family, cfg.editor_font_family)
        _select_combo_data(self.editor_font_combo, cfg.editor_font_family)
        self.ui_font_spin = QSpinBox(self)
        self.ui_font_spin.setRange(11, 16)
        self.ui_font_spin.setSuffix(" px")
        self.ui_font_spin.setValue(cfg.ui_font_size)
        self.editor_font_spin = QSpinBox(self)
        self.editor_font_spin.setRange(10, 20)
        self.editor_font_spin.setSuffix(" px")
        self.editor_font_spin.setValue(cfg.editor_font_size)
        self.title_bar_tint_check = QCheckBox("Jemne tónovať hornú lištu okna (Windows)", self)
        self.title_bar_tint_check.setChecked(cfg.title_bar_tint)
        for lbl, w in (
            ("Farebný akcent (globálny):", self.accent_color_combo),
            ("Tónovanie tmavého pozadia:", self.surface_tint_combo),
            ("Hustota ovládacích prvkov:", self.density_combo),
            ("Zaoblenie rohov:", self.radius_combo),
            ("Veľkosť písma UI:", self.ui_font_spin),
            ("Písmo editora a logov:", self.editor_font_combo),
            ("Veľkosť písma editora:", self.editor_font_spin),
            ("Lišta okna:", self.title_bar_tint_check),
        ):
            form.addRow(lbl, w)
        for combo in (self.surface_tint_combo, self.density_combo, self.radius_combo, self.editor_font_combo):
            combo.currentIndexChanged.connect(self._refresh_preview)
        self.ui_font_spin.valueChanged.connect(self._refresh_preview)
        self.editor_font_spin.valueChanged.connect(self._refresh_preview)
        return form

    def _make_combo(self, items: tuple[tuple[object, str], ...], current: object) -> QComboBox:
        combo = QComboBox(self)
        for val, label in items:
            combo.addItem(label, val)
        _select_combo_data(combo, current)
        return combo

    def _build_accent_combo(self) -> QComboBox:
        combo = QComboBox(self)
        for color_hex in PROJECT_ACCENT_PALETTE:
            combo.addItem(get_color_dot_icon(color_hex), color_hex, color_hex)
        combo.addItem(get_color_dot_icon(self._selected_accent), CUSTOM_COLOR_LABEL, CUSTOM_COLOR_DATA)
        idx = combo.findData(self._selected_accent)
        sel = idx if idx >= 0 else combo.count() - 1
        combo.setCurrentIndex(sel)
        self._previous_accent_index = sel
        combo.activated.connect(self._on_accent_activated)
        return combo

    def _build_preview_card(self) -> QFrame:
        self.preview_card = QFrame(self)
        self.preview_card.setObjectName("appearancePreviewCard")
        row = QHBoxLayout(self.preview_card)
        row.setContentsMargins(12, 10, 12, 10)
        row.setSpacing(10)
        self.preview_sample_label = QLabel("Náhľad tmavého vzhľadu · print('CodeUp')", self.preview_card)
        self.preview_badge_label = QLabel("Akcent", self.preview_card)
        row.addWidget(self.preview_sample_label, 1)
        row.addWidget(self.preview_badge_label)
        return self.preview_card

    def _on_accent_activated(self, index: int) -> None:
        raw = str(self.accent_color_combo.itemData(index) or "")
        custom_idx = self.accent_color_combo.count() - 1
        if raw == CUSTOM_COLOR_DATA:
            chosen = QColorDialog.getColor(QColor(self._selected_accent), self, "Vybrať globálny akcent")
            if not chosen.isValid():
                self.accent_color_combo.setCurrentIndex(self._previous_accent_index)
                return
            resolved, target_idx = normalize_hex_color(chosen.name()) or DEFAULT_PROJECT_ACCENT, custom_idx
        else:
            resolved, target_idx = normalize_hex_color(raw) or DEFAULT_PROJECT_ACCENT, index
        self._selected_accent = resolved
        self.accent_color_combo.setItemIcon(custom_idx, get_color_dot_icon(resolved))
        self._previous_accent_index = target_idx
        self._refresh_preview()

    def _refresh_preview(self) -> None:
        cfg = self.collect_appearance()
        p = build_palette(cfg.accent_color, surface_tint=cfg.surface_tint)
        fg = readable_text_on_color(cfg.accent_color)
        self.preview_card.setStyleSheet(
            f"QFrame#appearancePreviewCard {{ background-color: {p['bg_panel']}; "
            f"border: 1px solid {p['border']}; border-radius: {cfg.border_radius}px; }}"
        )
        self.preview_sample_label.setStyleSheet(
            f"color: {p['text_primary']}; font-family: '{cfg.editor_font_family}', 'Consolas', monospace; "
            f"font-size: {cfg.editor_font_size}px;"
        )
        self.preview_badge_label.setStyleSheet(
            f"background-color: {p['accent']}; color: {fg}; border-radius: {max(0, min(cfg.border_radius, 8))}px; "
            f"padding: 3px 10px; font-size: {max(10, cfg.ui_font_size - 1)}px; font-weight: 600;"
        )

    def reset_defaults(self) -> None:
        defaults = AppearanceConfig()
        self._selected_accent = defaults.accent_color
        if (idx := self.accent_color_combo.findData(defaults.accent_color)) >= 0:
            self.accent_color_combo.setCurrentIndex(idx)
            self._previous_accent_index = idx
        _select_combo_data(self.surface_tint_combo, defaults.surface_tint)
        _select_combo_data(self.density_combo, defaults.density)
        _select_combo_data(self.radius_combo, defaults.border_radius)
        _select_combo_data(self.editor_font_combo, defaults.editor_font_family)
        self.ui_font_spin.setValue(defaults.ui_font_size)
        self.editor_font_spin.setValue(defaults.editor_font_size)
        self.title_bar_tint_check.setChecked(defaults.title_bar_tint)
        self._refresh_preview()

    def selected_accent_color(self) -> str:
        return self._selected_accent

    def collect_appearance(self) -> AppearanceConfig:
        return AppearanceConfig(
            accent_color=self._selected_accent,
            surface_tint=str(self.surface_tint_combo.currentData() or "subtle"),
            ui_font_size=int(self.ui_font_spin.value()),
            editor_font_family=str(self.editor_font_combo.currentData() or "Cascadia Code"),
            editor_font_size=int(self.editor_font_spin.value()),
            border_radius=int(self.radius_combo.currentData() if self.radius_combo.currentData() is not None else 4),
            density=str(self.density_combo.currentData() or "normal"),
            title_bar_tint=bool(self.title_bar_tint_check.isChecked()),
        )

    def set_tooltips_enabled(self, enabled: bool) -> None:
        for w, tip in (
            (self.accent_color_combo, "Globálna farba akcentu pre celú aplikáciu (nemení sa podľa projektu)."),
            (self.surface_tint_combo, "Určuje, ako výrazne sú tmavé panely tónované farbou akcentu."),
            (self.density_combo, "Odstupy a veľkosť ovládacích prvkov."),
            (self.radius_combo, "Zaoblenie rohov polí, tlačidiel a panelov."),
            (self.ui_font_spin, "Základná veľkosť písma používateľského rozhrania."),
            (self.editor_font_combo, "Neproporcionálne písmo pre editor promptu a výstupné logy."),
            (self.editor_font_spin, "Veľkosť písma v editore promptu a logoch."),
            (self.title_bar_tint_check, "Použije jemné tónovanie hornej lišty okna vo Windows."),
            (self.reset_btn, "Obnoviť predvolený tmavý vzhľad."),
        ):
            apply_tooltip(w, tip, enabled)
