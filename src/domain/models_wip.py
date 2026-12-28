from __future__ import annotations
#FP: [V3|dom:C] | Nemenné DTO modely pre WIP engine, verifikáciu, opravy a revíziu kola.

from dataclasses import dataclass
from typing import Final

from src.domain.constants import MAX_STAGNATION_ROUNDS, SCHEMA_VERSION
from src.domain.enums import DeltaQuestionType, IdeaCategory, WipTaskStatus

PRIORITY_PREFIX: Final[str] = "[!]"
NORMAL_PRIORITY: Final[int] = 1
HIGH_PRIORITY: Final[int] = 2


@dataclass(frozen=True, slots=True)
class VerifyReport:
    """Správa o výsledku overovacích testov pre Test-Gated WIP."""

    exit_code: int
    command: str = ""
    error_output: str = ""
    duration_sec: float = 0.0
    failed_tests: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.duration_sec < 0.0:
            raise ValueError("duration_sec nesmie byť záporný.")

    @property
    def passed(self) -> bool:
        return self.exit_code == 0


@dataclass(frozen=True, slots=True)
class WipEngineTask:
    id: str
    title: str
    parent: str = ""
    status: WipTaskStatus = WipTaskStatus.PENDING
    done_criteria: str = ""
    files: tuple[str, ...] = ()
    note: str = ""
    priority: int = NORMAL_PRIORITY

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise ValueError("id úlohy nesmie byť prázdne.")
        if not self.title.strip():
            raise ValueError("title úlohy nesmie byť prázdny.")
        if self.priority < 1:
            raise ValueError("priority musí byť aspoň 1.")


@dataclass(frozen=True, slots=True)
class WipFileNote:
    path: str
    note: str

    def __post_init__(self) -> None:
        if not self.path.strip():
            raise ValueError("path poznámky k súboru nesmie byť prázdna.")


@dataclass(frozen=True, slots=True)
class WipQuestion:
    question_id: str
    prompt: str
    question_type: DeltaQuestionType = DeltaQuestionType.SINGLE
    options: tuple[str, ...] = ()
    answer: str = ""
    resolved: bool = False

    def __post_init__(self) -> None:
        if not self.question_id.strip():
            raise ValueError("question_id nesmie byť prázdne.")
        if not self.prompt.strip():
            raise ValueError("prompt otázky nesmie byť prázdny.")


@dataclass(frozen=True, slots=True)
class WipIdea:
    idea_id: str
    title: str
    description: str
    category: IdeaCategory = IdeaCategory.INE
    status: str = "pending"

    def __post_init__(self) -> None:
        if not self.idea_id.strip():
            raise ValueError("idea_id nesmie byť prázdne.")
        if not self.title.strip():
            raise ValueError("title nápadu nesmie byť prázdny.")


@dataclass(frozen=True, slots=True)
class WipCompactionRecord:
    event_type: str = "wip_compaction"
    session: str = ""
    round_number: int = 1
    tokens_before: int = 0
    tokens_after: int = 0
    archived_done_tasks: int = 0
    archived_file_notes: int = 0
    archived_lessons: int = 0
    archived_ideas: int = 0
    archived_task_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PendingRepair:
    """Nemenný DTO záznam čakajúcej prioritnej opravy chyby patchu alebo testov."""

    error_code: str
    error_message: str
    affected_files: tuple[str, ...] = ()
    error_hash: str = ""
    attempt_count: int = 1

    def __post_init__(self) -> None:
        if not self.error_code.strip():
            raise ValueError("error_code nesmie byť prázdny.")
        if not self.error_message.strip():
            raise ValueError("error_message nesmie byť prázdny.")
        if self.attempt_count < 1:
            raise ValueError("attempt_count musí byť aspoň 1.")


@dataclass(frozen=True, slots=True)
class WipEngineState:
    active_session: str = ""
    current_round: int = 1
    applied_rounds: tuple[str, ...] = ()
    stagnation_rounds: int = 0
    consecutive_need_files_rounds: int = 0
    pending_need_files: tuple[str, ...] = ()
    tasks: tuple[WipEngineTask, ...] = ()
    file_notes: tuple[WipFileNote, ...] = ()
    lessons: tuple[str, ...] = ()
    questions: tuple[WipQuestion, ...] = ()
    ideas: tuple[WipIdea, ...] = ()
    last_summary: str = ""
    last_verify_exit_code: int | None = None
    last_verify_command: str = ""
    last_verify_error: str = ""
    pending_repair: PendingRepair | None = None
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.current_round < 1:
            raise ValueError("current_round musí byť aspoň 1.")
        if self.stagnation_rounds < 0:
            raise ValueError("stagnation_rounds nesmie byť záporný.")
        if self.consecutive_need_files_rounds < 0:
            raise ValueError("consecutive_need_files_rounds nesmie byť záporný.")
        task_ids = [task.id for task in self.tasks]
        if len(task_ids) != len(set(task_ids)):
            raise ValueError("WipEngineState nesmie obsahovať duplicitné task id.")

    @property
    def is_stagnation_locked(self) -> bool:
        return self.stagnation_rounds >= MAX_STAGNATION_ROUNDS


@dataclass(frozen=True, slots=True)
class ReviewQuestionAnswer:
    """Odpoveď používateľa na otázku AI z dialógu revízie kola."""

    question_id: str
    values: tuple[str, ...] = ()
    comment: str = ""


@dataclass(frozen=True, slots=True)
class ReviewIdeaDecision:
    """Rozhodnutie používateľa k nápadu AI z dialógu revízie kola."""

    idea_id: str
    action: str  # approve | priority | reject | skip
    reason: str = ""


@dataclass(frozen=True, slots=True)
class WipRoundOutcome:
    state: WipEngineState
    closed_task_ids: tuple[str, ...] = ()
    split_parent_ids: tuple[str, ...] = ()
    repaired_test_failed_ids: tuple[str, ...] = ()
    stagnation_locked: bool = False
    compaction_record: WipCompactionRecord | None = None
