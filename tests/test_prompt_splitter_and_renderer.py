from __future__ import annotations
#FP: [V3|test:C] | Unit testy pre deterministický renderer promptov a token splitter bez ZIP.

from src.domain.constants import MAX_FILES, MAX_TOKENS_PER_FILE, OVERVIEW_DOC_PATH
from src.domain.enums import PlatformType, WipStatus
from src.domain.models_patch import TestResult
from src.domain.models_project import ProjectProfile
from src.domain.models_wip import WipTask
from src.services.prompt_renderer import (
    DEFAULT_SYSTEM_CONTRACT,
    SYSTEM_UI_INSTRUCTIONS,
    PromptRenderInput,
    QuestionnaireAnswer,
    build_fix_prompt_suggestion,
    render_prompt,
)
from src.services.prompt_splitter import (
    PromptSourceFile,
    estimate_pack_budget,
    split_budgeted_prompt,
    split_prompt_context,
)
from src.utils.token_utils import DEFAULT_CHARS_PER_TOKEN, estimate_tokens


def _make_sample_render_input(*, audit_mode: bool = False, overview_markdown: str = "") -> PromptRenderInput:
    profile = ProjectProfile(
        name="CodeUp",
        root_path="D:/Dev/CodeUp",
        platform=PlatformType.PYTHON,
        python_version="3.14.3",
    )
    wip_tasks = (
        WipTask(
            task_id="WIP-01",
            title="Opraviť validáciu cesty",
            status=WipStatus.TEST_FAILED,
            files=("src/utils/path_utils.py",),
            priority=1,
            last_error="AssertionError pri '..'",
        ),
        WipTask(
            task_id="WIP-02",
            title="Doplniť tooltipy",
            status=WipStatus.TODO,
            priority=1,
        ),
    )
    answers = (
        QuestionnaireAnswer(
            question_id="Q1",
            prompt="Preferovaný štýl chýb?",
            selected_options=("Doménový Result",),
            comment="Vždy v slovenčine bez emoji.",
        ),
    )
    test_result = TestResult(
        command="pytest tests/test_utils.py -q",
        passed=False,
        exit_code=1,
        duration_sec=1.25,
        stdout="FAILED tests/test_utils.py::test_path",
        stderr="AssertionError",
        failed_tests=("tests/test_utils.py::test_path",),
    )
    return PromptRenderInput(
        user_prompt="Implementuj renderer a splitter promptov.",
        coding_rules="Použi Python {{python_version}} pre stack {{stack}}.",
        project_profile=profile,
        overview_markdown=overview_markdown,
        include_overview=True,
        audit_mode=audit_mode,
        map_text="root/\n src/\n  domain/",
        wip_tasks=wip_tasks,
        questionnaire_answers=answers,
        last_test_result=test_result,
    )


def _make_text_for_tokens(target_tokens: int) -> str:
    target_chars = int(target_tokens * DEFAULT_CHARS_PER_TOKEN) - 20
    return "x" * max(1, target_chars)


def test_renderer_includes_all_required_sections() -> None:
    render_res = render_prompt(_make_sample_render_input(overview_markdown="# Prehľad\nArchitektúra V3"))
    assert render_res.is_ok
    text = render_res.unwrap()
    assert "## Systémový AI JSON kontrakt" in text
    assert "## Coding Rules" in text
    assert "## Systémové inštrukcie (read-only)" in text
    assert SYSTEM_UI_INSTRUCTIONS in text
    assert "Použi Python 3.14.3 pre stack Python." in text
    assert OVERVIEW_DOC_PATH in text
    assert "Architektúra V3" in text
    assert "## Mapa projektu (map.txt)" in text
    assert "- [!] WIP-01" in text
    assert "- [ ] WIP-02" in text
    assert "Doménový Result" in text
    assert "Komentár: Vždy v slovenčine bez emoji." in text
    assert "pytest tests/test_utils.py -q" in text
    assert "Implementuj renderer a splitter promptov." in text


def test_renderer_includes_instruction_scopes() -> None:
    data = PromptRenderInput(
        user_prompt="Skontroluj sekcie inštrukcií.",
        coding_rules="Pravidlá.",
        system_instructions="Systémový dodatok.",
        global_instructions="Globálne pravidlo.",
        project_instructions="Projektové pravidlo.",
        design_instructions="Dizajnové pravidlo.",
    )
    render_res = render_prompt(data)
    assert render_res.is_ok
    text = render_res.unwrap()
    assert "## Systémové inštrukcie (read-only)" in text
    assert SYSTEM_UI_INSTRUCTIONS in text
    assert "Systémový dodatok." in text
    assert "## Globálne inštrukcie" in text
    assert "Globálne pravidlo." in text
    assert "## Projektové inštrukcie" in text
    assert "Projektové pravidlo." in text
    assert "## Dizajnové inštrukcie" in text
    assert "Dizajnové pravidlo." in text


