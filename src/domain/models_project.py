from __future__ import annotations
#FP: [V3|dom:C] | Nemenné DTO modely pre konfiguráciu projektu, príkazy a limity kontextu.

from dataclasses import dataclass, field

import hashlib
import json

from src.domain.constants import (
    COMMAND_TIMEOUT_SEC,
    DEFAULT_AI_STUDIO_TITLE_MATCH,
    DEFAULT_AI_STUDIO_URL,
    DEFAULT_GEMINI_TITLE_MATCH,
    DEFAULT_GEMINI_URL,
    DEFAULT_GLOBAL_BLACKLIST,
    DEFAULT_GLOBAL_MANIFEST_EN,
    DEFAULT_MAX_ATTACHMENTS,
    DEFAULT_PASTE_DELAY_MS,
    DEFAULT_PASTE_TIMEOUT_SEC,
    DEFAULT_PROJECT_ACCENT,
    DEFAULT_PYTHON_VERSION,
    MAX_FILES,
    MAX_TOKENS_PER_FILE,
    PROJECT_ACCENT_PALETTE,
    RULES_PATH,
    SCHEMA_VERSION,
    SYSTEM_LOCKED_INSTRUCTIONS,
)
from src.domain.enums import InstructionScope, PlatformType, PromptTarget

_HEX_DIGITS = frozenset("0123456789ABCDEF")


def normalize_hex_color(value: str | None) -> str | None:
    """Normalizuje hex farbu na tvar #RRGGBB alebo vráti None pri neplatnom vstupe."""
    if not value:
        return None
    clean = value.strip().upper()
    if clean.startswith("#"):
        clean = clean[1:]
    if len(clean) != 6 or any(ch not in _HEX_DIGITS for ch in clean):
        return None
    return f"#{clean}"


def deterministic_project_accent(seed: str) -> str:
    """Vyberie deterministickú farbu z palety 12 projektových farieb podľa reťazca."""
    clean_seed = seed.strip().lower()
    if not clean_seed:
        return DEFAULT_PROJECT_ACCENT
    digest = hashlib.sha256(clean_seed.encode("utf-8")).digest()
    idx = int.from_bytes(digest[:4], "big") % len(PROJECT_ACCENT_PALETTE)
    return PROJECT_ACCENT_PALETTE[idx]


def resolve_project_accent(raw_color: str | None, seed: str = "") -> str:
    """Vráti validnú hex farbu projektu alebo deterministický fallback z palety."""
    normalized = normalize_hex_color(raw_color)
    if normalized is not None:
        return normalized
    return deterministic_project_accent(seed)


@dataclass(frozen=True, slots=True)
class ContextLimits:
    """Limity kontextu pri príprave promptu a spúšťaní príkazov."""

    max_tokens_per_file: int = MAX_TOKENS_PER_FILE
    max_files: int = MAX_FILES
    command_timeout_sec: int = COMMAND_TIMEOUT_SEC

    def __post_init__(self) -> None:
        if self.max_tokens_per_file <= 0:
            raise ValueError("max_tokens_per_file musí byť kladné číslo.")
        if self.max_files <= 0:
            raise ValueError("max_files musí byť kladné číslo.")
        if self.command_timeout_sec <= 0:
            raise ValueError("command_timeout_sec musí byť kladné číslo.")


@dataclass(frozen=True, slots=True)
class CommandConfig:
    """Konfigurácia príkazov na testovanie, lint a zostavenie projektu."""

    test_command: tuple[str, ...] = ()
    lint_command: tuple[str, ...] = ()
    build_command: tuple[str, ...] = ()
    timeout_sec: int = COMMAND_TIMEOUT_SEC

    def __post_init__(self) -> None:
        if self.timeout_sec <= 0:
            raise ValueError("timeout_sec musí byť kladné číslo.")


