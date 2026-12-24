from __future__ import annotations
#FP: [V3|dom:C] | Nemenné DTO modely pre patch operácie, patch plán, AI odpoveď a výsledky testov.

from dataclasses import dataclass

from src.domain.enums import PatchAction
from src.domain.models_wip import ImprovementProposal, RoundStats


@dataclass(frozen=True, slots=True)
class PatchOperation:
    """Jedna atomická operácia zápisu, nahradenia alebo zmazania súboru."""

    action: PatchAction
    rel_path: str
    content: str = ""
    search: str = ""
    replace: str = ""

    def __post_init__(self) -> None:
        if not self.rel_path.strip():
            raise ValueError("rel_path operácie nesmie byť prázdna.")
        if self.action == PatchAction.REPLACE and not self.search:
            raise ValueError("Operácia REPLACE vyžaduje neprázdny blok search.")


@dataclass(frozen=True, slots=True)
class PatchPlan:
    """Plán úprav súborov a následných overovacích príkazov."""

    plan_id: str
    summary: str
    operations: tuple[PatchOperation, ...] = ()
    verify_commands: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.plan_id.strip():
            raise ValueError("plan_id nesmie byť prázdny.")
        if not self.summary.strip():
            raise ValueError("summary plánu nesmie byť prázdny.")


@dataclass(frozen=True, slots=True)
class AiResponse:
    """Štruktúrovaná AI odpoveď s patch plánom, návrhmi a telemetriou."""

    request_id: str
    summary: str
    patch_plan: PatchPlan | None = None
    improvements: tuple[ImprovementProposal, ...] = ()
    round_stats: RoundStats | None = None
    required_files: tuple[str, ...] = ()
    raw_text: str = ""

    def __post_init__(self) -> None:
        if not self.request_id.strip():
            raise ValueError("request_id nesmie byť prázdny.")
        if not self.summary.strip():
            raise ValueError("summary odpovede nesmie byť prázdny.")


@dataclass(frozen=True, slots=True)
class TestResult:
    """Výsledok spustenia jedného testovacieho príkazu."""

    command: str
    passed: bool
    exit_code: int
    duration_sec: float = 0.0
    stdout: str = ""
    stderr: str = ""
    failed_tests: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.command.strip():
            raise ValueError("command nesmie byť prázdny.")
        if self.duration_sec < 0.0:
            raise ValueError("duration_sec nesmie byť záporný.")
