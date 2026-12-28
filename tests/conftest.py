from __future__ import annotations
#FP: [V3|dom:C] | Zdieľané pytest fixtures s vzorovými DTO objektmi a potlačením modálnych QMessageBox dialógov.

import pytest

from src.domain.enums import ImprovementCategory, PatchAction, PlatformType, WipStatus
from src.domain.models_patch import PatchOperation, PatchPlan
from src.domain.models_project import CommandConfig, ContextLimits, ProjectProfile
from src.domain.models_wip import ImprovementProposal, RoundStats, WipTask


@pytest.fixture(autouse=True)
def _suppress_modal_qmessagebox(monkeypatch: pytest.MonkeyPatch) -> None:
    """Potlačí modálne QMessageBox.warning a QMessageBox.question v GUI testoch."""
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(
        QMessageBox,
        "warning",
        staticmethod(lambda *_args, **_kwargs: QMessageBox.StandardButton.Ok),
    )
    monkeypatch.setattr(
        QMessageBox,
        "question",
        staticmethod(lambda *_args, **_kwargs: QMessageBox.StandardButton.Yes),
    )


@pytest.fixture
def sample_profile() -> ProjectProfile:
    """Vráti vzorový profil Python projektu."""
    return ProjectProfile(
        name="CodeUp",
        root_path="D:/Dev/CodeUp",
        platform=PlatformType.PYTHON,
        ignore_patterns=(".venv", "__pycache__"),
        limits=ContextLimits(),
        commands=CommandConfig(
            test_command=("pytest", "-q"),
            lint_command=("ruff", "check", "src"),
        ),
    )


@pytest.fixture
def sample_wip_task() -> WipTask:
    """Vráti vzorovú WIP úlohu."""
    return WipTask(
        task_id="wip-01",
        title="Doménová vrstva",
        description="Vytvoriť čisté modely bez I/O.",
        status=WipStatus.TODO,
        files=("src/domain/result.py",),
        priority=1,
    )


@pytest.fixture
def sample_round_stats() -> RoundStats:
    """Vráti vzorové štatistiky kola."""
    return RoundStats(
        round_number=1,
        prompt_tokens=1200,
        response_tokens=800,
        attached_files_count=3,
        duration_sec=2.5,
    )


@pytest.fixture
def sample_improvement() -> ImprovementProposal:
    """Vráti vzorový návrh na vylepšenie."""
    return ImprovementProposal(
        proposal_id="imp-01",
        title="Zjednotiť validáciu ciest",
        description="Použiť jeden čistý helper pre relatívne cesty.",
        category=ImprovementCategory.SIMPLICITY,
        files=("src/domain/constants.py",),
    )


@pytest.fixture
def sample_patch_plan() -> PatchPlan:
    """Vráti vzorový patch plán s operáciou zápisu."""
    return PatchPlan(
        plan_id="plan-01",
        summary="Vytvoriť základný súbor.",
        operations=(
            PatchOperation(
                action=PatchAction.WRITE,
                rel_path="src/domain/example.py",
                content="VALUE = 1\n",
            ),
        ),
        verify_commands=("pytest tests/test_domain.py -q",),
    )
