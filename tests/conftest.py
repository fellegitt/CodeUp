from __future__ import annotations
#FP: [V3|test:C] | Zdieľané pytest fixtures s vzorovými V3 DTO objektmi a potlačením modálnych QMessageBox dialógov.

from pathlib import Path

import pytest

from src.domain.enums import IdeaCategory, PatchAction, PlatformType, WipTaskStatus
from src.domain.models_patch import PatchOperation
from src.domain.models_project import CommandConfig, ContextLimits, ProjectProfile
from src.domain.models_wip import WipEngineTask, WipIdea


@pytest.fixture(autouse=True)
def _isolate_user_app_state(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Zabráni testom zapisovať do používateľského %LOCALAPPDATA%/CodeUp/app_state.json."""
    isolated_dir = tmp_path / "_isolated_localappdata"
    monkeypatch.setenv("LOCALAPPDATA", str(isolated_dir))
    monkeypatch.setattr(
        "src.repositories.app_state_repo.default_app_state_path",
        lambda: isolated_dir / "CodeUp" / "app_state.json",
    )


@pytest.fixture(autouse=True)
def _suppress_modal_qmessagebox(monkeypatch: pytest.MonkeyPatch) -> None:
    """Potlačí modálne QMessageBox.warning a QMessageBox.question v GUI testoch."""
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *_a, **_kw: QMessageBox.StandardButton.Ok))
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *_a, **_kw: QMessageBox.StandardButton.Yes))


@pytest.fixture
def sample_profile() -> ProjectProfile:
    return ProjectProfile(
        name="CodeUp",
        root_path="D:/Dev/CodeUp",
        platform=PlatformType.PYTHON,
        ignore_patterns=(".venv", "__pycache__"),
        limits=ContextLimits(),
        commands=CommandConfig(test_command=("pytest", "-q"), lint_command=("ruff", "check", "src")),
    )


@pytest.fixture
def sample_wip_task() -> WipEngineTask:
    return WipEngineTask(
        id="wip-01", title="Doménová vrstva", status=WipTaskStatus.PENDING,
        done_criteria="Vytvoriť čisté modely bez I/O.", files=("src/domain/result.py",), priority=1,
    )


@pytest.fixture
def sample_idea() -> WipIdea:
    return WipIdea(
        idea_id="imp-01", title="Zjednotiť validáciu ciest",
        description="Použiť jeden čistý helper pre relatívne cesty.", category=IdeaCategory.ZJEDNODUSENIE,
    )


@pytest.fixture
def sample_patch_op() -> PatchOperation:
    return PatchOperation(action=PatchAction.WRITE, rel_path="src/domain/example.py", content="VALUE = 1\n")
