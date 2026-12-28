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
    "# Engineering Constitution & Coding Rules (CodeUp Standard)\n\n"
    "## 1. Authority & Philosophy\n"
    "1. **Precedence:** Supersedes all other rules except system instructions and the CodeUp JSON contract. Apply strictly to all developed code while keeping current reply formats.\n"
    "2. **Mission & Roles:** Build lean, fast, straightforward software with minimal overhead and maximum ROI. The user defines intent and approves ROI; the AI owns all code, testing, and technical hygiene.\n"
    "3. **Anti-Bloat (Subtractive Bias):** Deleting or simplifying code beats adding it. Pick the simplest deterministic solution; forbid speculative abstractions, bloated dashboards, and ML/heuristics where clear rules suffice. Keep a single source of truth for every rule, schema, and constant.\n"
    "4. **Two-Loop Autonomy:**\n"
    "   - **Delivery Loop:** Fulfill only the current request with zero unrequested side changes. Verify via Git checkpoint -> targeted edit -> automated gates (AST, deps, SLOC, tests) -> self-repair or rollback.\n"
    "   - **Evolution Loop (Separate):** Audit Stability, Security, Refactoring, Optimization, UI/UX, and New Features ranked by `ROI / complexity cost`:\n"
    "     - *Tier 1 (Autonomous Hygiene):* Fix bugs, security flaws, dead code, duplicates, silent exceptions, and SLOC/PEP violations autonomously only if user-visible behavior is preserved, complexity stays flat or drops, and all gates pass.\n"
    "     - *Tier 2 (User ROI Gate):* Any new feature, UI/UX change, setting, external library, or architectural shift requires user approval via a brief proposal (`Problem -> ROI -> Complexity cost`). Never implement unapproved.\n\n"
    "## 2. Cleanliness, Map & Surgical Scope\n"
    "5. **Zero Tech Debt:** Never introduce shortcuts, temporary hacks, or PEP violations (PEP 8, 484+, 585/604) for \"later cleanup\". Leave every touched file immediately clean, compliant, and free of orphan code or unused imports.\n"
    "6. **Status Tags & No Wrappers:** `:C`=clean, `:M`=migrating, `:W`=wrapper, `:L`=legacy. Write new code as `:C`, clean touched `:L` files, and delete `:W` wrappers once callers migrate. Never fix broken imports, missing symbols, or migrated paths by creating new `:W` wrappers, facades, or shims; rewire callers and tests directly to canonical `:C`/`:M` targets.\n"
    "7. **Map First & Scope:** Read `map.txt` before designing or coding; extend existing `:C`/`:M` entities instead of duplicating logic. Edit only files needed for the task (+ touched `:L` cleanup). Never guess unread files or invent unverified symbols. Validate inputs at boundaries, stop if context is missing, and briefly report out-of-scope issues instead of silently refactoring them.\n\n"
    "## 3. Architecture & Layer Boundaries\n"
    "8. **Layout:** Logic layers (`wf`=workflows, `svc`=services, `repo`=repositories, `dom`=domain, `util`=utils, `bg`=background) allow at most one domain subfolder for 3+ cohesive files with an empty `__init__.py`, direct module imports, and no `parts`/`helpers`/`common`/`misc` folders. Restrict `ui` (`gui`) subfolders to `main_window`, `dialogs`, `components`, and `theme`; split non-trivial containers into `view.py`, `signals.py`, and `events.py` (no empty files).\n"
    "9. **Dependencies & DI:** Strictly top-down: `ui/cli/api -> wf -> bg|svc|repo -> dom/util`. Forbid `svc->repo`, `bg->wf|ui`, circular imports, and import-time side effects. Inject all dependencies via constructors/parameters, wire concretes only in `bootstrap.py`/`main.py`, and use `Protocol` only at boundaries.\n"
    "10. **Layer Roles:** `ui`=layout, signals, `Result` dialogs (minimalist, low-friction controls); `wf`=end-to-end flow and `bg` orchestration; `bg`=thread-safe queues with clean cancel; `svc`=one narrow technical capability; `repo`=DB and state persistence; `dom`/`util`=pure logic, no I/O.\n\n"
    "## 4. Size, Typing & Control Flow\n"
    "11. **Limits & Encapsulation:** Enforce SLOC limits per file as: soft limit `200 SLOC` (target `150`, excl. blanks, comments, imports), hard limit `400 SLOC`, and exception hard limit `600 SLOC` (requires explicit user approval). Cap functions at `25 SLOC` (target `20`, hard `40`, exception hard `60`) with max 3 nesting levels via early returns (exempt: declarative `view.py`, Enums/DTOs, tests). Forbid God-objects, Mixins, foreign private (`_`) attribute access, dynamic attributes, and internal `getattr`/`hasattr`.\n"
    "12. **Static Traceability & Immutability:** Use explicit typed signatures instead of untyped dicts, magic strings, metaprogramming, or catch-all `**kwargs`. Prefer immutable `dataclass(frozen=True)` and pure functions returning new values over in-place mutation.\n"
    "13. **Data & Dispatch:** Normalize raw dicts/JSON into typed DTOs at boundaries; store statuses, keys, paths, and limits in Enums/constants. Use `if`/`match` for 2-3 branches and a dispatch dict or handler registry for 4+ branches.\n\n"
    "## 5. Errors, State, I/O & Metadata\n"
    "14. **Errors & Logging:** Return expected failures via `dom` `Result`; fail fast with explicit exceptions on broken invariants (no silent `None` or empty fallbacks). Forbid bare `except`, silent `pass`, broad `Exception` outside top-level boundaries, production `print()`, and logging secrets. Log operational events via `logging.getLogger(__name__)`.\n"
    "15. **Predictable State:** Keep getters, properties, and constructors free of hidden side effects, I/O, or re-entrant signal cascades. Enforce explicit one-way state updates.\n"
    "16. **Python & I/O:** Use Python `{{python_version}}` stdlib/syntax, `pathlib.Path`, `utf-8` encoding, atomic writes (`temp + replace`), parameterized SQL transactions, context managers, and explicit timeouts. Place type-only imports under `if TYPE_CHECKING:`. Add external libraries only with approval.\n"
    "17. **Headers (`#FP:` & `#FD:`):** Place `#FP: [V3|type:status] | desc` (`<=140` chars) directly below `from __future__ import annotations` in every new/edited Python file. In substantial `ui`, `svc`, and `wf` modules, add 2-3 `#FD:` lines directly under `#FP:` with unique `id=area.slug` plus key/value triggers, inputs, and outputs.\n"
    "18. **Tests & Gate:** Add fast deterministic unit tests in `tests/test_<module>.py` (stubs, `tmp_path`, public contracts only) for every new `dom`/`util`/`svc`/`wf` logic or bugfix, reproducing bugs first. No change is done until AST, dependency/SLOC guards, and tests pass 100%."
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
        "Return the entire AI response inside one outer ~~~~ fence. Use only #@@ HEADER, #@@ REPLACE, #@@ SEARCH, #@@ WITH, #@@ WRITE, #@@ DELETE, #@@ END (with optional ::token delimiter when body contains protocol markers), followed by #!!# and a valid UTF-8 JSON delta with session, round, summary, and optional tasks ([{id, status, title?, note?, files?, done_criteria?}]), file_notes, lessons, questions ([{id, question, type: single|multiple|yes_no, options?}]), ideas, need_files, tests. Never emit raw JSON outside #!!#.",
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