@dataclass(frozen=True, slots=True)
class BlacklistConfig:
    """Konfigurácia blacklistu súborov, priečinkov a prípon pri skenovaní projektu."""

    files: tuple[str, ...] = ()
    dirs: tuple[str, ...] = ()
    extensions: tuple[str, ...] = ()

    def normalized_extensions(self) -> tuple[str, ...]:
        """Vráti normalizované prípony malými písmenami s úvodnou bodkou."""
        cleaned: list[str] = []
        for ext in self.extensions:
            item = ext.strip().lower()
            if not item:
                continue
            cleaned.append(item if item.startswith(".") else f".{item}")
        return tuple(dict.fromkeys(cleaned))


@dataclass(frozen=True, slots=True)
class InstructionItem:
    """Jedna inštrukcia rozdelená podľa rozsahu (globálna, projektová, systémová)."""

    instruction_id: str
    title: str
    content: str
    scope: InstructionScope
    is_design: bool = False
    read_only: bool = False

    def __post_init__(self) -> None:
        if not self.instruction_id.strip():
            raise ValueError("instruction_id nesmie byť prázdny.")
        if not self.title.strip():
            raise ValueError("title inštrukcie nesmie byť prázdny.")


@dataclass(frozen=True, slots=True)
class InstructionsBundle:
    """Zoskupené globálne, projektové, dizajnové a systémové inštrukcie."""

    global_coding_rules: str = ""
    global_design_rules: str = ""
    project_rules: str = ""
    project_design_rules: str = ""
    system_instructions: tuple[InstructionItem, ...] = ()


@dataclass(frozen=True, slots=True)
class InstructionSection:
    # Dynamická sekcia inštrukcií (EN) s prioritou a príznakom zamknutia poradia.
    id: str
    title: str
    priority: int = 10
    enabled: bool = True
    locked_priority: bool = False
    content: str = ""

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise ValueError("id sekcie nesmie byť prázdne.")
        if not self.title.strip():
            raise ValueError("title sekcie nesmie byť prázdny.")
        if self.priority < 1:
            raise ValueError("priority sekcie musí byť >= 1.")


@dataclass(frozen=True, slots=True)
class ProjectOverrides:
    # Projektové null-inherit prepísania globálnych limitov a blacklistu (None = dedí z globálnej konfigurácie).
    max_tokens_per_file: int | None = None
    max_files: int | None = None
    command_timeout_sec: int | None = None
    blacklist_patterns: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        if self.max_tokens_per_file is not None and self.max_tokens_per_file <= 0:
            raise ValueError("max_tokens_per_file override musí byť kladné číslo.")
        if self.max_files is not None and self.max_files <= 0:
            raise ValueError("max_files override musí byť kladné číslo.")
        if self.command_timeout_sec is not None and self.command_timeout_sec <= 0:
            raise ValueError("command_timeout_sec override musí byť kladné číslo.")


@dataclass(frozen=True, slots=True)
class ProjectProfile:
    """Nemenný profil spravovaného projektu."""

    name: str
    root_path: str
    platform: PlatformType = PlatformType.PYTHON
    python_version: str = DEFAULT_PYTHON_VERSION
    rules_path: str = RULES_PATH
    overview_path: str = ""
    ignore_patterns: tuple[str, ...] = ()
    blacklist: BlacklistConfig = field(default_factory=BlacklistConfig)
    limits: ContextLimits = field(default_factory=ContextLimits)
    commands: CommandConfig = field(default_factory=CommandConfig)
    schema_version: int = SCHEMA_VERSION
    show_tooltips: bool = True
    project_manifest: str = ""
    project_sections: tuple[InstructionSection, ...] = ()
    overrides: ProjectOverrides = field(default_factory=ProjectOverrides)
    accent_color: str = ""

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("name projektu nesmie byť prázdny.")
        if not self.root_path.strip():
            raise ValueError("root_path projektu nesmie byť prázdna.")
        if not self.python_version.strip():
            raise ValueError("python_version nesmie byť prázdna.")
        if self.schema_version < 1:
            raise ValueError("schema_version musí byť aspoň 1.")
        resolved_accent = resolve_project_accent(self.accent_color, seed=self.root_path or self.name)
        object.__setattr__(self, "accent_color", resolved_accent)


