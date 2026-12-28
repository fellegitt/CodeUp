from __future__ import annotations
#FP: [V3|dom:C] | Nemenné DTO modely pre patch operácie, patch plán, AI odpoveď a výsledky testov.

from dataclasses import dataclass

from src.domain.enums import DeltaQuestionType, IdeaCategory, PatchAction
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

    __test__ = False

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


@dataclass(frozen=True, slots=True)
class TestProgressEvent:
    """Priebežný stav behu testov pre TestRunnerDialog."""

    __test__ = False

    current_test: str = ""
    passed_count: int = 0
    failed_count: int = 0
    failure_log: str = ""
    finished: bool = False


@dataclass(frozen=True, slots=True)
class BlockHeader:
    """Hlavička #@@ HEADER bez-JSON blokovej odpovede AI."""

    session: str
    round: int
    mode: str = "WORK"

    def __post_init__(self) -> None:
        if not self.session.strip():
            raise ValueError("session v hlavičke nesmie byť prázdna.")
        if self.round < 0:
            raise ValueError("round v hlavičke nesmie byť záporný.")
        if not self.mode.strip():
            raise ValueError("mode v hlavičke nesmie byť prázdny.")


@dataclass(frozen=True, slots=True)
class DeltaTask:
    """Úloha z JSON delty blokového protokolu."""

    id: str
    title: str
    status: str
    parent: str = ""
    done_criteria: str = ""
    files: tuple[str, ...] = ()
    note: str = ""


@dataclass(frozen=True, slots=True)
class DeltaFileNote:
    """Poznámka k súboru z JSON delty blokového protokolu."""

    path: str
    note: str


@dataclass(frozen=True, slots=True)
class DeltaQuestion:
    """Rozhodovacia otázka z JSON delty blokového protokolu."""

    id: str
    question: str
    question_type: DeltaQuestionType
    options: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DeltaIdea:
    """Návrh na zlepšenie z JSON delty (max. 2 na kolo)."""

    category: IdeaCategory
    title: str
    description: str = ""


@dataclass(frozen=True, slots=True)
class BlockDelta:
    """Validovaná JSON delta za oddeľovačom #!!#."""

    session: str
    round: int
    summary: str
    tasks: tuple[DeltaTask, ...] = ()
    file_notes: tuple[DeltaFileNote, ...] = ()
    lessons: tuple[str, ...] = ()
    questions: tuple[DeltaQuestion, ...] = ()
    ideas: tuple[DeltaIdea, ...] = ()
    need_files: tuple[str, ...] = ()
    tests: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.session.strip():
            raise ValueError("session v delte nesmie byť prázdna.")
        if self.round < 0:
            raise ValueError("round v delte nesmie byť záporný.")
        if not self.summary.strip():
            raise ValueError("summary v delte nesmie byť prázdny.")


@dataclass(frozen=True, slots=True)
class ParsedBlockResponse:
    """Kompletne zvalidovaná odpoveď z bez-JSON blokového protokolu."""

    header: BlockHeader
    operations: tuple[PatchOperation, ...]
    delta: BlockDelta
    raw_text: str = ""
