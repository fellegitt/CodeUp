from __future__ import annotations
#FP: [V3|svc:C] | Deterministický renderer 7-krokových AI promptov (blokový protokol) a opravných promptov bez I/O.
#FD: id=svc.prompt_renderer | triggers=render_ordered_prefix_sections,render_ordered_suffix_sections,build_fix_prompt_suggestion | inputs=OrderedPromptSpec,WipEngineTask | outputs=tuple,str

from collections.abc import Sequence
from dataclasses import dataclass

from src.domain.constants import SYSTEM_LOCKED_INSTRUCTIONS
from src.domain.enums import WipTaskStatus
from src.domain.models_patch import TestResult
from src.domain.models_wip import WipEngineTask
from src.utils.text_utils import sanitize_text

PLACEHOLDER_PYTHON_VERSION: str = "{{python_version}}"
PLACEHOLDER_STACK: str = "{{stack}}"
INTRO_LINE_PROMPT1: str = (
    "Follow the system contract, read sections in strict order, "
    "and respond strictly using the ~~~~ block protocol."
)


@dataclass(frozen=True, slots=True)
class OrderedPromptSpec:
    """Vstup pre 7-krokové poradie promptu."""

    global_manifest: str = ""
    global_sections: tuple[str, ...] = ()
    project_manifest: str = ""
    project_sections: tuple[str, ...] = ()
    wip_text: str = ""
    map_text: str = ""
    user_request: str = ""
    binary_files: tuple[str, ...] = ()
    screenshot_paths: tuple[str, ...] = ()


def apply_rules_placeholders(rules_text: str, python_version: str, stack: str) -> str:
    """Dosadí verziu Pythonu a technologický stack do šablóny Coding Rules."""
    return rules_text.replace(PLACEHOLDER_PYTHON_VERSION, python_version.strip()).replace(
        PLACEHOLDER_STACK, stack.strip()
    )


def format_system_contract_en() -> str:
    """Vráti Read-Only EN systémové inštrukcie z constants.py."""
    lines = ["## SYSTEM_LOCKED_INSTRUCTIONS (EN)", INTRO_LINE_PROMPT1]
    lines.extend(f"### {title}\n{body}" for _item_id, title, body in SYSTEM_LOCKED_INSTRUCTIONS)
    return "\n\n".join(lines)


def render_binary_files_section(paths: Sequence[str]) -> str:
    """Zoznam binárnych/netextových súborov mimo tela promptN.txt."""
    cleaned = [sanitize_text(p) for p in paths if sanitize_text(p)]
    return f"ATTACHED_BINARY_FILES: {', '.join(cleaned)}" if cleaned else ""


def _join_non_empty(title: str, parts: Sequence[str]) -> str:
    items = [p.strip() for p in parts if p.strip()]
    return f"## {title}\n\n" + "\n\n".join(items) if items else ""


def render_ordered_prefix_sections(spec: OrderedPromptSpec) -> tuple[str, ...]:
    """Kroky 1-5: systém EN, globálny manifest, projektový manifest, wip.txt, map.txt."""
    sections = [format_system_contract_en()]
    for block in (
        _join_non_empty("GLOBAL_CONTEXT (EN)", (spec.global_manifest, *spec.global_sections)),
        _join_non_empty("PROJECT_CONTEXT (EN)", (spec.project_manifest, *spec.project_sections)),
        f"## WIP_STATE\n\n{spec.wip_text.strip()}" if spec.wip_text.strip() else "",
        f"## PROJECT_MAP\n\n{spec.map_text.strip()}" if spec.map_text.strip() else "",
    ):
        if block:
            sections.append(block)
    return tuple(sections)


def render_ordered_suffix_sections(spec: OrderedPromptSpec) -> tuple[str, ...]:
    """Krok 7 + voliteľné prílohy mimo textového tela súborov."""
    sections: list[str] = []
    binary_line = render_binary_files_section(spec.binary_files)
    if binary_line:
        sections.append(binary_line)
    shots = [sanitize_text(p) for p in spec.screenshot_paths if sanitize_text(p)]
    if shots:
        sections.append(f"ATTACHED_SCREENSHOTS: {', '.join(shots)}")
    if spec.user_request.strip():
        sections.append(f"## USER_REQUEST\n\n{spec.user_request.strip()}")
    return tuple(sections)


def build_fix_prompt_suggestion(
    wip_tasks: Sequence[WipEngineTask] = (),
    last_test_result: TestResult | None = None,
) -> str:
    """Zostaví návrh Fix promptu na 1 klik zo zlyhaných testov a test_failed WIP úloh."""
    failed_tasks = [t for t in wip_tasks if t.status == WipTaskStatus.TEST_FAILED]
    failed_tests = last_test_result.failed_tests if (last_test_result and not last_test_result.passed) else ()
    if not failed_tasks and not failed_tests and (last_test_result is None or last_test_result.passed):
        return ""
    lines = ["Oprav zlyhané testy a nadväzujúce WIP úlohy:"]
    for task in failed_tasks:
        lines.append(f"- Úloha {task.id}: {sanitize_text(task.title)}")
        if task.files:
            lines.append(f"  Súbory: {', '.join(task.files)}")
    if last_test_result is not None and not last_test_result.passed:
        lines.append(f"- Zlyhaný príkaz: {sanitize_text(last_test_result.command)} (exit={last_test_result.exit_code})")
        err_text = sanitize_text(last_test_result.stderr or last_test_result.stdout)
        if err_text:
            lines.append(f"- Výpis chyby:\n{err_text[:1500]}")
    lines.extend(f"- Zlyhaný test: {sanitize_text(name)}" for name in failed_tests)
    lines.append("Zachovaj všetky prechádzajúce testy a vráť cielenú opravu.")
    return "\n".join(lines)
