from __future__ import annotations
#FP: [V3|dom:C] | Deterministické unit testy pokrývajúce Result, Enumy, konštanty a všetky doménové DTOs.

from dataclasses import FrozenInstanceError, is_dataclass
from pathlib import Path

import pytest

from src.domain.constants import (
    CODEUP_DIR,
    CODING_RULES_COUNT,
    COMMAND_TIMEOUT_SEC,
    DEFAULT_TOKEN_COEFFICIENT,
    MAX_FILES,
    MAX_TOKENS_PER_FILE,
    OVERVIEW_DOC_PATH,
    PROMPT_FILE_PATH,
    RULES_PATH,
    SYSTEM_LOCKED_INSTRUCTIONS,
)
from src.utils.token_utils import DEFAULT_CHARS_PER_TOKEN, estimate_tokens
from src.domain.enums import (
    ImprovementCategory,
    InstructionScope,
    PatchAction,
    PlatformType,
    QuestionType,
    WipStatus,
)
from src.domain.models_patch import AiResponse, PatchOperation, PatchPlan, TestResult
from src.domain.models_project import (
    BlacklistConfig,
    CommandConfig,
    ContextLimits,
    InstructionItem,
    InstructionsBundle,
    ProjectProfile,
)
from src.domain.models_wip import (
    ImprovementProposal,
    QuestionItem,
    Questionnaire,
    QuestionOption,
    ReviewIdeaDecision,
    ReviewQuestionAnswer,
    RoundStats,
    WipTask,
)
from src.domain.result import Result


def test_constants_and_default_paths() -> None:
    assert DEFAULT_TOKEN_COEFFICIENT == 3.426
    assert DEFAULT_CHARS_PER_TOKEN == DEFAULT_TOKEN_COEFFICIENT
    assert estimate_tokens("a" * 35) == 11
    assert MAX_TOKENS_PER_FILE == 40000
    assert MAX_FILES == 10
    assert COMMAND_TIMEOUT_SEC == 120
    assert CODING_RULES_COUNT == 18
    assert CODEUP_DIR == ".codeup"
    assert OVERVIEW_DOC_PATH == ".codeup/docs/OVERVIEW.md"
    assert RULES_PATH == ".codeup/coding_rules.md"
    assert PROMPT_FILE_PATH == ".codeup/prompt.txt"
    assert len(SYSTEM_LOCKED_INSTRUCTIONS) >= 1
    assert any("sys_ui_vscode_icons" in repr(item) for item in SYSTEM_LOCKED_INSTRUCTIONS)


def test_enums_values() -> None:
    assert {e.value for e in PlatformType} == {"python", "android_gradle", "flutter", "generic"}
    assert {e.value for e in WipStatus} == {"todo", "in_progress", "awaiting_test", "test_failed", "done"}
    assert {e.value for e in ImprovementCategory} == {"technical", "ui_ux", "workflow", "simplicity"}
    assert {e.value for e in QuestionType} == {"single_choice", "multiple_choice", "yes_no"}
    assert {e.value for e in PatchAction} == {"write", "replace", "delete"}
    assert {e.name for e in InstructionScope} == {"GLOBAL", "PROJECT", "SYSTEM"}


def test_result_ok_and_map() -> None:
    res = Result.ok(10)
    assert res.is_ok is True
    assert res.is_fail is False
    assert res.unwrap() == 10
    assert res.unwrap_or(99) == 10
    mapped = res.map(lambda v: v * 2)
    assert mapped.unwrap() == 20


def test_result_ok_allows_explicit_none_value() -> None:
    res: Result[None] = Result.ok(None)
    assert res.is_ok is True
    assert res.unwrap() is None


def test_result_fail_branches() -> None:
    res: Result[int] = Result.fail("Chyba vstupu", error_code="INVALID_INPUT")
    assert res.is_ok is False
    assert res.is_fail is True
    assert res.unwrap_or(42) == 42
    with pytest.raises(RuntimeError, match="INVALID_INPUT"):
        res.unwrap()
    mapped = res.map(lambda v: v + 1)
    assert mapped.is_fail is True
    assert mapped.error_code == "INVALID_INPUT"


def test_result_invariants() -> None:
    with pytest.raises(ValueError):
        Result.fail("   ")
    with pytest.raises(ValueError):
        Result.fail("Chyba", error_code=" ")
    with pytest.raises(ValueError):
        Result(is_ok=True, value=1, error="nemá tu byť")
    with pytest.raises(ValueError):
        Result(is_ok=False, value=1, error="chyba", error_code="E1")


