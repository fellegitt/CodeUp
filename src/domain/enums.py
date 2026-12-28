from __future__ import annotations
#FP: [V3|dom:C] | Doménové Enumy pre platformy, WIP engine, blokový protokol a logovanie AI interakcií.

from enum import StrEnum


class PlatformType(StrEnum):
    """Podporované cieľové platformy projektu."""

    PYTHON = "python"
    ANDROID_GRADLE = "android_gradle"
    FLUTTER = "flutter"
    GENERIC = "generic"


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
    """Stavy úlohy v WIP engine (.codeup/wip_state.json)."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    AWAITING_TEST = "awaiting_test"
    TEST_FAILED = "test_failed"
    BLOCKED = "blocked"
    DONE = "done"


class AiInteractionPhase(StrEnum):
    """Fázy životného cyklu interakcie medzi AI a aplikáciou CodeUp."""

    PROMPT_BUILD = "prompt_build"
    PROMPT_SEND_CLIPBOARD = "prompt_send_clipboard"
    PROMPT_SEND_BROWSER = "prompt_send_browser"
    RESPONSE_RECEIVE = "response_receive"
    BLOCK_PARSE = "block_parse"
    PATCH_PLAN = "patch_plan"
    PATCH_APPLY = "patch_apply"
    VERIFICATION = "verification"
    ERROR = "error"


class AiInteractionStatus(StrEnum):
    """Výsledný stav zaznamenanej fázy interakcie."""

    OK = "ok"
    FAILED = "failed"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"
