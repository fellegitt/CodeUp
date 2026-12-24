from __future__ import annotations
#FP: [V3|svc:C] | Deterministický renderer kompaktných AI promptov so všetkými povinnými sekciami bez I/O.
#FD: id=svc.prompt_renderer | trigger=build_prompt | input=PromptRenderInput | output=Result[str]
#FD: id=svc.prompt_renderer.rules | trigger=apply_placeholders | input=rules,python_version,stack | output=str

from dataclasses import dataclass

from src.domain.constants import DEFAULT_PYTHON_VERSION, OVERVIEW_DOC_PATH
from src.domain.enums import PlatformType, WipStatus
from src.domain.models_patch import TestResult
from src.domain.models_project import ProjectProfile
from src.domain.models_wip import WipTask
from src.domain.result import Result
from src.utils.text_utils import format_section, sanitize_text
from src.utils.token_utils import truncate_head_tail

DEFAULT_TEST_OUTPUT_MAX_CHARS: int = 2400
PLACEHOLDER_PYTHON_VERSION: str = "{{python_version}}"
PLACEHOLDER_STACK: str = "{{stack}}"

DEFAULT_SYSTEM_CONTRACT: str = (
    "Vráť odpoveď výhradne ako platný UTF-8 JSON objekt bez markdown komentárov a koncových čiarok.\n"
    "Povinné polia odpovede:\n"
    "- `plan_id` (str): identifikátor plánu\n"
    "- `summary` (str): stručný súhrn vykonaných zmien\n"
    "- `operations` (list): zoznam operácií s kľúčmi `action`, `rel_path`, `content` alebo `search`/`replace`\n"
    "- `verify_commands` (list[str]): cielené príkazy na overenie zmien\n"
    "- `improvements` (list): voliteľné návrhy na zlepšenie\n"
    "- `required_files` (list[str]): nové nepriložené súbory, ak kontext chýba"
)

_PLATFORM_STACK_LABELS: dict[PlatformType, str] = {
    PlatformType.PYTHON: "Python",
    PlatformType.ANDROID_GRADLE: "Android / Gradle",
    PlatformType.FLUTTER: "Flutter",
    PlatformType.GENERIC: "Generic",
}


@dataclass(frozen=True, slots=True)
class QuestionnaireAnswer:
    """Jedna odpoveď z dotazníka vrátane voliteľného vlastného komentára."""

    question_id: str
    prompt: str
    selected_options: tuple[str, ...] = ()
    comment: str = ""

    def __post_init__(self) -> None:
        if not self.question_id.strip():
            raise ValueError("question_id odpovede nesmie byť prázdny.")
        if not self.prompt.strip():
            raise ValueError("prompt otázky nesmie byť prázdny.")


@dataclass(frozen=True, slots=True)
class PromptRenderInput:
    """Vstupné dáta pre deterministické vyrenderovanie hlavičky promptu."""

    user_prompt: str
    coding_rules: str
    project_profile: ProjectProfile | None = None
    python_version: str = DEFAULT_PYTHON_VERSION
    stack: str = ""
    overview_markdown: str = ""
    include_overview: bool = True
    audit_mode: bool = False
    map_text: str = ""
    wip_tasks: tuple[WipTask, ...] = ()
    questionnaire_answers: tuple[QuestionnaireAnswer, ...] = ()
    last_test_result: TestResult | None = None
    system_contract: str = DEFAULT_SYSTEM_CONTRACT
    max_test_output_chars: int = DEFAULT_TEST_OUTPUT_MAX_CHARS


def apply_rules_placeholders(rules_text: str, python_version: str, stack: str) -> str:
    """Dosadí verziu Pythonu a technologický stack do šablóny Coding Rules."""
    resolved = rules_text.replace(PLACEHOLDER_PYTHON_VERSION, python_version.strip())
    return resolved.replace(PLACEHOLDER_STACK, stack.strip())


def _resolve_python_version(data: PromptRenderInput) -> str:
    if data.project_profile is not None and data.python_version == DEFAULT_PYTHON_VERSION:
        return data.project_profile.python_version
    return data.python_version.strip() or DEFAULT_PYTHON_VERSION


def _resolve_stack(data: PromptRenderInput) -> str:
    if data.stack.strip():
        return data.stack.strip()
    if data.project_profile is not None:
        return _PLATFORM_STACK_LABELS[data.project_profile.platform]
    return _PLATFORM_STACK_LABELS[PlatformType.PYTHON]


