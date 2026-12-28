from __future__ import annotations
#FP: [V3|dom:C] | Nemenné DTO modely pre patch operácie, blokový protokol, prílohy a výsledky testov.

from dataclasses import dataclass
from typing import Any

from src.domain.enums import DeltaQuestionType, IdeaCategory, PatchAction


@dataclass(frozen=True, slots=True)
class AttachedFileMeta:
    """Metadáta priloženého súboru bez uloženia jeho obsahu."""

    rel_path: str
    size_bytes: int = 0
    estimated_tokens: int = 0
    is_binary: bool = False
    included: bool = True

    def __post_init__(self) -> None:
        if not self.rel_path.strip():
            raise ValueError("rel_path v AttachedFileMeta nesmie byť prázdny.")
        if self.size_bytes < 0 or self.estimated_tokens < 0:
            raise ValueError("size_bytes a estimated_tokens nesmú byť záporné.")

    def to_json_dict(self) -> dict[str, Any]:
        return {
            "rel_path": self.rel_path,
            "size_bytes": self.size_bytes,
            "estimated_tokens": self.estimated_tokens,
            "is_binary": self.is_binary,
            "included": self.included,
        }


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
    total_count: int = 0
    percent: int = 0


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
    id: str
    title: str
    status: str
    parent: str = ""
    done_criteria: str = ""
    files: tuple[str, ...] = ()
    note: str = ""


@dataclass(frozen=True, slots=True)
class DeltaFileNote:
    path: str
    note: str


@dataclass(frozen=True, slots=True)
class DeltaQuestion:
    id: str
    question: str
    question_type: DeltaQuestionType
    options: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DeltaIdea:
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
