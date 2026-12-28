from __future__ import annotations
#FP: [V3|dom:C] | Predvolené systémové limity, verzie a kanonické relatívne cesty aplikácie bez I/O.

from typing import Final

SCHEMA_VERSION: Final[int] = 1
DEFAULT_PYTHON_VERSION: Final[str] = "3.14.3"
UTF8_ENCODING: Final[str] = "utf-8"

PROJECT_ACCENT_PALETTE: Final[tuple[str, ...]] = (
    "#1D94D2",
    "#2B62EA",
    "#592DEA",
    "#9E2EC4",
    "#C72C68",
    "#E53924",
    "#EC5E1A",
    "#F08A17",
    "#F4B41A",
    "#F5E227",
    "#B3CC33",
    "#5AA438",
)
DEFAULT_PROJECT_ACCENT: Final[str] = "#1D94D2"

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
ERRORS_LOG_PATH: Final[str] = ".codeup/errors.json"
AI_INTERACTION_LOG_PATH: Final[str] = ".codeup/ai_interaction.json"
AI_INTERACTION_MAX_RECORDS: Final[int] = 500
PROMPT_OUT_DIR: Final[str] = ".codeup/out"
PROMPT_FILE_PATH: Final[str] = ".codeup/prompt.txt"
PROJECT_INSTRUCTIONS_PATH: Final[str] = ".codeup/project_instructions.md"
PROJECT_DESIGN_INSTRUCTIONS_PATH: Final[str] = ".codeup/design_instructions.md"
GLOBAL_CODING_RULES_FILENAME: Final[str] = "global_coding_rules.md"
GLOBAL_DESIGN_RULES_FILENAME: Final[str] = "global_design_rules.md"
GLOBAL_CONFIG_FILENAME: Final[str] = "global_config.json"
APP_CONFIG_DIR_NAME: Final[str] = "CodeUp"
APP_CONFIG_FALLBACK_DIR_NAME: Final[str] = ".codeup_app"
DEFAULT_GLOBAL_BLACKLIST: Final[tuple[str, ...]] = (
    ".git/",
    ".venv/",
    "__pycache__/",
    "build/",
    ".dart_tool/",
    "android/.gradle/",
    "windows/flutter/ephemeral/",
    "ios/",
    "macos/",
    "linux/",
    "web/",
    "*.g.dart",
    "*.freezed.dart",
)
DEFAULT_GLOBAL_MANIFEST_EN: Final[str] = (
    "Maximize simplicity even for non-technical users. "
    "Use a 1-click workflow with minimum manual steps and clear Slovak UI feedback."
)
DEFAULT_UNIVERSAL_RULES_EN: Final[str] = (
    "Follow V3 layered architecture (gui -> workflows -> bg|svc|repo -> dom|util). "
    "Keep files <= 200 SLOC and functions <= 25 SLOC. "
    "Use typed frozen dataclasses, Result[T] for expected errors, atomic UTF-8 writes, "
    "and write deterministic unit tests."
)

DEFAULT_RULES_PATH: Final[str] = "rules/default_coding_rules.md"
OVERVIEW_DOC_PATH: Final[str] = "docs/OVERVIEW.md"
DEFAULT_GEMINI_URL: Final[str] = "https://gemini.google.com/app"
DEFAULT_AI_STUDIO_URL: Final[str] = "https://aistudio.google.com/"
DEFAULT_GEMINI_TITLE_MATCH: Final[str] = "Gemini"
DEFAULT_AI_STUDIO_TITLE_MATCH: Final[str] = "AI Studio"
DEFAULT_PASTE_DELAY_SEC: Final[float] = 4.0
DEFAULT_PASTE_DELAY_MS: Final[int] = 4000
DEFAULT_PASTE_TIMEOUT_SEC: Final[int] = 20
DEFAULT_MAX_ATTACHMENTS: Final[int] = 10
PROMPT_TARGET_TOKENS: Final[int] = 20000
PROMPT_HARD_MAX_TOKENS: Final[int] = 25000
PROMPT_BUNDLE_MAX_TOKENS: Final[int] = 150000
PROMPT_MAX_ATTACHMENTS: Final[int] = 10
BINARY_FILE_EXTENSIONS: Final[frozenset[str]] = frozenset({
    ".xlsb", ".xlsx", ".xls", ".xlsm", ".pdf", ".docx", ".doc",
    ".pptx", ".ppt", ".png", ".jpg", ".jpeg", ".webp", ".bmp",
    ".gif", ".ico", ".zip", ".tar", ".gz", ".7z", ".exe", ".dll",
    ".pyd", ".so", ".bin",
})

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
        "sys_block_protocol",
        "Non-JSON block protocol (~~~~, #@@, #!!#)",
        "Return the entire AI response inside one outer ~~~~ fence. Use only #@@ HEADER, #@@ REPLACE, #@@ SEARCH, #@@ WITH, #@@ WRITE, #@@ DELETE, #@@ END (with optional ::token delimiter when body contains protocol markers), followed by #!!# and a valid UTF-8 JSON delta with session, round, summary, and optional tasks, file_notes, lessons, questions, ideas, need_files, tests. Never emit raw JSON outside #!!#.",
    ),
    (
        "sys_budgets_and_limits",
        "Context budgets and attachment limits",
        "Estimate tokens as chars / 3.426. Keep each prompt part targeting 20k tokens (hard cap 25k), total bundle <= 150k, wip.txt <= 30k, and total attachments <= 10 (prompt files + screenshots + binary files). Binary and non-text files are listed in ATTACHED_BINARY_FILES and never inlined as text.",
    ),
    (
        "sys_wip_rules",
        "WIP engine and Test-Gated completion",
        "Valid task statuses are pending, in_progress, awaiting_test, test_failed, blocked, done. Only CodeUp sets done when tests ran and exited with code 0; without configured tests tasks stay awaiting_test. Track applied_rounds to prevent duplicate application across restarts. Limit need_files-only rounds to 2 consecutive rounds.",
    ),
    (
        "sys_stagnation_lock",
        "STAGNATION_LOCK enforcement",
        "After 2 rounds with code edits that neither close a task, split a task via parent, nor fix a test_failed task, STAGNATION_LOCK activates at the top of wip.txt. Complete or split priority task #1; unrelated refactoring and side tasks are forbidden while locked.",
    ),
    (
        "sys_path_and_test_safety",
        "Path, encoding, and test safety",
        "Never write or delete inside .git, .codeup, .venv, or venv. Reject symlinks (including parent components), .. escapes, absolute paths, and non-UTF-8 files without conversion. Never modify user test_command or lint_command. Propose tests only as relative paths under tests/ or test/ (::test_name allowed for Python only) without flags, spaces, or shell operators.",
    ),
    (
        "sys_language_rule",
        "Output and UI language rule",
        "System, global, and project AI instructions, manifests, and wip.txt section headers are in English. Write all replies, UI text, dialogs, tooltips, logs, comments, WIP content, and diagnostics in the language of the user task (default: Slovak).",
    ),
)
