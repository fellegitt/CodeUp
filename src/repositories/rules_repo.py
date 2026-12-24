from __future__ import annotations
#FP: [V3|repo:C] | Načítanie a ukladanie používateľských Coding Rules s predvolenou šablónou.

from dataclasses import dataclass, field
from pathlib import Path

from src.domain.constants import (
    DEFAULT_RULES_PATH,
    GLOBAL_CODING_RULES_FILENAME,
    GLOBAL_DESIGN_RULES_FILENAME,
    PROJECT_DESIGN_INSTRUCTIONS_PATH,
    PROJECT_INSTRUCTIONS_PATH,
    RULES_PATH,
    SYSTEM_LOCKED_INSTRUCTIONS,
)
from src.domain.enums import InstructionScope
from src.domain.models_project import InstructionItem, InstructionsBundle
from src.domain.result import Result
from src.repositories.fs_atomic import atomic_write_text, read_text_safe


@dataclass(frozen=True, slots=True)
class RulesRepository:
    """Repozitár pre správu globálnych, projektových, dizajnových a systémových inštrukcií."""

    project_root: Path
    app_root: Path | None = None
    global_dir: Path | None = None
    rules_rel_path: str = field(default=RULES_PATH)
    default_rules_rel_path: str = field(default=DEFAULT_RULES_PATH)

    @property
    def resolved_global_dir(self) -> Path:
        """Priečinok pre uloženie globálnych inštrukcií CodeUp."""
        if self.global_dir is not None:
            return self.global_dir
        base = self.app_root if self.app_root is not None else self.project_root
        return base / "rules"

    @property
    def rules_path(self) -> Path:
        """Cesta k používateľskému súboru pravidiel projektu."""
        return self.project_root / self.rules_rel_path

    @property
    def default_rules_path(self) -> Path:
        """Cesta k predvolenému súboru pravidiel."""
        base = self.app_root if self.app_root is not None else self.project_root
        return base / self.default_rules_rel_path

    def load_default_rules(self) -> Result[str]:
        """Načíta predvolené pravidlá z rules/default_coding_rules.md."""
        return read_text_safe(self.default_rules_path)

    def load_rules(self) -> Result[str]:
        """Načíta používateľské pravidlá; ak neexistujú, použije predvolené."""
        if self.rules_path.exists():
            return read_text_safe(self.rules_path)
        return self.load_default_rules()

    def save_rules(self, content: str) -> Result[Path]:
        """Atomicky uloží obsah používateľských Coding Rules."""
        if not content.strip():
            return Result.fail("Obsah Coding Rules nesmie byť prázdny.", error_code="VALIDATION_ERROR")
        return atomic_write_text(self.rules_path, content)

    def reset_to_default(self) -> Result[str]:
        """Obnoví používateľské pravidlá podľa predvoleného súboru."""
        default_res = self.load_default_rules()
        if default_res.is_fail:
            return default_res
        save_res = self.save_rules(default_res.unwrap())
        if save_res.is_fail:
            return Result.fail(save_res.error or "Chyba uloženia pravidiel", error_code=save_res.error_code or "IO_ERROR")
        return default_res

    def load_global_coding_rules(self) -> Result[str]:
        """Načíta globálne Coding Rules pre všetky projekty (s fallbackom na predvolené)."""
        path = self.resolved_global_dir / GLOBAL_CODING_RULES_FILENAME
        if path.is_file():
            return read_text_safe(path)
        return self.load_default_rules()

    def save_global_coding_rules(self, content: str) -> Result[Path]:
        """Atomicky uloží globálne Coding Rules do priečinka CodeUp."""
        if not content.strip():
            return Result.fail("Globálne Coding Rules nesmú byť prázdne.", error_code="VALIDATION_ERROR")
        return atomic_write_text(self.resolved_global_dir / GLOBAL_CODING_RULES_FILENAME, content)

    def load_global_design_rules(self) -> Result[str]:
        """Načíta globálne dizajnové inštrukcie pre všetky projekty."""
        path = self.resolved_global_dir / GLOBAL_DESIGN_RULES_FILENAME
        if not path.is_file():
            return Result.ok("")
        return read_text_safe(path)

    def save_global_design_rules(self, content: str) -> Result[Path]:
        """Atomicky uloží globálne dizajnové inštrukcie."""
        return atomic_write_text(self.resolved_global_dir / GLOBAL_DESIGN_RULES_FILENAME, content)

    def load_project_rules(self) -> Result[str]:
        """Načíta projektové inštrukcie z .codeup/project_instructions.md."""
        path = self.project_root / PROJECT_INSTRUCTIONS_PATH
        if not path.is_file():
            return Result.ok("")
        return read_text_safe(path)

    def save_project_rules(self, content: str) -> Result[Path]:
        """Atomicky uloží projektové inštrukcie do .codeup."""
        return atomic_write_text(self.project_root / PROJECT_INSTRUCTIONS_PATH, content)

    def load_project_design_rules(self) -> Result[str]:
        """Načíta projektové dizajnové inštrukcie z .codeup/design_instructions.md."""
        path = self.project_root / PROJECT_DESIGN_INSTRUCTIONS_PATH
        if not path.is_file():
            return Result.ok("")
        return read_text_safe(path)

    def save_project_design_rules(self, content: str) -> Result[Path]:
        """Atomicky uloží projektové dizajnové inštrukcie do .codeup."""
        return atomic_write_text(self.project_root / PROJECT_DESIGN_INSTRUCTIONS_PATH, content)

    def load_system_instructions(self) -> tuple[InstructionItem, ...]:
        """Vráti nemenné read-only systémové inštrukcie aplikácie CodeUp."""
        return tuple(
            InstructionItem(
                instruction_id=inst_id,
                title=title,
                content=content,
                scope=InstructionScope.SYSTEM,
                read_only=True,
            )
            for inst_id, title, content in SYSTEM_LOCKED_INSTRUCTIONS
        )

    def load_instructions_bundle(self) -> Result[InstructionsBundle]:
        """Načíta kompletnú sadu globálnych, projektových a systémových inštrukcií."""
        g_code = self.load_global_coding_rules()
        g_design = self.load_global_design_rules()
        p_rules = self.load_project_rules()
        p_design = self.load_project_design_rules()
        return Result.ok(
            InstructionsBundle(
                global_coding_rules=g_code.unwrap_or(""),
                global_design_rules=g_design.unwrap_or(""),
                project_rules=p_rules.unwrap_or(""),
                project_design_rules=p_design.unwrap_or(""),
                system_instructions=self.load_system_instructions(),
            )
        )
