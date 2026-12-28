from __future__ import annotations
#FP: [V3|test:C] | Unit testy pre context_budgeter, EN systémový kontrakt, delič dávok a //FP: mapper.

from pathlib import Path

from src.domain.constants import (
    DEFAULT_TOKEN_COEFFICIENT,
    SYSTEM_LOCKED_INSTRUCTIONS,
)
from src.services.context_budgeter import (
    AttachmentCandidate,
    BudgetLimits,
    ContextBudgetInput,
    build_budgeted_prompt,
    is_binary_attachment,
)
from src.services.project_mapper import scan_project_map
from src.services.prompt_splitter import split_file_by_lines, split_header_by_sections
from src.utils.token_utils import estimate_tokens


def test_en_system_locked_instructions_contract() -> None:
    joined = "\n".join(f"{title}: {body}" for _id, title, body in SYSTEM_LOCKED_INSTRUCTIONS)
    for marker in ("~~~~", "#@@", "#!!#", "STAGNATION_LOCK", "3.426", "ATTACHED_BINARY_FILES", "Slovak"):
        assert marker in joined


def test_token_coefficient_estimation() -> None:
    text = "a" * 3426
    assert DEFAULT_TOKEN_COEFFICIENT == 3.426
    assert estimate_tokens(text) == 1000


def test_split_header_by_sections() -> None:
    sections = ["## SEC_A\n" + ("a" * 400), "## SEC_B\n" + ("b" * 400), "## SEC_C\n" + ("c" * 400)]
    chunks = split_header_by_sections(sections, max_tokens_per_part=160)
    assert len(chunks) == 3
    assert "SEC_A" in chunks[0]
    assert "SEC_B" in chunks[1]
    assert "SEC_C" in chunks[2]


def test_split_file_by_lines_with_range_header_no_line_numbers() -> None:
    lines = [f"value_{i} = {i}" for i in range(1, 121)]
    content = "\n".join(lines)
    res = split_file_by_lines("src/large.py", content, max_tokens_per_part=120)
    assert res.is_ok
    blocks = res.unwrap()
    assert len(blocks) >= 2
    first_label, first_block = blocks[0]
    assert first_label.startswith("src/large.py:1-")
    assert "(riadky 1-" in first_block
    assert " z 120)" in first_block
    body_lines = first_block.splitlines()[1:]
    assert body_lines[0] == "value_1 = 1"


def test_strict_7_step_prompt_order() -> None:
    data = ContextBudgetInput(
        user_request="DO_TASK_NOW",
        global_manifest="GLOBAL_MAN_EN",
        project_manifest="PROJECT_MAN_EN",
        wip_text="WIP_BODY_SK",
        map_text="src/a.py | demo",
        manual_files=(AttachmentCandidate("src/manual.py", "M=1"),),
        wip_priority_files=(AttachmentCandidate("src/wip_prio.py", "W=1"),),
        need_files=(AttachmentCandidate("src/need.py", "N=1"),),
        other_files=(AttachmentCandidate("src/other.py", "O=1"),),
    )
    res = build_budgeted_prompt(data)
    assert res.is_ok
    bundle = res.unwrap()
    assert bundle.parts[0].filename == "prompt1.txt"
    text = "\n".join(part.content for part in bundle.parts)
    markers = [
        "SYSTEM_LOCKED_INSTRUCTIONS (EN)",
        "GLOBAL_MAN_EN",
        "PROJECT_MAN_EN",
        "WIP_BODY_SK",
        "src/a.py | demo",
        "src/manual.py",
        "src/wip_prio.py",
        "src/need.py",
        "src/other.py",
        "DO_TASK_NOW",
    ]
    positions = [text.index(m) for m in markers]
    assert positions == sorted(positions)


