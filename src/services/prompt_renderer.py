from __future__ import annotations
#FP: [V3|svc:C] | Deterministický renderer kompaktných AI promptov so všetkými povinnými sekciami bez I/O.
#FD: id=svc.prompt_renderer | trigger=build_prompt | input=PromptRenderInput | output=Result[str]
#FD: id=svc.prompt_renderer.rules | trigger=apply_placeholders | input=rules,python_version,stack | output=str

from collections.abc import Sequence
from dataclasses import dataclass

from src.domain.constants import (
    DEFAULT_PYTHON_VERSION,
    OVERVIEW_DOC_PATH,
    SYSTEM_LOCKED_INSTRUCTIONS,
)
from src.domain.enums import (
    ImprovementCategory,
    PatchAction,
    PlatformType,
    QuestionType,
    WipStatus,
)
from src.domain.models_patch import TestResult
from src.domain.models_project import ProjectProfile
from src.domain.models_wip import WipTask
from src.domain.result import Result
from src.services.wip_state_engine import is_high_priority
from src.utils.text_utils import format_section, sanitize_text
from src.utils.token_utils import truncate_head_tail

DEFAULT_TEST_OUTPUT_MAX_CHARS: int = 2400
PLACEHOLDER_PYTHON_VERSION: str = "{{python_version}}"
PLACEHOLDER_STACK: str = "{{stack}}"

_PATCH_ACTIONS_DOC: str = "|".join(a.value for a in PatchAction)
_WIP_STATUSES_DOC: str = "|".join(s.value for s in WipStatus)
_IMP_CATEGORIES_DOC: str = "|".join(c.value for c in ImprovementCategory)
_QUESTION_TYPES_DOC: str = "|".join(q.value for q in QuestionType)

DEFAULT_SYSTEM_CONTRACT: str = (
    "Vráť odpoveď výhradne ako platný UTF-8 JSON objekt bez markdown komentárov a koncových čiarok.\n"
    "Kanonická schéma JSON odpovede:\n"
    f"- `edits` (povinný list): zoznam operácií s kľúčmi `action` ({_PATCH_ACTIONS_DOC}), `rel_path`, `content` (pre write) alebo `search`/`replace` (pre replace)\n"
    f"- `wip_updates` (voliteľný list): položky s `task_id`, `title`, `status` ({_WIP_STATUSES_DOC}), `files`, `priority` (1=normálna, 2=vysoká)\n"
    "- `test_targets` (voliteľný list[str]): cielené testovacie súbory alebo príkazy na overenie zmien\n"
    "- `need_files` (voliteľný list[str]): nové nepriložené relatívne cesty súborov, ak chýba kontext\n"
    f"- `improvements` (voliteľný list): návrhy s `proposal_id`, `title`, `description`, `category` ({_IMP_CATEGORIES_DOC}), `files`\n"
    f"- `questionnaire` (voliteľný objekt|null): `questionnaire_id`, `title`, `questions` (`question_id`, `prompt`, `question_type`: {_QUESTION_TYPES_DOC}, `options`: [{{`option_id`, `label`, `description`}}], `required`)\n"
    "- `overview_tldr` (voliteľný str|null): stručné 2-3 vetové zhrnutie pre docs/OVERVIEW.md"
)

