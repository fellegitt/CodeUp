from __future__ import annotations
#FP: [V3|ui:C] | Dialóg Nastavenia s vyhľadávaním, panelom kategórií, AI odkazmi, limitmi a editorom blacklistu.
#FD: id=ui.settings_dialog | triggers=result_payload,filter_categories | inputs=StoredProjectConfig | outputs=SettingsDialogResult

import shlex
from dataclasses import dataclass, field
from typing import Protocol

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QSpinBox,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.domain.constants import MAX_FILES, MAX_TOKENS_PER_FILE
from src.domain.models_project import BlacklistConfig
from src.gui.theme.icons import get_icon
from src.domain.models_project import ProjectProfile
from src.gui.theme.stylesheet import apply_tooltip


class StoredProjectConfig(Protocol):
    """Minimálny kontrakt konfigurácie pre dialóg Nastavenia bez importu z repositories."""

    @property
    def profile(self) -> ProjectProfile: ...

    @property
    def gemini_url(self) -> str: ...

    @property
    def ai_studio_url(self) -> str: ...

    @property
    def show_tooltips(self) -> bool: ...

_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("Všeobecné a AI", "všeobecné gemini ai studio url tooltipy odkazy"),
    ("Limity a príkazy", "limity tokeny súbory testy lint príkazy"),
    ("Blacklist", "blacklist ignorované súbory priečinky prípony"),
)


@dataclass(frozen=True, slots=True)
class SettingsDialogResult:
    """Výsledné hodnoty uložené používateľom v dialógu Nastavenia."""

    gemini_url: str
    ai_studio_url: str
    show_tooltips: bool
    blacklist: BlacklistConfig = field(default_factory=BlacklistConfig)
    max_tokens_per_file: int = MAX_TOKENS_PER_FILE
    max_files: int = MAX_FILES
    test_command: tuple[str, ...] = ()
    lint_command: tuple[str, ...] = ()


def _is_valid_http_url(url: str) -> bool:
    lowered = url.strip().lower()
    return lowered.startswith("https://") or lowered.startswith("http://")


def _parse_lines(raw: str) -> tuple[str, ...]:
    items = [line.strip() for line in raw.splitlines() if line.strip()]
    return tuple(dict.fromkeys(items))


def _parse_cmd(raw: str) -> tuple[str, ...]:
    clean = raw.strip()
    return tuple(shlex.split(clean, posix=False)) if clean else ()


