from __future__ import annotations
#FP: [V3|svc:C] | Deterministické generovanie živej dokumentácie docs/OVERVIEW.md z detekcie a mapy projektu.
#FD: id=svc.overview_generator | layer=svc | role=generátor markdown prehľadu projektu
#FD: triggers=generate_overview_markdown,extract_existing_tldr
#FD: inputs=project_name,detected,entries,overview_tldr,existing_markdown | outputs=Result[str],str

import re
from collections import defaultdict
from collections.abc import Sequence

from src.domain.result import Result
from src.services.project_detector import DetectedProject
from src.services.project_mapper import FileMapEntry
from src.utils.text_utils import format_sections, normalize_newlines, sanitize_text

_TLDR_SECTION_RE = re.compile(
    r"^##\s+TL;DR\s*\n(.*?)(?=^##\s+|\Z)",
    re.MULTILINE | re.DOTALL,
)


def extract_existing_tldr(markdown: str) -> str:
    """Extrahuje existujúci obsah sekcie TL;DR z pôvodného OVERVIEW.md."""
    normalized = normalize_newlines(markdown)
    match = _TLDR_SECTION_RE.search(normalized)
    if not match:
        return ""
    return sanitize_text(match.group(1))


def _default_tldr(
    project_name: str,
    detected: DetectedProject,
    entries: Sequence[FileMapEntry],
) -> str:
    stack_text = ", ".join(detected.tech_stack) if detected.tech_stack else detected.platform.value
    deps_count = len(detected.dependencies)
    module_count = len(entries)
    return (
        f"Projekt {project_name} cieli na platformu {detected.platform.value} s technologickým základom {stack_text}. "
        f"Aktuálne obsahuje {module_count} mapovaných zdrojových modulov a {deps_count} detekovaných závislostí. "
        "Dokumentácia je generovaná deterministicky priamo z metadát projektu a inkrementálnej mapy kódu."
    )


def _resolve_tldr(
    project_name: str,
    detected: DetectedProject,
    entries: Sequence[FileMapEntry],
    overview_tldr: str | None,
    existing_markdown: str | None,
) -> str:
    if overview_tldr is not None:
        cleaned_ai = sanitize_text(overview_tldr)
        if cleaned_ai:
            return cleaned_ai
    if existing_markdown is not None:
        preserved = extract_existing_tldr(existing_markdown)
        if preserved:
            return preserved
    return _default_tldr(project_name, detected, entries)


def _format_tech_stack(detected: DetectedProject) -> str:
    lines = [
        f"- Platforma: `{detected.platform.value}`",
        f"- Tech stack: {', '.join(detected.tech_stack) if detected.tech_stack else 'nezistený'}",
    ]
    if detected.commands.test_command:
        lines.append(f"- Test príkaz: `{' '.join(detected.commands.test_command)}`")
    if detected.commands.lint_command:
        lines.append(f"- Lint príkaz: `{' '.join(detected.commands.lint_command)}`")
    if detected.manifest_files:
        lines.append(f"- Manifesty: {', '.join(f'`{m}`' for m in detected.manifest_files)}")
    if detected.dependencies:
        lines.append("- Knižnice a závislosti:")
        lines.extend(f"  - `{dep}`" for dep in sorted(set(detected.dependencies)))
    else:
        lines.append("- Knižnice a závislosti: žiadne detekované")
    return "\n".join(lines)


def _layer_key(rel_path: str) -> str:
    parts = rel_path.split("/")
    if len(parts) >= 3 and parts[0] == "src":
        return f"{parts[0]}/{parts[1]}"
    if len(parts) >= 2:
        return parts[0]
    return "root"


def _format_layer_architecture(entries: Sequence[FileMapEntry]) -> str:
    if not entries:
        return "Projekt zatiaľ neobsahuje žiadne mapované zdrojové moduly."
    grouped: dict[str, list[FileMapEntry]] = defaultdict(list)
    for entry in entries:
        grouped[_layer_key(entry.rel_path)].append(entry)
    lines: list[str] = []
    for layer in sorted(grouped):
        layer_entries = sorted(grouped[layer], key=lambda item: item.rel_path)
        lines.append(f"- `{layer}/`: {len(layer_entries)} modulov")
    return "\n".join(lines)


def _format_module_overview(entries: Sequence[FileMapEntry]) -> str:
    if not entries:
        return "Žiadne moduly na zobrazenie."
    lines: list[str] = []
    for entry in sorted(entries, key=lambda item: item.rel_path):
        desc = entry.fp_header if entry.fp_header else "bez #FP: popisu"
        line = f"- `{entry.rel_path}` — {desc}"
        if entry.symbols:
            line += f" (symboly: {', '.join(entry.symbols)})"
        lines.append(line)
    return "\n".join(lines)


def generate_overview_markdown(
    project_name: str,
    detected: DetectedProject,
    entries: Sequence[FileMapEntry],
    overview_tldr: str | None = None,
    existing_markdown: str | None = None,
) -> Result[str]:
    """Vygeneruje čistý a deterministický markdown obsah docs/OVERVIEW.md."""
    clean_name = sanitize_text(project_name)
    if not clean_name:
        return Result.fail(
            error="Názov projektu pre OVERVIEW.md nesmie byť prázdny.",
            error_code="INVALID_PROJECT_NAME",
        )
    sections = (
        ("TL;DR", _resolve_tldr(clean_name, detected, entries, overview_tldr, existing_markdown)),
        ("Tech Stack a knižnice", _format_tech_stack(detected)),
        ("Architektúra vrstiev", _format_layer_architecture(entries)),
        ("Prehľad modulov", _format_module_overview(entries)),
    )
    rendered = f"# {clean_name} - Prehľad projektu\n\n{format_sections(sections, level=2)}\n"
    return Result.ok(rendered)