def test_binary_files_detection_and_exclusion() -> None:
    assert is_binary_attachment("data/report.xlsb")
    assert is_binary_attachment("docs/spec.pdf")
    assert is_binary_attachment("raw/blob.txt", b"abc\x00def")
    assert is_binary_attachment("raw/bad_utf8.txt", b"\xff\xfe\x80")
    data = ContextBudgetInput(
        user_request="Skontroluj prílohy",
        other_files=(
            AttachmentCandidate("data/report.xlsb", raw_bytes=b"binary"),
            AttachmentCandidate("docs/spec.pdf", raw_bytes=b"%PDF-1.7"),
            AttachmentCandidate("src/ok.py", content="X = 1"),
        ),
    )
    res = build_budgeted_prompt(data)
    assert res.is_ok
    bundle = res.unwrap()
    assert bundle.attached_binary_files == ("data/report.xlsb", "docs/spec.pdf")
    combined = "\n".join(p.content for p in bundle.parts)
    assert "ATTACHED_BINARY_FILES: data/report.xlsb, docs/spec.pdf" in combined
    assert "%PDF-1.7" not in combined
    assert "src/ok.py" in bundle.included_files


def test_limit_10_attachments_drops_optional_then_rejects() -> None:
    optional = tuple(
        AttachmentCandidate(f"src/f{i}.py", content="x" * 1000)
        for i in range(6)
    )
    data = ContextBudgetInput(
        user_request="Limit test",
        other_files=optional,
        screenshot_paths=("s1.webp", "s2.webp", "s3.webp", "s4.webp"),
        limits=BudgetLimits(target_tokens_per_part=450, hard_max_tokens_per_part=650, max_attachments=10),
    )
    res = build_budgeted_prompt(data)
    assert res.is_ok
    bundle = res.unwrap()
    assert bundle.total_attachments <= 10
    assert len(bundle.dropped_files) >= 1

    too_many_shots = tuple(f"shot_{i}.webp" for i in range(10))
    fail_res = build_budgeted_prompt(
        ContextBudgetInput(user_request="Veľa príloh", screenshot_paths=too_many_shots)
    )
    assert fail_res.is_fail
    assert fail_res.error_code == "MAX_ATTACHMENTS_EXCEEDED"
    assert "príloh" in (fail_res.error or "").lower()


def test_reject_when_mandatory_content_exceeds_budget() -> None:
    big_wip = "W" * 120000
    wip_res = build_budgeted_prompt(ContextBudgetInput(user_request="Test", wip_text=big_wip))
    assert wip_res.is_fail
    assert wip_res.error_code == "WIP_BUDGET_EXCEEDED"

    big_map = "M" * 40000
    res = build_budgeted_prompt(
        ContextBudgetInput(
            user_request="Test",
            map_text=big_map,
            limits=BudgetLimits(target_tokens_per_part=2000, hard_max_tokens_per_part=3000, bundle_max_tokens=2000),
        )
    )
    assert res.is_fail
    assert "povinný" in (res.error or "").lower()


def test_empty_wip_maintenance_round_selects_unmapped_or_stale() -> None:
    data = ContextBudgetInput(
        user_request="Údržba",
        map_text="src/mapped.py | clean\nsrc/old.py | STALE",
        maintenance_candidates=(
            AttachmentCandidate("src/mapped.py", "M=1"),
            AttachmentCandidate("src/unmapped.py", "U=1"),
            AttachmentCandidate("src/old.py", "S=1"),
        ),
        is_manual_round=True,
        wip_is_empty=True,
    )
    res = build_budgeted_prompt(data)
    assert res.is_ok
    bundle = res.unwrap()
    assert bundle.maintenance_files == ("src/unmapped.py", "src/old.py")
    assert "src/unmapped.py" in bundle.included_files
    assert "src/old.py" in bundle.included_files
    assert "src/mapped.py" not in bundle.included_files


def test_project_mapper_double_slash_fp_in_dart(tmp_path: Path) -> None:
    dart_file = tmp_path / "lib" / "main.dart"
    dart_file.parent.mkdir(parents=True)
    dart_file.write_text(
        "//FP: [V3|ui:C] | Hlavná obrazovka Flutter aplikácie.\n"
        "class HomeScreen {}\n"
        "void runHome() {}\n",
        encoding="utf-8",
    )
    res = scan_project_map(tmp_path)
    assert res.is_ok
    snapshot = res.unwrap()
    entry = snapshot.entries[0]
    assert entry.rel_path == "lib/main.dart"
    assert entry.fp_header == "[V3|ui:C] | Hlavná obrazovka Flutter aplikácie."
    assert "class HomeScreen" in entry.symbols
    assert "fun runHome" in entry.symbols
