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
    AiInteractionPhase,
    AiInteractionStatus,
    InstructionScope,
    PatchAction,
    PlatformType,
    WipTaskStatus,
)
from src.domain.models_patch import AttachedFileMeta, PatchOperation, TestResult
from src.domain.models_project import (
    BlacklistConfig,
    CommandConfig,
    ContextLimits,
    InstructionItem,
    InstructionsBundle,
    ProjectProfile,
)
from src.domain.models_wip import (
    PendingRepair,
    ReviewIdeaDecision,
    ReviewQuestionAnswer,
    VerifyReport,
    WipEngineState,
    WipEngineTask,
    WipIdea,
    WipQuestion,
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
    assert OVERVIEW_DOC_PATH == "docs/OVERVIEW.md"
    assert RULES_PATH == ".codeup/coding_rules.md"
    assert PROMPT_FILE_PATH == ".codeup/prompt.txt"
    assert len(SYSTEM_LOCKED_INSTRUCTIONS) >= 1
    assert any("sys_block_protocol" in repr(item) for item in SYSTEM_LOCKED_INSTRUCTIONS)


def test_enums_values() -> None:
    assert {e.value for e in PlatformType} == {"python", "android_gradle", "flutter", "generic"}
    assert {e.value for e in WipTaskStatus} == {"pending", "in_progress", "awaiting_test", "test_failed", "done", "blocked"}
    assert {e.value for e in PatchAction} == {"write", "replace", "delete"}
    assert {e.name for e in InstructionScope} == {"GLOBAL", "PROJECT", "SYSTEM"}
    assert AiInteractionPhase.PROMPT_BUILD.value == "prompt_build"
    assert AiInteractionStatus.OK.value == "ok"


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


def test_wip_engine_models_and_review_decisions(
    sample_wip_task: WipEngineTask,
    sample_idea: WipIdea,
) -> None:
    assert sample_wip_task.status == WipTaskStatus.PENDING
    assert sample_idea.status == "pending"

    question = WipQuestion(
        question_id="q1",
        prompt="Pokračovať?",
        options=("Áno", "Nie"),
    )
    state = WipEngineState(
        active_session="s1",
        current_round=2,
        tasks=(sample_wip_task,),
        questions=(question,),
        ideas=(sample_idea,),
        pending_need_files=("src/app.py",),
    )
    assert state.pending_need_files == ("src/app.py",)
    assert len(state.questions) == 1

    with pytest.raises(ValueError):
        WipEngineTask(id="", title="Bez ID")

    ans = ReviewQuestionAnswer(question_id="q1", values=("Áno",), comment="OK")
    idea_dec = ReviewIdeaDecision(idea_id="i1", action="approve", reason="Prínosné")
    assert ans.values == ("Áno",)
    assert idea_dec.action == "approve"
    with pytest.raises(FrozenInstanceError):
        ans.comment = "Zmena"  # type: ignore[misc]

    repair = PendingRepair(error_code="TEST_FAILED", error_message="Fail", error_hash="abcd1234abcd1234")
    assert repair.attempt_count == 1
    report = VerifyReport(exit_code=0, failed_tests=())
    assert report.exit_code == 0
    assert report.passed is True


def test_patch_models_and_test_result(sample_patch_op: PatchOperation) -> None:
    assert sample_patch_op.action == PatchAction.WRITE
    meta = AttachedFileMeta(rel_path="src/a.py", size_bytes=12, estimated_tokens=4)
    assert meta.rel_path == "src/a.py"

    test_res = TestResult(command="pytest -q", passed=True, exit_code=0, duration_sec=0.4)
    assert test_res.passed is True

    with pytest.raises(ValueError):
        PatchOperation(action=PatchAction.REPLACE, rel_path="src/a.py", search="")
    with pytest.raises(ValueError):
        AttachedFileMeta(rel_path="", size_bytes=1)
    with pytest.raises(ValueError):
        TestResult(command="", passed=False, exit_code=1)


def test_domain_init_files_are_empty() -> None:
    root = Path(__file__).resolve().parent.parent
    assert (root / "src" / "__init__.py").read_text(encoding="utf-8") == ""
    assert (root / "src" / "domain" / "__init__.py").read_text(encoding="utf-8") == ""
