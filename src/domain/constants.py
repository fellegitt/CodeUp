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
RULES_PATH: Final[str] = ".codeup/coding_rules.md"
HISTORY_DIR: Final[str] = ".codeup/history"
SCREENSHOTS_DIR: Final[str] = ".codeup/screenshots"
ALLOWED_SCREENSHOT_EXTS: Final[tuple[str, ...]] = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")
STATS_PATH: Final[str] = ".codeup/stats.json"
IMPROVEMENTS_PATH: Final[str] = ".codeup/improvements.json"

DEFAULT_RULES_PATH: Final[str] = "rules/default_coding_rules.md"
OVERVIEW_DOC_PATH: Final[str] = "docs/OVERVIEW.md"
DEFAULT_GEMINI_URL: Final[str] = "https://gemini.google.com/app"
DEFAULT_AI_STUDIO_URL: Final[str] = "https://aistudio.google.com/"
