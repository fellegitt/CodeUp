from __future__ import annotations
#FP: [V3|dom:C] | Definuje doménové Enumy pre platformy, WIP stavy, vylepšenia, otázky a patch akcie.

from enum import StrEnum


class PlatformType(StrEnum):
    """Podporované cieľové platformy projektu."""

    PYTHON = "python"
    ANDROID_GRADLE = "android_gradle"
    FLUTTER = "flutter"
    GENERIC = "generic"


class WipStatus(StrEnum):
    """Životný cyklus úlohy vo WIP frontoch."""

    TODO = "todo"
    IN_PROGRESS = "in_progress"
    AWAITING_TEST = "awaiting_test"
    TEST_FAILED = "test_failed"
    DONE = "done"


class ImprovementCategory(StrEnum):
    """Kategórie návrhov na vylepšenie projektu."""

    TECHNICAL = "technical"
    UI_UX = "ui_ux"
    WORKFLOW = "workflow"
    SIMPLICITY = "simplicity"


class QuestionType(StrEnum):
    """Typy položiek v interaktívnom dotazníku."""

    SINGLE_CHOICE = "single_choice"
    MULTIPLE_CHOICE = "multiple_choice"
    YES_NO = "yes_no"


class PatchAction(StrEnum):
    """Podporované operácie v patch pláne."""

    WRITE = "write"
    REPLACE = "replace"
    DELETE = "delete"


class PromptTarget(StrEnum):
    """Cieľová AI platforma pre prilepenie promptu zo schránky."""

    GEMINI = "gemini"
    AI_STUDIO = "ai_studio"


class InstructionScope(StrEnum):
    """Rozsah a pôvod inštrukcií (globálne, projektové, systémové)."""

    GLOBAL = "global"
    PROJECT = "project"
    SYSTEM = "system"


class DeltaQuestionType(StrEnum):
    """Typy rozhodovacích otázok v JSON delte blokového protokolu."""

    SINGLE = "single"
    MULTIPLE = "multiple"
    YES_NO = "yes_no"


class IdeaCategory(StrEnum):
    """Kategórie návrhov na zlepšenie v JSON delte blokového protokolu."""

    ZJEDNODUSENIE = "ZJEDNODUSENIE"
    UX = "UX"
    STABILITA = "STABILITA"
    INE = "INE"


class WipTaskStatus(StrEnum):
    """Stavy úlohy v novom WIP engine (.codeup/wip_state.json)."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    AWAITING_TEST = "awaiting_test"
    TEST_FAILED = "test_failed"
    BLOCKED = "blocked"
    DONE = "done"