@dataclass(frozen=True, slots=True)
class AiTargetProfile:
    """Profil cieľovej AI služby pre bezpečné otvorenie a Ctrl+V."""

    name: str
    url: str
    window_title_match: str
    paste_delay_ms: int = DEFAULT_PASTE_DELAY_MS
    timeout_sec: int = DEFAULT_PASTE_TIMEOUT_SEC
    max_attachments: int = DEFAULT_MAX_ATTACHMENTS

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("name profilu AI nesmie byť prázdny.")
        if not self.url.strip().lower().startswith(("https://", "http://")):
            raise ValueError("url profilu AI musí začínať na http:// alebo https://.")
        if not self.window_title_match.strip():
            raise ValueError("window_title_match nesmie byť prázdny.")
        if self.paste_delay_ms < 0:
            raise ValueError("paste_delay_ms nesmie byť záporné číslo.")
        if self.timeout_sec <= 0:
            raise ValueError("timeout_sec musí byť kladné číslo.")
        if self.max_attachments <= 0:
            raise ValueError("max_attachments musí byť kladné číslo.")


def build_ai_target_profile(
    target: PromptTarget,
    gemini_url: str = DEFAULT_GEMINI_URL,
    ai_studio_url: str = DEFAULT_AI_STUDIO_URL,
    paste_delay_ms: int = DEFAULT_PASTE_DELAY_MS,
    timeout_sec: int = DEFAULT_PASTE_TIMEOUT_SEC,
    max_attachments: int = DEFAULT_MAX_ATTACHMENTS,
) -> AiTargetProfile:
    """Zostaví prednastavený profil cieľa AI podľa vybraného režimu."""
    if target == PromptTarget.AI_STUDIO:
        clean_url = ai_studio_url.strip() or DEFAULT_AI_STUDIO_URL
        return AiTargetProfile(
            name="AI Studio",
            url=clean_url,
            window_title_match=DEFAULT_AI_STUDIO_TITLE_MATCH,
            paste_delay_ms=paste_delay_ms,
            timeout_sec=timeout_sec,
            max_attachments=max_attachments,
        )
    clean_url = gemini_url.strip() or DEFAULT_GEMINI_URL
    return AiTargetProfile(
        name="Gemini",
        url=clean_url,
        window_title_match=DEFAULT_GEMINI_TITLE_MATCH,
        paste_delay_ms=paste_delay_ms,
        timeout_sec=timeout_sec,
        max_attachments=max_attachments,
    )


@dataclass(frozen=True, slots=True)
class UiPreferences:
    """Perzistentné nastavenia hlavného okna (vybraný AI model, checkboxy, stav panelov)."""

    prompt_target: str = PromptTarget.GEMINI.value
    copy_as_text: bool = False
    right_sidebar_expanded: bool = False
    active_nav_index: int = 0
    main_splitter_sizes: tuple[int, ...] = ()
    center_splitter_sizes: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        valid_targets = {t.value for t in PromptTarget}
        if self.prompt_target not in valid_targets:
            object.__setattr__(self, "prompt_target", PromptTarget.GEMINI.value)
        object.__setattr__(self, "active_nav_index", max(0, min(2, int(self.active_nav_index))))