def _format_wip_backlog(tasks: tuple[WipTask, ...]) -> str:
    if not tasks:
        return "Žiadne aktívne WIP úlohy."
    ordered = sorted(tasks, key=lambda item: (item.priority, item.task_id))
    lines: list[str] = []
    for task in ordered:
        is_high = task.priority == 1 or task.status == WipStatus.TEST_FAILED
        marker = "[!]" if is_high else "[ ]"
        lines.append(f"- {marker} {task.task_id} (P{task.priority}, {task.status.value}): {sanitize_text(task.title)}")
        if task.files:
            lines.append(f"  Súbory: {', '.join(task.files)}")
        if task.last_error.strip():
            lines.append(f"  Posledná chyba: {sanitize_text(task.last_error)}")
    return "\n".join(lines)


def _format_questionnaire(answers: tuple[QuestionnaireAnswer, ...]) -> str:
    if not answers:
        return "Žiadne odpovede z dotazníka."
    lines: list[str] = []
    for answer in answers:
        selected = ", ".join(answer.selected_options) if answer.selected_options else "(bez výberu)"
        lines.append(f"- [{answer.question_id}] {sanitize_text(answer.prompt)} -> {sanitize_text(selected)}")
        if answer.comment.strip():
            lines.append(f"  Komentár: {sanitize_text(answer.comment)}")
    return "\n".join(lines)


def _format_last_test_result(result: TestResult | None, max_chars: int) -> str:
    if result is None:
        return "Žiadny predchádzajúci výsledok lokálnych testov."
    status_label = "PASS" if result.passed else "FAIL"
    lines = [
        f"Príkaz: {sanitize_text(result.command)}",
        f"Stav: {status_label} (exit_code={result.exit_code}, trvanie={result.duration_sec:.2f}s)",
    ]
    if result.failed_tests:
        lines.append(f"Zlyhané testy: {', '.join(result.failed_tests)}")
    combined_parts = [part for part in (result.stdout.strip(), result.stderr.strip()) if part]
    if combined_parts:
        compact = truncate_head_tail(sanitize_text("\n".join(combined_parts)), max_chars=max_chars)
        lines.append("Výstup:")
        lines.append(compact)
    return "\n".join(lines)


def _format_overview_section(data: PromptRenderInput) -> str | None:
    clean_overview = sanitize_text(data.overview_markdown)
    if clean_overview and (data.include_overview or data.audit_mode):
        return clean_overview
    if data.audit_mode:
        return f"Režim auditu: súbor {OVERVIEW_DOC_PATH} nebol poskytnutý."
    return None


def _build_sections(data: PromptRenderInput) -> list[tuple[str, str]]:
    python_version = _resolve_python_version(data)
    stack = _resolve_stack(data)
    rules_body = apply_rules_placeholders(data.coding_rules, python_version, stack)
    sections: list[tuple[str, str]] = [
        ("Systémový AI JSON kontrakt", data.system_contract),
        ("Coding Rules", rules_body),
    ]
    overview_body = _format_overview_section(data)
    if overview_body is not None:
        title = f"Audit / Prehľad projektu ({OVERVIEW_DOC_PATH})" if data.audit_mode else f"Prehľad projektu ({OVERVIEW_DOC_PATH})"
        sections.append((title, overview_body))
    if data.map_text.strip():
        sections.append(("Mapa projektu (map.txt)", data.map_text))
    sections.append(("WIP backlog", _format_wip_backlog(data.wip_tasks)))
    sections.append(("Odpovede z dotazníka", _format_questionnaire(data.questionnaire_answers)))
    sections.append(("Posledný výsledok testov", _format_last_test_result(data.last_test_result, data.max_test_output_chars)))
    sections.append(("Používateľský prompt", data.user_prompt))
    return sections


def render_prompt(data: PromptRenderInput) -> Result[str]:
    """Deterministicky vyrenderuje kompaktný prompt so všetkými povinnými sekciami."""
    if not sanitize_text(data.user_prompt):
        return Result.fail("Používateľský prompt nesmie byť prázdny.", error_code="EMPTY_USER_PROMPT")
    if data.max_test_output_chars < 0:
        return Result.fail("Limit max_test_output_chars nesmie byť záporný.", error_code="INVALID_TEST_OUTPUT_LIMIT")
    if not sanitize_text(data.system_contract):
        return Result.fail("Systémový AI JSON kontrakt nesmie byť prázdny.", error_code="EMPTY_SYSTEM_CONTRACT")
    rendered = [format_section(title, body, level=2) for title, body in _build_sections(data)]
    return Result.ok("\n\n".join(rendered))