def test_renderer_audit_mode_with_overview() -> None:
    render_res = render_prompt(_make_sample_render_input(audit_mode=True, overview_markdown="Obsah auditu."))
    assert render_res.is_ok
    text = render_res.unwrap()
    assert f"Audit / Prehľad projektu ({OVERVIEW_DOC_PATH})" in text
    assert "Obsah auditu." in text


def test_renderer_audit_mode_without_overview_shows_notice() -> None:
    render_res = render_prompt(_make_sample_render_input(audit_mode=True, overview_markdown=""))
    assert render_res.is_ok
    text = render_res.unwrap()
    assert f"Audit / Prehľad projektu ({OVERVIEW_DOC_PATH})" in text
    assert "nebol poskytnutý" in text


def test_renderer_rejects_empty_user_prompt() -> None:
    data = PromptRenderInput(user_prompt="   ", coding_rules="Pravidlá.")
    render_res = render_prompt(data)
    assert render_res.is_fail
    assert render_res.error_code == "EMPTY_USER_PROMPT"


def test_renderer_compacts_long_test_output() -> None:
    long_stdout = "START-" + ("A" * 5000) + "-END"
    test_result = TestResult(
        command="pytest -q",
        passed=False,
        exit_code=1,
        stdout=long_stdout,
    )
    data = PromptRenderInput(
        user_prompt="Skontroluj testy.",
        coding_rules="Pravidlá.",
        last_test_result=test_result,
        max_test_output_chars=300,
    )
    render_res = render_prompt(data)
    assert render_res.is_ok
    text = render_res.unwrap()
    assert "START-" in text
    assert "-END" in text
    assert "výstup skrátený" in text


def test_renderer_is_deterministic() -> None:
    data = _make_sample_render_input(overview_markdown="Stabilný prehľad.")
    first = render_prompt(data)
    second = render_prompt(data)
    assert first.is_ok and second.is_ok
    assert first.unwrap() == second.unwrap()


def test_splitter_single_file_and_prompt_01_contents() -> None:
    header = render_prompt(_make_sample_render_input(overview_markdown="Overview obsah.")).unwrap()
    source = PromptSourceFile(rel_path="src/example.py", content="print('ahoj')\n")
    split_res = split_prompt_context(header, (source,))
    assert split_res.is_ok
    bundle = split_res.unwrap()
    assert len(bundle.parts) == 1
    first = bundle.parts[0]
    assert first.filename == "prompt_01.txt"
    assert first.included_files == ("src/example.py",)
    assert first.token_count <= MAX_TOKENS_PER_FILE
    assert "## Systémový AI JSON kontrakt" in first.content
    assert "## Coding Rules" in first.content
    assert "## WIP backlog" in first.content
    assert "## Odpovede z dotazníka" in first.content
    assert "## Posledný výsledok testov" in first.content
    assert "## Používateľský prompt" in first.content
    assert "## - src/example.py" in first.content