@dataclass(frozen=True, slots=True)
class AppearanceConfig:
    """Globálne nastavenie tmavého vzhľadu aplikácie (nezávislé od projektu)."""

    accent_color: str = DEFAULT_PROJECT_ACCENT
    bg_color: str = "#1E1E1E"
    surface_color: str = "#252526"
    surface_tint: str = "neutral"
    ui_font_size: int = 13
    editor_font_family: str = "Cascadia Code"
    editor_font_size: int = 13
    border_radius: int = 4
    density: str = "normal"
    title_bar_tint: bool = False

    def __post_init__(self) -> None:
        resolved = normalize_hex_color(self.accent_color) or DEFAULT_PROJECT_ACCENT
        object.__setattr__(self, "accent_color", resolved)
        object.__setattr__(self, "bg_color", normalize_hex_color(self.bg_color) or "#1E1E1E")
        object.__setattr__(self, "surface_color", normalize_hex_color(self.surface_color) or "#252526")
        if self.surface_tint not in ("neutral", "subtle", "tinted"):
            object.__setattr__(self, "surface_tint", "neutral")
        object.__setattr__(self, "ui_font_size", max(11, min(16, int(self.ui_font_size))))
        font = self.editor_font_family.strip() or "Cascadia Code"
        object.__setattr__(self, "editor_font_family", font)
        object.__setattr__(self, "editor_font_size", max(10, min(20, int(self.editor_font_size))))
        object.__setattr__(self, "border_radius", max(0, min(10, int(self.border_radius))))
        if self.density not in ("compact", "normal", "comfortable"):
            object.__setattr__(self, "density", "normal")


@dataclass(frozen=True, slots=True)
class GlobalConfig:
    # Globálna konfigurácia používateľa (global_config.json) pre všetky projekty.
    global_manifest: str = DEFAULT_GLOBAL_MANIFEST_EN
    global_sections: tuple[InstructionSection, ...] = ()
    ai_targets: tuple[AiTargetProfile, ...] = ()
    limits: ContextLimits = field(default_factory=ContextLimits)
    show_tooltips: bool = True
    paste_delay_ms: int = DEFAULT_PASTE_DELAY_MS
    blacklist_patterns: tuple[str, ...] = DEFAULT_GLOBAL_BLACKLIST
    appearance: AppearanceConfig = field(default_factory=AppearanceConfig)
    ui_prefs: UiPreferences = field(default_factory=UiPreferences)
    github_token: str = ""
    github_auto_publish_enabled: bool = False
    github_auto_publish_interval_sec: int = 300
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.paste_delay_ms < 0:
            raise ValueError("paste_delay_ms nesmie byť záporné číslo.")
        object.__setattr__(self, "github_auto_publish_interval_sec", max(30, min(86400, int(self.github_auto_publish_interval_sec))))


def resolve_effective_limits(global_cfg: GlobalConfig, overrides: ProjectOverrides) -> ContextLimits:
    # Aplikuje projektové null-inherit prepísania na globálne limity.
    return ContextLimits(
        max_tokens_per_file=(
            overrides.max_tokens_per_file
            if overrides.max_tokens_per_file is not None
            else global_cfg.limits.max_tokens_per_file
        ),
        max_files=overrides.max_files if overrides.max_files is not None else global_cfg.limits.max_files,
        command_timeout_sec=(
            overrides.command_timeout_sec
            if overrides.command_timeout_sec is not None
            else global_cfg.limits.command_timeout_sec
        ),
    )


def resolve_effective_blacklist(global_cfg: GlobalConfig, overrides: ProjectOverrides) -> tuple[str, ...]:
    # Ak projekt nemá blacklist override (None), zdedí globálny Python+Flutter blacklist.
    if overrides.blacklist_patterns is not None:
        return overrides.blacklist_patterns
    return global_cfg.blacklist_patterns


def format_enabled_sections(sections: tuple[InstructionSection, ...]) -> tuple[str, ...]:
    # Zoradí aktívne sekcie podľa priority a vráti ich v textovom tvare pre prompt.
    ordered = sorted((sec for sec in sections if sec.enabled), key=lambda s: (s.priority, s.title))
    return tuple(f"### {sec.title}\n{sec.content.strip()}".strip() for sec in ordered if sec.content.strip())


def build_system_contract_json() -> str:
    # Vytvorí JSON reprezentáciu uzamknutého systémového kontraktu (Read-Only).
    payload = {
        "schema_version": SCHEMA_VERSION,
        "read_only": True,
        "instructions": [
            {"id": item_id, "title": title, "content": content}
            for item_id, title, content in SYSTEM_LOCKED_INSTRUCTIONS
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)
