from __future__ import annotations
#FP: [V3|dom:C] | Nemenné DTO modely pre konfiguráciu projektu, príkazy a limity kontextu.

from dataclasses import dataclass, field

from src.domain.constants import (
    COMMAND_TIMEOUT_SEC,
    DEFAULT_PYTHON_VERSION,
    MAX_FILES,
    MAX_TOKENS_PER_FILE,
    OVERVIEW_DOC_PATH,
    RULES_PATH,
    SCHEMA_VERSION,
)
from src.domain.enums import InstructionScope, PlatformType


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
