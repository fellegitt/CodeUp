from __future__ import annotations
#FP: [V3|test:C] | Unit testy pre deterministický 7-krokový renderer promptov a token splitter bez ZIP.

from src.domain.enums import WipTaskStatus
from src.domain.models_patch import TestResult
from src.domain.models_wip import WipEngineTask
from src.services.prompt_renderer import (
    INTRO_LINE_PROMPT1,
    OrderedPromptSpec,
    apply_rules_placeholders,
    build_fix_prompt_suggestion,
    format_system_contract_en,
    render_binary_files_section,
    render_ordered_prefix_sections,
    render_ordered_suffix_sections,
)
from src.services.prompt_splitter import (
    PromptSourceFile,
    format_part_filename,
    split_budgeted_prompt,
    split_file_by_lines,
    split_header_by_sections,
)


def test_ordered_renderer_sections_and_determinism() -> None:
    spec = OrderedPromptSpec(
        global_manifest="Globálne pravidlá EN.",
        global_sections=("Sekcia G1",),
        project_manifest="Projektový manifest.",
        project_sections=("Sekcia P1",),
        wip_text="## OPEN_TASKS\n- T1",
        map_text="root/\n src/\n  app.py",
        user_request="Implementuj novú funkciu.",
        binary_files=("assets/logo.png",),
        screenshot_paths=(".codeup/screenshots/shot.webp",),
    )
    prefix = render_ordered_prefix_sections(spec)
    suffix = render_ordered_suffix_sections(spec)
    assert prefix == render_ordered_prefix_sections(spec)
    assert suffix == render_ordered_suffix_sections(spec)

    full = "\n\n".join((*prefix, *suffix))
    assert INTRO_LINE_PROMPT1 in full
    assert "## SYSTEM_LOCKED_INSTRUCTIONS (EN)" in full
    assert "## GLOBAL_CONTEXT (EN)" in full
    assert "## PROJECT_CONTEXT (EN)" in full
    assert "## WIP_STATE" in full
    assert "## PROJECT_MAP" in full
    assert "ATTACHED_BINARY_FILES: assets/logo.png" in full
    assert "ATTACHED_SCREENSHOTS: .codeup/screenshots/shot.webp" in full
    assert "## USER_REQUEST" in full
    assert full.index("## SYSTEM_LOCKED_INSTRUCTIONS") < full.index("## GLOBAL_CONTEXT") < full.index("## PROJECT_CONTEXT")
    assert full.index("## WIP_STATE") < full.index("## PROJECT_MAP") < full.index("## USER_REQUEST")


def test_placeholders_and_binary_files_section() -> None:
    rendered = apply_rules_placeholders("Použi Python {{python_version}} pre {{stack}}.", "3.14.3", "Python")
    assert rendered == "Použi Python 3.14.3 pre Python."
    assert format_system_contract_en().startswith("## SYSTEM_LOCKED_INSTRUCTIONS (EN)")
    assert render_binary_files_section(()) == ""
    assert render_binary_files_section(("a.bin", "b.pdf")) == "ATTACHED_BINARY_FILES: a.bin, b.pdf"


def test_fix_prompt_suggestion() -> None:
    assert build_fix_prompt_suggestion((), TestResult(command="pytest", passed=True, exit_code=0)) == ""
    suggestion = build_fix_prompt_suggestion(
        (WipEngineTask(id="W1", title="Opraviť parser", status=WipTaskStatus.TEST_FAILED, files=("src/p.py",)),),
        TestResult(command="pytest -q", passed=False, exit_code=1, failed_tests=("tests/test_p.py::test_x",)),
    )
    assert "W1" in suggestion
    assert "src/p.py" in suggestion
    assert "tests/test_p.py::test_x" in suggestion


def test_split_budgeted_prompt_multi_part_and_validation() -> None:
    assert format_part_filename(1) == "prompt_01.txt"
    assert format_part_filename(10) == "prompt_10.txt"

    body = "\n".join(f"line_{i} = {i}" for i in range(1, 80))
    chunks = split_file_by_lines("src/big.py", body, max_tokens_per_part=60).unwrap()
    assert len(chunks) >= 2
    assert all("src/big.py" in header for header, _ in chunks)

    hdr_chunks = split_header_by_sections(("S1\n" + "a " * 60, "S2\n" + "b " * 60), max_tokens_per_part=40)
    assert len(hdr_chunks) >= 2

    bad_path = split_budgeted_prompt(
        header_sections=("Hlavička",),
        source_files=(PromptSourceFile("../tajne.py", "x = 1\n"),),
        target_tokens=100,
        hard_max_tokens=150,
        max_files=5,
    )
    assert bad_path.is_fail
    assert bad_path.error_code == "INVALID_FILE_PATH"


def test_split_budgeted_prompt_rejects_single_long_line_over_hard_max() -> None:
    long_line = "x" * 1000
    res = split_budgeted_prompt(
        header_sections=("Krátka hlavička",),
        source_files=(PromptSourceFile("src/long_line.py", long_line),),
        target_tokens=50,
        hard_max_tokens=80,
        max_files=5,
    )
    assert res.is_fail
    assert res.error_code == "PART_TOKEN_LIMIT_EXCEEDED"


def test_split_budgeted_prompt_rejects_long_header_line_over_hard_max() -> None:
    res = split_budgeted_prompt(
        header_sections=("h" * 1000,),
        source_files=(),
        target_tokens=50,
        hard_max_tokens=80,
        max_files=5,
    )
    assert res.is_fail
    assert res.error_code == "PART_TOKEN_LIMIT_EXCEEDED"


def test_split_budgeted_prompt_accepts_parts_within_hard_max() -> None:
    res = split_budgeted_prompt(
        header_sections=("Hlavička",),
        source_files=(PromptSourceFile("src/ok.py", "a = 1\nb = 2\n"),),
        suffix_sections=("Záver",),
        target_tokens=100,
        hard_max_tokens=150,
        max_files=5,
    )
    assert res.is_ok, res.error
    bundle = res.unwrap()
    assert all(part.token_count <= 150 for part in bundle.parts)
