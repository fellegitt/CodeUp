from __future__ import annotations
#FP: [V3|dom:C] | Nemenné DTO modely pre WIP úlohy, štatistiky kôl, návrhy vylepšení a dotazník.

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from src.domain.constants import MAX_STAGNATION_ROUNDS, SCHEMA_VERSION
from src.domain.enums import (
    DeltaQuestionType,
    IdeaCategory,
    ImprovementCategory,
    QuestionType,
    WipStatus,
    WipTaskStatus,
)

if TYPE_CHECKING:
    from src.domain.models_patch import TestResult

TECH_TASK_PREFIX: Final[str] = "[tech]"
PRIORITY_PREFIX: Final[str] = "[!]"
NORMAL_PRIORITY: Final[int] = 1
HIGH_PRIORITY: Final[int] = 2
COMMENT_PREFIX: Final[str] = "__comment__:"
YES_VALUE: Final[str] = "Áno"
NO_VALUE: Final[str] = "Nie"


@dataclass(frozen=True, slots=True)
class WipTask:
    """Nemenný záznam jednej WIP úlohy."""

    task_id: str
    title: str
    description: str = ""
    status: WipStatus = WipStatus.TODO
    files: tuple[str, ...] = ()
    priority: int = 1
    depends_on: tuple[str, ...] = ()
    last_error: str = ""

    def __post_init__(self) -> None:
        if not self.task_id.strip():
            raise ValueError("task_id nesmie byť prázdny.")
        if not self.title.strip():
            raise ValueError("title úlohy nesmie byť prázdny.")
        if self.priority < 1:
            raise ValueError("priority musí byť aspoň 1.")


@dataclass(frozen=True, slots=True)
class RoundStats:
    """Zjednotené štatistiky jedného kola spracovania AI odpovede a WIP stavu."""

    round_number: int
    prompt_tokens: int = 0
    response_tokens: int = 0
    attached_files_count: int = 0
    wasted_files: tuple[str, ...] = ()
    duration_sec: float = 0.0
    succeeded: bool = True
    done_count: int = 0
    failed_count: int = 0
    added_count: int = 0
    auto_tech_count: int = 0
    active_count: int = 0

    def __post_init__(self) -> None:
        if self.round_number < 1:
            raise ValueError("round_number musí byť aspoň 1.")
        if self.prompt_tokens < 0 or self.response_tokens < 0:
            raise ValueError("Počet tokenov nesmie byť záporný.")
        if self.attached_files_count < 0:
            raise ValueError("attached_files_count nesmie byť záporný.")
        if self.duration_sec < 0.0:
            raise ValueError("duration_sec nesmie byť záporný.")
        counts = (self.done_count, self.failed_count, self.added_count, self.auto_tech_count, self.active_count)
        if any(count < 0 for count in counts):
            raise ValueError("Počítadlá RoundStats nesmú byť záporné.")


@dataclass(frozen=True, slots=True)
class ImprovementProposal:
    """Návrh na vylepšenie projektu v určenej kategórii."""

    proposal_id: str
    title: str
    description: str
    category: ImprovementCategory = ImprovementCategory.TECHNICAL
    files: tuple[str, ...] = ()
    accepted: bool = False

    def __post_init__(self) -> None:
        if not self.proposal_id.strip():
            raise ValueError("proposal_id nesmie byť prázdny.")
        if not self.title.strip():
            raise ValueError("title návrhu nesmie byť prázdny.")
        if not self.description.strip():
            raise ValueError("description návrhu nesmie byť prázdny.")


@dataclass(frozen=True, slots=True)
class QuestionOption:
    """Možnosť odpovede v položke dotazníka."""

    option_id: str
    label: str
    description: str = ""

    def __post_init__(self) -> None:
        if not self.option_id.strip():
            raise ValueError("option_id nesmie byť prázdny.")
        if not self.label.strip():
            raise ValueError("label možnosti nesmie byť prázdny.")