class SettingsDialog(QDialog):
    """Dialóg Nastavenia s vyhľadávaním, kategóriami a správou blacklistu."""

    def __init__(self, config: StoredProjectConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Nastavenia")
        self.resize(780, 480)
        self._result: SettingsDialogResult | None = None
        self._build_ui(config)
        self._apply_tooltips(config.show_tooltips)

    def _build_ui(self, config: StoredProjectConfig) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(8)
        root.addLayout(self._build_search_bar())

        body = QHBoxLayout()
        body.setSpacing(10)
        self.category_list = QListWidget(self)
        self.category_list.setFixedWidth(200)
        for label, _keywords in _CATEGORIES:
            self.category_list.addItem(QListWidgetItem(label))

        self.content_stack = QStackedWidget(self)
        self.content_stack.addWidget(self._build_general_page(config))
        self.content_stack.addWidget(self._build_limits_page(config))
        self.content_stack.addWidget(self._build_blacklist_page(config.profile.blacklist))

        self.category_list.currentRowChanged.connect(self.content_stack.setCurrentIndex)
        self.category_list.setCurrentRow(0)
        body.addWidget(self.category_list)
        body.addWidget(self.content_stack, 1)
        root.addLayout(body, 1)
        root.addLayout(self._build_buttons())

    def _build_search_bar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        icon_lbl = QLabel(self)
        icon_lbl.setPixmap(get_icon("search", size=16).pixmap(16, 16))
        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("Hľadať v nastaveniach...")
        self.search_edit.textChanged.connect(self._filter_categories)
        row.addWidget(icon_lbl)
        row.addWidget(self.search_edit, 1)
        return row

    def _build_general_page(self, config: StoredProjectConfig) -> QWidget:
        page = QWidget(self)
        form = QFormLayout(page)
        self.gemini_url_edit = QLineEdit(config.gemini_url, page)
        self.ai_studio_url_edit = QLineEdit(config.ai_studio_url, page)
        self.tooltips_check = QCheckBox("Zobrazovať slovenské tooltipy v GUI", page)
        self.tooltips_check.setChecked(config.show_tooltips)
        self.tooltips_check.toggled.connect(self._apply_tooltips)
        form.addRow("URL odkaz pre Gemini:", self.gemini_url_edit)
        form.addRow("URL odkaz pre AI Studio:", self.ai_studio_url_edit)
        form.addRow("Tooltipy:", self.tooltips_check)
        return page

    def _build_limits_page(self, config: StoredProjectConfig) -> QWidget:
        page = QWidget(self)
        form = QFormLayout(page)
        prof = config.profile
        self.max_tokens_spin = QSpinBox(page)
        self.max_tokens_spin.setRange(1000, 500000)
        self.max_tokens_spin.setSingleStep(1000)
        self.max_tokens_spin.setValue(prof.limits.max_tokens_per_file or MAX_TOKENS_PER_FILE)
        self.max_files_spin = QSpinBox(page)
        self.max_files_spin.setRange(1, 100)
        self.max_files_spin.setValue(prof.limits.max_files or MAX_FILES)
        self.test_cmd_edit = QLineEdit(" ".join(prof.commands.test_command), page)
        self.lint_cmd_edit = QLineEdit(" ".join(prof.commands.lint_command), page)
        form.addRow("Max. tokenov na súbor:", self.max_tokens_spin)
        form.addRow("Max. súborov v jednej časti:", self.max_files_spin)
        form.addRow("Príkaz pre testy:", self.test_cmd_edit)
        form.addRow("Príkaz pre lint:", self.lint_cmd_edit)
        return page

    def _build_blacklist_page(self, blacklist: BlacklistConfig) -> QWidget:
        page = QWidget(self)
        vbox = QVBoxLayout(page)
        self.blacklist_files_edit = QPlainTextEdit("\n".join(blacklist.files), page)
        self.blacklist_dirs_edit = QPlainTextEdit("\n".join(blacklist.dirs), page)
        self.blacklist_exts_edit = QPlainTextEdit("\n".join(blacklist.extensions), page)
        vbox.addWidget(QLabel("Blacklisted súbory (1 na riadok):", page))
        vbox.addWidget(self.blacklist_files_edit, 1)
        vbox.addWidget(QLabel("Blacklisted priečinky (1 na riadok):", page))
        vbox.addWidget(self.blacklist_dirs_edit, 1)
        vbox.addWidget(QLabel("Blacklisted prípony (napr. .pyc, 1 na riadok):", page))
        vbox.addWidget(self.blacklist_exts_edit, 1)
        return page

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

    def _filter_categories(self, query: str) -> None:
        needle = query.strip().lower()
        first_visible = -1
        for idx, (label, keywords) in enumerate(_CATEGORIES):
            item = self.category_list.item(idx)
            matched = not needle or needle in label.lower() or needle in keywords
            item.setHidden(not matched)
            if matched and first_visible < 0:
                first_visible = idx
        if first_visible >= 0:
            self.category_list.setCurrentRow(first_visible)

    def _apply_tooltips(self, enabled: bool) -> None:
        tooltips = {
            self.search_edit: "Vyhľadávanie v skupinách nastavení.",
            self.category_list: "Skupiny nastavení aplikácie a projektu.",
            self.gemini_url_edit: "Webová adresa cieľovej služby Gemini.",
            self.ai_studio_url_edit: "Webová adresa cieľovej služby Google AI Studio.",
            self.tooltips_check: "Globálne zapnutie alebo vypnutie slovenských tooltipov.",
            self.max_tokens_spin: "Maximálny odhadovaný počet tokenov v jednom výstupnom súbore.",
            self.max_files_spin: "Maximálny počet súborov v jednej časti promptu.",
            self.test_cmd_edit: "Príkaz spúšťaný na overenie testov.",
            self.lint_cmd_edit: "Voliteľný lint príkaz projektu.",
            self.blacklist_files_edit: "Relatívne cesty alebo názvy súborov skrytých v strome projektu.",
            self.blacklist_dirs_edit: "Názvy alebo cesty priečinkov skrytých v strome projektu.",
            self.blacklist_exts_edit: "Prípony súborov skrytých v strome projektu.",
            self.cancel_btn: "Zavrie okno nastavení bez uloženia zmien.",
            self.save_btn: "Uloží nastavenia a blacklist do konfigurácie projektu.",
        }
        for widget, text in tooltips.items():
            apply_tooltip(widget, text, enabled)

    def _handle_save(self) -> None:
        gemini_url = self.gemini_url_edit.text().strip()
        ai_studio_url = self.ai_studio_url_edit.text().strip()
        if not _is_valid_http_url(gemini_url) or not _is_valid_http_url(ai_studio_url):
            QMessageBox.warning(self, "Neplatná URL", "Oba odkazy musia začínať na http:// alebo https://.")
            return
        try:
            test_cmd = _parse_cmd(self.test_cmd_edit.text())
            lint_cmd = _parse_cmd(self.lint_cmd_edit.text())
        except ValueError as exc:
            QMessageBox.warning(self, "Neplatný príkaz", f"Príkaz obsahuje neuzavreté úvodzovky: {exc}")
            return
        blacklist = BlacklistConfig(
            files=_parse_lines(self.blacklist_files_edit.toPlainText()),
            dirs=_parse_lines(self.blacklist_dirs_edit.toPlainText()),
            extensions=_parse_lines(self.blacklist_exts_edit.toPlainText()),
        )
        self._result = SettingsDialogResult(
            gemini_url=gemini_url,
            ai_studio_url=ai_studio_url,
            show_tooltips=bool(self.tooltips_check.isChecked()),
            blacklist=blacklist,
            max_tokens_per_file=int(self.max_tokens_spin.value()),
            max_files=int(self.max_files_spin.value()),
            test_command=test_cmd,
            lint_command=lint_cmd,
        )
        self.accept()

    def result_payload(self) -> SettingsDialogResult | None:
        """Vráti uložené nastavenia alebo None pri zrušení."""
        return self._result