SYSTEM_UI_INSTRUCTIONS: str = (
    "Povinné UI pravidlá (read-only): vždy používaj rôznofarebné VS Code ikonky namiesto textových tlačidiel; "
    "switch ikonka vo vypnutom stave musí byť vždy sivá; všetky nastavenia musia byť centralizované v Nastaveniach."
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
    screenshot_paths: tuple[str, ...] = ()
    system_contract: str = DEFAULT_SYSTEM_CONTRACT
    system_instructions: str = ""
    global_instructions: str = ""
    project_instructions: str = ""
    design_instructions: str = ""
    runtime_errors_text: str = ""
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


def _wip_sort_key(task: WipTask) -> tuple[int, int, int, str]:
    failed_rank = 0 if task.status == WipStatus.TEST_FAILED else 1
    high_rank = 0 if is_high_priority(task) else 1
    return (failed_rank, high_rank, -task.priority, task.task_id)


def _format_wip_backlog(tasks: tuple[WipTask, ...]) -> str:
    if not tasks:
        return "Žiadne aktívne WIP úlohy."
    ordered = sorted(tasks, key=_wip_sort_key)
    lines: list[str] = []
    for task in ordered:
        is_high = is_high_priority(task) or task.status == WipStatus.TEST_FAILED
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


def _append_instruction_sections(sections: list[tuple[str, str]], data: PromptRenderInput) -> None:
    system_parts = [p for p in (SYSTEM_UI_INSTRUCTIONS, data.system_instructions.strip()) if p]
    sections.append(("Systémové inštrukcie (read-only)", "\n\n".join(system_parts)))
    if data.global_instructions.strip():
        sections.append(("Globálne inštrukcie", data.global_instructions))
    if data.project_instructions.strip():
        sections.append(("Projektové inštrukcie", data.project_instructions))
    if data.design_instructions.strip():
        sections.append(("Dizajnové inštrukcie", data.design_instructions))


def _build_sections(data: PromptRenderInput) -> list[tuple[str, str]]:
    python_version = _resolve_python_version(data)
    stack = _resolve_stack(data)
    rules_body = apply_rules_placeholders(data.coding_rules, python_version, stack)
    sections: list[tuple[str, str]] = [
        ("Systémový AI JSON kontrakt", data.system_contract),
        ("Coding Rules", rules_body),
    ]
    if data.runtime_errors_text.strip():
        sections.append(("PRIORITNÁ OPRAVA RUNTIME CHÝB (.codeup/errors.json)", data.runtime_errors_text.strip()))
    _append_instruction_sections(sections, data)
    overview_body = _format_overview_section(data)
    if overview_body is not None:
        title = f"Audit / Prehľad projektu ({OVERVIEW_DOC_PATH})" if data.audit_mode else f"Prehľad projektu ({OVERVIEW_DOC_PATH})"
        sections.append((title, overview_body))
    if data.map_text.strip():
        sections.append(("Mapa projektu (map.txt)", data.map_text))
    sections.append(("WIP backlog", _format_wip_backlog(data.wip_tasks)))
    sections.append(("Odpovede z dotazníka", _format_questionnaire(data.questionnaire_answers)))
    sections.append(("Posledný výsledok testov", _format_last_test_result(data.last_test_result, data.max_test_output_chars)))
    if data.screenshot_paths:
        shot_lines = "\n".join(f"- {sanitize_text(path)}" for path in data.screenshot_paths)
        sections.append(("Priložené screenshoty", shot_lines))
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


def build_fix_prompt_suggestion(
    wip_tasks: Sequence[WipTask] = (),
    last_test_result: TestResult | None = None,
) -> str:
    """Zostaví návrh Fix promptu na 1 klik zo zlyhaných testov a test_failed WIP úloh."""
    failed_tasks = [t for t in wip_tasks if t.status == WipStatus.TEST_FAILED]
    failed_tests = ()
    if last_test_result is not None and not last_test_result.passed:
        failed_tests = last_test_result.failed_tests
    if not failed_tasks and not failed_tests and (last_test_result is None or last_test_result.passed):
        return ""
    lines = ["Oprav zlyhané testy a nadväzujúce WIP úlohy:"]
    for task in failed_tasks:
        lines.append(f"- Úloha {task.task_id}: {sanitize_text(task.title)}")
        if task.files:
            lines.append(f"  Súbory: {', '.join(task.files)}")
    if last_test_result is not None and not last_test_result.passed:
        lines.append(f"- Zlyhaný príkaz: {sanitize_text(last_test_result.command)} (exit={last_test_result.exit_code})")
        err_text = sanitize_text(last_test_result.stderr or last_test_result.stdout)
        if err_text:
            lines.append(f"- Výpis chyby:\n{err_text[:1500]}")
    for test_name in failed_tests:
        lines.append(f"- Zlyhaný test: {sanitize_text(test_name)}")
    lines.append("Zachovaj všetky prechádzajúce testy a vráť cielenú opravu.")
    return "\n".join(lines)


INTRO_LINE_PROMPT1: str = (
    "Follow the system contract, read sections in strict order, "
    "and respond strictly using the ~~~~ block protocol."
)


@dataclass(frozen=True, slots=True)
class OrderedPromptSpec:
    # Vstup pre 7-krokové poradie promptu podľa plan.md kap. 5.6.
    global_manifest: str = ""
    global_sections: tuple[str, ...] = ()
    project_manifest: str = ""
    project_sections: tuple[str, ...] = ()
    wip_text: str = ""
    map_text: str = ""
    user_request: str = ""
    binary_files: tuple[str, ...] = ()
    screenshot_paths: tuple[str, ...] = ()


def format_system_contract_en() -> str:
    # Vráti Read-Only EN systémové inštrukcie z constants.py.
    lines = ["## SYSTEM_LOCKED_INSTRUCTIONS (EN)", INTRO_LINE_PROMPT1]
    for _item_id, title, body in SYSTEM_LOCKED_INSTRUCTIONS:
        lines.append(f"### {title}\n{body}")
    return "\n\n".join(lines)


def render_binary_files_section(paths: Sequence[str]) -> str:
    # Zoznam binárnych/netextových súborov mimo tela promptN.txt.
    cleaned = [sanitize_text(p) for p in paths if sanitize_text(p)]
    if not cleaned:
        return ""
    return f"ATTACHED_BINARY_FILES: {', '.join(cleaned)}"


def _join_non_empty(title: str, parts: Sequence[str]) -> str:
    items = [p.strip() for p in parts if p.strip()]
    if not items:
        return ""
    return f"## {title}\n\n" + "\n\n".join(items)


def render_ordered_prefix_sections(spec: OrderedPromptSpec) -> tuple[str, ...]:
    # Kroky 1-5: systém EN, globálny manifest, projektový manifest, wip.txt, map.txt.
    sections: list[str] = [format_system_contract_en()]
    global_block = _join_non_empty("GLOBAL_CONTEXT (EN)", (spec.global_manifest, *spec.global_sections))
    if global_block:
        sections.append(global_block)
    project_block = _join_non_empty("PROJECT_CONTEXT (EN)", (spec.project_manifest, *spec.project_sections))
    if project_block:
        sections.append(project_block)
    if spec.wip_text.strip():
        sections.append(f"## WIP_STATE\n\n{spec.wip_text.strip()}")
    if spec.map_text.strip():
        sections.append(f"## PROJECT_MAP\n\n{spec.map_text.strip()}")
    return tuple(sections)


def render_ordered_suffix_sections(spec: OrderedPromptSpec) -> tuple[str, ...]:
    # Krok 7 + voliteľné prílohy mimo textového tela súborov.
    sections: list[str] = []
    binary_line = render_binary_files_section(spec.binary_files)
    if binary_line:
        sections.append(binary_line)
    if spec.screenshot_paths:
        shots = ", ".join(sanitize_text(p) for p in spec.screenshot_paths if sanitize_text(p))
        if shots:
            sections.append(f"ATTACHED_SCREENSHOTS: {shots}")
    if spec.user_request.strip():
        sections.append(f"## USER_REQUEST\n\n{spec.user_request.strip()}")
    return tuple(sections)
