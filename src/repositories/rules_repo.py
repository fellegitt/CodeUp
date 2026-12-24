from __future__ import annotations
#FP: [V3|repo:C] | Načítanie a ukladanie používateľských Coding Rules s predvolenou šablónou.

from dataclasses import dataclass, field
from pathlib import Path

from src.domain.constants import DEFAULT_RULES_PATH, RULES_PATH
from src.domain.result import Result
from src.repositories.fs_atomic import atomic_write_text, read_text_safe


@dataclass(frozen=True, slots=True)
class RulesRepository:
    """Repozitár pre správu 16 Coding Rules projektu."""

    project_root: Path
    app_root: Path | None = None
    rules_rel_path: str = field(default=RULES_PATH)
    default_rules_rel_path: str = field(default=DEFAULT_RULES_PATH)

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