def test_splitter_exactly_ten_files_succeeds() -> None:
    header = render_prompt(_make_sample_render_input()).unwrap()
    header_tokens = estimate_tokens(header)
    file_tokens = MAX_TOKENS_PER_FILE - max(10, header_tokens // 2)
    # Každý súbor sa zmestí sám, ale s hlavičkou prekročí limit -> 1 hlavička + 9 súborov = 10 častí.
    large_files = tuple(
        PromptSourceFile(rel_path=f"src/mod_{idx:02d}.py", content=_make_text_for_tokens(file_tokens))
        for idx in range(1, MAX_FILES)
    )
    split_res = split_prompt_context(header, large_files)
    assert split_res.is_ok
    bundle = split_res.unwrap()
    assert len(bundle.parts) == MAX_FILES
    assert [part.filename for part in bundle.parts] == [f"prompt_{idx:02d}.txt" for idx in range(1, 11)]
    assert "## Systémový AI JSON kontrakt" in bundle.parts[0].content
    assert "## Používateľský prompt" in bundle.parts[0].content


def test_splitter_eleven_parts_returns_fail() -> None:
    header = render_prompt(_make_sample_render_input()).unwrap()
    header_tokens = estimate_tokens(header)
    file_tokens = MAX_TOKENS_PER_FILE - max(10, header_tokens // 2)
    # 1 hlavička + 10 veľkých súborov = 11 výstupných častí > MAX_FILES (10).
    large_files = tuple(
        PromptSourceFile(rel_path=f"src/mod_{idx:02d}.py", content=_make_text_for_tokens(file_tokens))
        for idx in range(1, MAX_FILES + 1)
    )
    split_res = split_prompt_context(header, large_files)
    assert split_res.is_fail
    assert split_res.error_code == "MAX_FILES_EXCEEDED"
    error_text = split_res.error or ""
    assert "src/mod_10.py" in error_text
    assert "11 > 10" in error_text
    assert "tokenov" in error_text


def test_splitter_single_file_exceeds_40k_tokens_returns_fail() -> None:
    oversized_content = "z" * int((MAX_TOKENS_PER_FILE + 1500) * DEFAULT_CHARS_PER_TOKEN)
    source = PromptSourceFile(rel_path="src/huge.py", content=oversized_content)
    expected_tokens = estimate_tokens(f"## - src/huge.py\n{oversized_content}")
    split_res = split_prompt_context("Krátka hlavička promptu.", (source,))
    assert split_res.is_fail
    assert split_res.error_code == "FILE_TOKEN_LIMIT_EXCEEDED"
    error_text = split_res.error or ""
    assert "src/huge.py" in error_text
    assert str(expected_tokens) in error_text
    assert str(MAX_TOKENS_PER_FILE) in error_text


def test_splitter_header_exceeds_limit_returns_fail() -> None:
    huge_header = "h" * 2000
    split_res = split_prompt_context(huge_header, (), max_tokens_per_file=100)
    assert split_res.is_fail
    assert split_res.error_code == "HEADER_TOKEN_LIMIT_EXCEEDED"
    assert "Hlavička promptu" in (split_res.error or "")


def test_splitter_rejects_path_traversal() -> None:
    source = PromptSourceFile(rel_path="../tajne.py", content="x = 1\n")
    split_res = split_prompt_context("Hlavička.", (source,))
    assert split_res.is_fail
    assert split_res.error_code == "INVALID_FILE_PATH"
    assert "../tajne.py" in (split_res.error or "")


def test_system_contract_and_wip_priority_ordering() -> None:
    for key in ("edits", "wip_updates", "test_targets", "need_files", "improvements", "questionnaire", "overview_tldr"):
        assert key in DEFAULT_SYSTEM_CONTRACT
    for enum_val in ("write", "replace", "delete"):
        assert enum_val in DEFAULT_SYSTEM_CONTRACT
    tasks = (
        WipTask(task_id="T-LOW", title="Bežná úloha", status=WipStatus.TODO, priority=1),
        WipTask(task_id="T-HIGH", title="Prioritná úloha", status=WipStatus.TODO, priority=2),
        WipTask(task_id="T-FAIL", title="Zlyhaná úloha", status=WipStatus.TEST_FAILED, priority=1),
    )
    rendered = render_prompt(PromptRenderInput(user_prompt="Skontroluj poradie", coding_rules="Pravidlá.", wip_tasks=tasks)).unwrap()
    pos_fail = rendered.index("- [!] T-FAIL")
    pos_high = rendered.index("- [!] T-HIGH")
    pos_low = rendered.index("- [ ] T-LOW")
    assert pos_fail < pos_high < pos_low


def test_estimate_pack_budget_and_fix_prompt_suggestion() -> None:
    budget_ok = estimate_pack_budget("Krátka hlavička", (PromptSourceFile("src/a.py", "x = 1\n"),))
    assert budget_ok.exceeds_limits is False
    assert budget_ok.estimated_parts == 1
    assert budget_ok.warnings == ()

    huge_src = PromptSourceFile("src/huge.py", "z" * 1000)
    budget_warn = estimate_pack_budget("Hlavička", (huge_src,), max_tokens_per_file=50, max_files=1)
    assert budget_warn.exceeds_limits is True
    assert any("src/huge.py" in w for w in budget_warn.warnings)

    assert build_fix_prompt_suggestion((), TestResult(command="pytest", passed=True, exit_code=0)) == ""
    suggestion = build_fix_prompt_suggestion(
        (WipTask(task_id="W1", title="Opraviť parser", status=WipStatus.TEST_FAILED, files=("src/p.py",)),),
        TestResult(command="pytest -q", passed=False, exit_code=1, failed_tests=("tests/test_p.py::test_x",)),
    )
    assert "W1" in suggestion
    assert "tests/test_p.py::test_x" in suggestion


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