def test_project_profile_and_limits(sample_profile: ProjectProfile) -> None:
    assert sample_profile.name == "CodeUp"
    assert sample_profile.limits.max_tokens_per_file == MAX_TOKENS_PER_FILE
    assert isinstance(sample_profile.blacklist, BlacklistConfig)
    default_blacklist = BlacklistConfig()
    with pytest.raises(FrozenInstanceError):
        default_blacklist.files = ("a.py",)  # type: ignore[misc]
    assert is_dataclass(InstructionItem)
    assert is_dataclass(InstructionsBundle)
    with pytest.raises(FrozenInstanceError):
        sample_profile.name = "Ine"  # type: ignore[misc]
    with pytest.raises(ValueError):
        ContextLimits(max_tokens_per_file=0)
    with pytest.raises(ValueError):
        CommandConfig(timeout_sec=-5)
    with pytest.raises(ValueError):
        ProjectProfile(name="", root_path=".")


def test_wip_stats_improvement_and_questionnaire(
    sample_wip_task: WipTask,
    sample_round_stats: RoundStats,
    sample_improvement: ImprovementProposal,
) -> None:
    assert sample_wip_task.status == WipStatus.TODO
    assert sample_round_stats.round_number == 1
    assert sample_improvement.category == ImprovementCategory.SIMPLICITY

    option = QuestionOption(option_id="a", label="Áno")
    item = QuestionItem(
        question_id="q1",
        prompt="Pokračovať?",
        question_type=QuestionType.SINGLE_CHOICE,
        options=(option,),
    )
    questionnaire = Questionnaire(questionnaire_id="qn-1", title="Upresnenie", questions=(item,))
    assert len(questionnaire.questions) == 1

    yes_no_item = QuestionItem(
        question_id="q2",
        prompt="Spustiť testy?",
        question_type=QuestionType.YES_NO,
    )
    assert yes_no_item.options == ()

    with pytest.raises(ValueError):
        QuestionItem(question_id="q3", prompt="Vyber", question_type=QuestionType.SINGLE_CHOICE)
    with pytest.raises(ValueError):
        WipTask(task_id="", title="Bez ID")
    extended_stats = RoundStats(
        round_number=2,
        done_count=3,
        failed_count=1,
        added_count=2,
        auto_tech_count=1,
        active_count=4,
    )
    assert extended_stats.done_count == 3
    assert extended_stats.active_count == 4

    ans = ReviewQuestionAnswer(question_id="q1", values=("Áno",), comment="OK")
    idea_dec = ReviewIdeaDecision(idea_id="i1", action="approve", reason="Prínosné")
    assert ans.values == ("Áno",)
    assert idea_dec.action == "approve"
    with pytest.raises(FrozenInstanceError):
        ans.comment = "Zmena"  # type: ignore[misc]

    with pytest.raises(ValueError):
        RoundStats(round_number=0)
    with pytest.raises(ValueError):
        RoundStats(round_number=1, duration_sec=-0.1)
    with pytest.raises(ValueError):
        RoundStats(round_number=1, done_count=-1)


def test_patch_models_and_test_result(
    sample_patch_plan: PatchPlan,
    sample_improvement: ImprovementProposal,
    sample_round_stats: RoundStats,
) -> None:
    response = AiResponse(
        request_id="req-1",
        summary="Vytvorenie modulov.",
        patch_plan=sample_patch_plan,
        improvements=(sample_improvement,),
        round_stats=sample_round_stats,
        required_files=(),
    )
    assert response.patch_plan is not None
    assert response.patch_plan.operations[0].action == PatchAction.WRITE

    test_res = TestResult(command="pytest -q", passed=True, exit_code=0, duration_sec=0.4)
    assert test_res.passed is True

    with pytest.raises(ValueError):
        PatchOperation(action=PatchAction.REPLACE, rel_path="src/a.py", search="")
    with pytest.raises(ValueError):
        PatchPlan(plan_id="p1", summary="")
    with pytest.raises(ValueError):
        TestResult(command="", passed=False, exit_code=1)


def test_domain_init_files_are_empty() -> None:
    root = Path(__file__).resolve().parent.parent
    assert (root / "src" / "__init__.py").read_text(encoding="utf-8") == ""
    assert (root / "src" / "domain" / "__init__.py").read_text(encoding="utf-8") == ""
