from __future__ import annotations
#FP: [V3|dom:C] | Predvolené systémové limity, verzie a kanonické relatívne cesty aplikácie bez I/O.

from typing import Final

SCHEMA_VERSION: Final[int] = 1
DEFAULT_PYTHON_VERSION: Final[str] = "3.14.3"
UTF8_ENCODING: Final[str] = "utf-8"

MAX_TOKENS_PER_FILE: Final[int] = 40000
MAX_FILES: Final[int] = 10
COMMAND_TIMEOUT_SEC: Final[int] = 120
DEFAULT_TOKEN_COEFFICIENT: Final[float] = 3.426

CODING_RULES_COUNT: Final[int] = 18
MAX_SLOC_PER_FILE: Final[int] = 200
MAX_SLOC_PER_FUNCTION: Final[int] = 25
MAX_NESTING_LEVEL: Final[int] = 3

CODEUP_DIR: Final[str] = ".codeup"
PROJECT_PROFILE_PATH: Final[str] = ".codeup/project.json"
WIP_TASKS_PATH: Final[str] = ".codeup/wip.json"
WIP_STATE_PATH: Final[str] = ".codeup/wip_state.json"
WIP_TXT_PATH: Final[str] = ".codeup/wip.txt"
WIP_MAX_TOKENS: Final[int] = 30000
MAX_STAGNATION_ROUNDS: Final[int] = 2
MAX_CONSECUTIVE_NEED_FILES_ROUNDS: Final[int] = 2
STAGNATION_LOCK_MARKER: Final[str] = "STAGNATION_LOCK"
RULES_PATH: Final[str] = ".codeup/coding_rules.md"
HISTORY_DIR: Final[str] = ".codeup/history"
SCREENSHOTS_DIR: Final[str] = ".codeup/screenshots"
ALLOWED_SCREENSHOT_EXTS: Final[tuple[str, ...]] = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")
STATS_PATH: Final[str] = ".codeup/stats.json"
IMPROVEMENTS_PATH: Final[str] = ".codeup/improvements.json"
PROMPT_OUT_DIR: Final[str] = ".codeup/out"
PROMPT_FILE_PATH: Final[str] = ".codeup/prompt.txt"
PROJECT_INSTRUCTIONS_PATH: Final[str] = ".codeup/project_instructions.md"
PROJECT_DESIGN_INSTRUCTIONS_PATH: Final[str] = ".codeup/design_instructions.md"
GLOBAL_CODING_RULES_FILENAME: Final[str] = "global_coding_rules.md"
GLOBAL_DESIGN_RULES_FILENAME: Final[str] = "global_design_rules.md"

DEFAULT_RULES_PATH: Final[str] = "rules/default_coding_rules.md"
OVERVIEW_DOC_PATH: Final[str] = ".codeup/docs/OVERVIEW.md"
DEFAULT_GEMINI_URL: Final[str] = "https://gemini.google.com/app"
DEFAULT_AI_STUDIO_URL: Final[str] = "https://aistudio.google.com/"
DEFAULT_GEMINI_TITLE_MATCH: Final[str] = "Gemini"
DEFAULT_AI_STUDIO_TITLE_MATCH: Final[str] = "AI Studio"
DEFAULT_PASTE_DELAY_MS: Final[int] = 1500
DEFAULT_PASTE_TIMEOUT_SEC: Final[int] = 20
DEFAULT_MAX_ATTACHMENTS: Final[int] = 10

SUPPORTED_MANIFEST_FILES: Final[tuple[str, ...]] = (
    "pyproject.toml",
    "requirements.txt",
    "build.gradle",
    "build.gradle.kts",
    "app/build.gradle",
    "app/build.gradle.kts",
    "pubspec.yaml",
    "package.json",
)
ANDROID_MANIFEST_MARKERS: Final[tuple[str, ...]] = (
    "build.gradle",
    "build.gradle.kts",
    "settings.gradle",
    "settings.gradle.kts",
    "app/build.gradle",
    "app/build.gradle.kts",
)
PYTHON_MANIFEST_MARKERS: Final[tuple[str, ...]] = (
    "pyproject.toml",
    "requirements.txt",
    "setup.py",
    "setup.cfg",
)
FLUTTER_MANIFEST_MARKERS: Final[tuple[str, ...]] = ("pubspec.yaml",)
MANIFEST_TECH_LABELS: Final[dict[str, str]] = {
    "pyproject.toml": "TOML/PyProject",
    "requirements.txt": "Pip",
    "build.gradle": "Gradle (Groovy)",
    "build.gradle.kts": "Gradle (Kotlin DSL)",
    "pubspec.yaml": "Pub",
    "package.json": "Node.js",
}

SYSTEM_LOCKED_INSTRUCTIONS: Final[tuple[tuple[str, str, str], ...]] = (
    (
        "sys_json_contract",
        "Kontrakt štruktúrovanej AI odpovede",
        "AI odpoveď musí dodržať JSON kontrakt s poľami edits, wip_updates, test_targets, need_files, improvements, questionnaire a overview_tldr.",
    ),
    (
        "sys_codeup_workspace",
        "Izolácia CodeUp súborov do .codeup",
        "Všetky súbory spravované aplikáciou CodeUp (mapa, pravidlá, dokumentácia, prompt, výstupné dávky, WIP a konfigurácia) sa ukladajú výhradne do priečinka .codeup.",
    ),
    (
        "sys_ui_vscode_icons",
        "Povinné farebné VS Code ikonky, sivý switch a centralizácia nastavení",
        "Povinne používať rôznofarebné VS Code ikonky namiesto textových tlačidiel; switch ikonka vo vypnutom stave je vždy sivá a všetky nastavenia musia byť centralizované v Nastaveniach.",
    ),
)
