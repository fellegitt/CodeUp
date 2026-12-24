from __future__ import annotations
#FP: [V3|dom:C] | Nemenné DTO modely pre WIP úlohy, štatistiky kôl, návrhy vylepšení a dotazník.

from dataclasses import dataclass

from src.domain.enums import ImprovementCategory, QuestionType, WipStatus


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
    """Štatistiky jedného kola spracovania AI odpovede."""

    round_number: int
    prompt_tokens: int = 0
    response_tokens: int = 0
    attached_files_count: int = 0
    wasted_files: tuple[str, ...] = ()
    duration_sec: float = 0.0
    succeeded: bool = True

    def __post_init__(self) -> None:
        if self.round_number < 1:
            raise ValueError("round_number musí byť aspoň 1.")
        if self.prompt_tokens < 0 or self.response_tokens < 0:
            raise ValueError("Počet tokenov nesmie byť záporný.")
        if self.attached_files_count < 0:
            raise ValueError("attached_files_count nesmie byť záporný.")
        if self.duration_sec < 0.0:
            raise ValueError("duration_sec nesmie byť záporný.")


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