@dataclass(frozen=True, slots=True)
class QuestionItem:
    """Jedna otázka v dotazníku na upresnenie zadania."""

    question_id: str
    prompt: str
    question_type: QuestionType = QuestionType.SINGLE_CHOICE
    options: tuple[QuestionOption, ...] = ()
    required: bool = True

    def __post_init__(self) -> None:
        if not self.question_id.strip():
            raise ValueError("question_id nesmie byť prázdny.")
        if not self.prompt.strip():
            raise ValueError("prompt otázky nesmie byť prázdny.")
        if self.question_type in (QuestionType.SINGLE_CHOICE, QuestionType.MULTIPLE_CHOICE) and not self.options:
            raise ValueError("Výberová otázka musí obsahovať aspoň jednu možnosť.")


@dataclass(frozen=True, slots=True)
class Questionnaire:
    """Zoskupený dotazník pre používateľa."""

    questionnaire_id: str
    title: str
    questions: tuple[QuestionItem, ...] = ()

    def __post_init__(self) -> None:
        if not self.questionnaire_id.strip():
            raise ValueError("questionnaire_id nesmie byť prázdny.")
        if not self.title.strip():
            raise ValueError("title dotazníka nesmie byť prázdny.")


@dataclass(frozen=True, slots=True)
class StoredQuestionAnswer:
    """Nemenná perzistovaná odpoveď používateľa na jednu otázku dotazníka."""

    question_id: str
    values: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.question_id.strip():
            raise ValueError("question_id odpovede nesmie byť prázdny.")


@dataclass(frozen=True, slots=True)
class QuestionAnswerInput:
    """Odpoveď používateľa na jednu otázku dotazníka vrátane komentára."""

    question_id: str
    selected_option_ids: tuple[str, ...] = ()
    yes_no_value: bool | None = None
    comment: str = ""

    def __post_init__(self) -> None:
        if not self.question_id.strip():
            raise ValueError("question_id nesmie byť prázdny.")


@dataclass(frozen=True, slots=True)
class QuestionnaireSubmission:
    """Validované odpovede dotazníka s komentármi k otázkam a globálnym komentárom."""

    questionnaire_id: str
    answers: tuple[QuestionAnswerInput, ...] = ()
    global_comment: str = ""

    def __post_init__(self) -> None:
        if not self.questionnaire_id.strip():
            raise ValueError("questionnaire_id nesmie byť prázdny.")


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
        """Vráti True, ak testy skončili úspešne s exit kódom 0."""
        return self.exit_code == 0


@dataclass(frozen=True, slots=True)
class WipState:
    """Zjednotený nemenný stav WIP frontu, návrhov vylepšení, dotazníka a verifikácie."""

    tasks: tuple[WipTask, ...] = ()
    round_stats: tuple[RoundStats, ...] = ()
    improvements: tuple[ImprovementProposal, ...] = ()
    rejected_proposals: tuple[ImprovementProposal, ...] = ()
    questionnaire: Questionnaire | None = None
    answers: tuple[StoredQuestionAnswer, ...] = ()
    last_verify: TestResult | None = None
    round_number: int = 1
    questionnaire_submissions: tuple[QuestionnaireSubmission, ...] = ()
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.round_number < 1:
            raise ValueError("round_number musí byť aspoň 1.")
        task_ids = [task.task_id for task in self.tasks]
        if len(task_ids) != len(set(task_ids)):
            raise ValueError("WipState nesmie obsahovať duplicitné task_id.")

    @property
    def pending_proposals(self) -> tuple[ImprovementProposal, ...]:
        """Vráti čakajúce návrhy vylepšení bez príznaku accepted."""
        return tuple(p for p in self.improvements if not p.accepted)


def is_high_priority(task: WipTask) -> bool:
    """Vráti True, ak má úloha zvýšenú prioritu [!]."""
    return task.priority > NORMAL_PRIORITY or task.title.startswith(PRIORITY_PREFIX)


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
