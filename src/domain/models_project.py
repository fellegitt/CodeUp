from __future__ import annotations
#FP: [V3|dom:C] | Nemenné DTO modely pre konfiguráciu projektu, príkazy a limity kontextu.

from dataclasses import dataclass, field

from src.domain.constants import (
    COMMAND_TIMEOUT_SEC,
    DEFAULT_AI_STUDIO_TITLE_MATCH,
    DEFAULT_AI_STUDIO_URL,
    DEFAULT_GEMINI_TITLE_MATCH,
    DEFAULT_GEMINI_URL,
    DEFAULT_MAX_ATTACHMENTS,
    DEFAULT_PASTE_DELAY_MS,
    DEFAULT_PASTE_TIMEOUT_SEC,
    DEFAULT_PYTHON_VERSION,
    MAX_FILES,
    MAX_TOKENS_PER_FILE,
    OVERVIEW_DOC_PATH,
    RULES_PATH,
    SCHEMA_VERSION,
)
from src.domain.enums import InstructionScope, PlatformType, PromptTarget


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
class ProjectProfile:
    """Nemenný profil spravovaného projektu."""

    name: str
    root_path: str
    platform: PlatformType = PlatformType.PYTHON
    python_version: str = DEFAULT_PYTHON_VERSION
    rules_path: str = RULES_PATH
    overview_path: str = OVERVIEW_DOC_PATH
    ignore_patterns: tuple[str, ...] = ()
    blacklist: BlacklistConfig = field(default_factory=BlacklistConfig)
    limits: ContextLimits = field(default_factory=ContextLimits)
    commands: CommandConfig = field(default_factory=CommandConfig)
    schema_version: int = SCHEMA_VERSION
    show_tooltips: bool = True

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("name projektu nesmie byť prázdny.")
        if not self.root_path.strip():
            raise ValueError("root_path projektu nesmie byť prázdna.")
        if not self.python_version.strip():
            raise ValueError("python_version nesmie byť prázdna.")
        if self.schema_version < 1:
            raise ValueError("schema_version musí byť aspoň 1.")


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
