from __future__ import annotations
#FP: [V3|svc:C] | Striktne typovaný parser JSON odpovede AI na DTOs s validáciou ciest, kategórií a dotazníka.
#FD: id=svc.response_parser | triggers=parse_ai_response | inputs=raw_text:str | outputs=Result[ParsedAiResponse]

from dataclasses import dataclass
from typing import Any, Final

from src.domain.enums import ImprovementCategory, PatchAction, QuestionType, WipStatus
from src.domain.models_patch import PatchOperation
from src.domain.models_wip import (
    ImprovementProposal,
    QuestionItem,
    Questionnaire,
    QuestionOption,
    WipTask,
)
from src.domain.result import Result
from src.utils.json_utils import parse_json_object
from src.utils.path_utils import validate_relative_path
from src.utils.text_utils import normalize_newlines

KEY_EDITS = "edits"
KEY_WIP_UPDATES = "wip_updates"
KEY_TEST_TARGETS = "test_targets"
KEY_NEED_FILES = "need_files"
KEY_IMPROVEMENTS = "improvements"
KEY_QUESTIONNAIRE = "questionnaire"
KEY_OVERVIEW_TLDR = "overview_tldr"

_KEY_ALIASES: Final[dict[str, str]] = {
    "operations": KEY_EDITS,
    "verify_commands": KEY_TEST_TARGETS,
    "required_files": KEY_NEED_FILES,
}
_CHOICE_TYPES = frozenset({QuestionType.SINGLE_CHOICE, QuestionType.MULTIPLE_CHOICE})


@dataclass(frozen=True, slots=True)
class ParsedAiResponse:
    """Typovaný výsledok spracovania univerzálnej JSON odpovede AI."""

    edits: tuple[PatchOperation, ...] = ()
    wip_updates: tuple[WipTask, ...] = ()
    test_targets: tuple[str, ...] = ()
    need_files: tuple[str, ...] = ()
    improvements: tuple[ImprovementProposal, ...] = ()
    questionnaire: Questionnaire | None = None
    overview_tldr: str | None = None
    raw_text: str = ""


def _require_non_empty_str(data: dict[str, Any], key: str, ctx: str) -> Result[str]:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        return Result.fail(f"{ctx}: pole '{key}' musí byť neprázdny reťazec.", "MISSING_FIELD")
    return Result.ok(normalize_newlines(value).strip())


def _parse_rel_path(raw: Any, ctx: str) -> Result[str]:
    if not isinstance(raw, str):
        return Result.fail(f"{ctx}: cesta musí byť reťazec.", "INVALID_PATH")
    try:
        return Result.ok(validate_relative_path(raw))
    except ValueError as exc:
        return Result.fail(f"{ctx}: {exc}", "INVALID_PATH")


def _parse_path_list(raw: Any, ctx: str) -> Result[tuple[str, ...]]:
    if not isinstance(raw, list):
        return Result.fail(f"{ctx}: očakával sa zoznam ciest.", "INVALID_FIELD")
    result: list[str] = []
    for idx, item in enumerate(raw):
        parsed = _parse_rel_path(item, f"{ctx}[{idx}]")
        if parsed.is_fail:
            return Result.fail(parsed.error or "Neplatná cesta.", parsed.error_code or "INVALID_PATH")
        result.append(parsed.unwrap())
    return Result.ok(tuple(result))


def _parse_str_list(raw: Any, ctx: str) -> Result[tuple[str, ...]]:
    if not isinstance(raw, list):
        return Result.fail(f"{ctx}: očakával sa zoznam reťazcov.", "INVALID_FIELD")
    items: list[str] = []
    for idx, entry in enumerate(raw):
        if not isinstance(entry, str) or not entry.strip():
            return Result.fail(f"{ctx}[{idx}]: položka musí byť neprázdny reťazec.", "INVALID_FIELD")
        items.append(normalize_newlines(entry).strip())
    return Result.ok(tuple(items))


def _parse_edit_action(raw: Any, ctx: str) -> Result[PatchAction]:
    if not isinstance(raw, str):
        return Result.fail(f"{ctx}: pole 'action' musí byť reťazec.", "INVALID_ACTION")
    try:
        return Result.ok(PatchAction(raw.strip().lower()))
    except ValueError:
        return Result.fail(f"{ctx}: neplatná akcia '{raw}'.", "INVALID_ACTION")


def _parse_edit(item: Any, idx: int) -> Result[PatchOperation]:
    ctx = f"{KEY_EDITS}[{idx}]"
    if not isinstance(item, dict):
        return Result.fail(f"{ctx}: očakával sa objekt.", "INVALID_FIELD")
    action_res = _parse_edit_action(item.get("action"), ctx)
    if action_res.is_fail:
        return Result.fail(action_res.error or "Neplatná akcia.", action_res.error_code or "INVALID_ACTION")
    raw_path = item.get("rel_path") if "rel_path" in item else item.get("path")
    path_res = _parse_rel_path(raw_path, ctx)
    if path_res.is_fail:
        return Result.fail(path_res.error or "Neplatná cesta.", path_res.error_code or "INVALID_PATH")
    action = action_res.unwrap()
    rel_path = path_res.unwrap()
    if action == PatchAction.WRITE:
        content = item.get("content")
        if not isinstance(content, str):
            return Result.fail(f"{ctx}: akcia 'write' vyžaduje textové pole 'content'.", "MISSING_FIELD")
        return Result.ok(PatchOperation(action=action, rel_path=rel_path, content=normalize_newlines(content)))
    if action == PatchAction.REPLACE:
        search = item.get("search")
        replace = item.get("replace")
        if not isinstance(search, str) or not search:
            return Result.fail(f"{ctx}: akcia 'replace' vyžaduje neprázdne 'search'.", "MISSING_FIELD")
        if not isinstance(replace, str):
            return Result.fail(f"{ctx}: akcia 'replace' vyžaduje textové pole 'replace'.", "MISSING_FIELD")
        return Result.ok(
            PatchOperation(
                action=action,
                rel_path=rel_path,
                search=normalize_newlines(search),
                replace=normalize_newlines(replace),
            )
        )
    return Result.ok(PatchOperation(action=action, rel_path=rel_path))


def _parse_wip_task(item: Any, idx: int) -> Result[WipTask]:
    ctx = f"{KEY_WIP_UPDATES}[{idx}]"
    if not isinstance(item, dict):
        return Result.fail(f"{ctx}: očakával sa objekt.", "INVALID_FIELD")
    task_id_res = _require_non_empty_str(item, "task_id", ctx)
    title_res = _require_non_empty_str(item, "title", ctx)
    if task_id_res.is_fail:
        return Result.fail(task_id_res.error or "Chýba task_id.", task_id_res.error_code or "MISSING_FIELD")
    if title_res.is_fail:
        return Result.fail(title_res.error or "Chýba title.", title_res.error_code or "MISSING_FIELD")
    raw_status = item.get("status", WipStatus.TODO.value)
    try:
        status = WipStatus(raw_status)
    except ValueError:
        return Result.fail(f"{ctx}: neplatný WIP status '{raw_status}'.", "INVALID_STATUS")
    files_res = _parse_path_list(item.get("files", []), f"{ctx}.files")
    if files_res.is_fail:
        return Result.fail(files_res.error or "Neplatné súbory.", files_res.error_code or "INVALID_PATH")
    deps_res = _parse_str_list(item.get("depends_on", []), f"{ctx}.depends_on")
    if deps_res.is_fail:
        return Result.fail(deps_res.error or "Neplatné závislosti.", deps_res.error_code or "INVALID_FIELD")
    priority = item.get("priority", 1)
    if isinstance(priority, bool) or not isinstance(priority, int) or priority < 1:
        return Result.fail(f"{ctx}: pole 'priority' musí byť celé číslo >= 1.", "INVALID_FIELD")
    desc = item.get("description", "")
    last_error = item.get("last_error", "")
    if not isinstance(desc, str) or not isinstance(last_error, str):
        return Result.fail(f"{ctx}: 'description' a 'last_error' musia byť reťazce.", "INVALID_FIELD")
    return Result.ok(
        WipTask(
            task_id=task_id_res.unwrap(),
            title=title_res.unwrap(),
            description=normalize_newlines(desc),
            status=status,
            files=files_res.unwrap(),
            priority=priority,
            depends_on=deps_res.unwrap(),
            last_error=normalize_newlines(last_error),
        )
    )


def _parse_improvement(item: Any, idx: int) -> Result[ImprovementProposal]:
    ctx = f"{KEY_IMPROVEMENTS}[{idx}]"
    if not isinstance(item, dict):
        return Result.fail(f"{ctx}: očakával sa objekt.", "INVALID_FIELD")
    id_res = _require_non_empty_str(item, "proposal_id", ctx)
    title_res = _require_non_empty_str(item, "title", ctx)
    desc_res = _require_non_empty_str(item, "description", ctx)
    for res in (id_res, title_res, desc_res):
        if res.is_fail:
            return Result.fail(res.error or "Chýba pole.", res.error_code or "MISSING_FIELD")
    raw_cat = item.get("category")
    if not isinstance(raw_cat, str):
        return Result.fail(f"{ctx}: chýba alebo je neplatné pole 'category'.", "INVALID_CATEGORY")
    try:
        category = ImprovementCategory(raw_cat.strip().lower())
    except ValueError:
        return Result.fail(f"{ctx}: neplatná kategória '{raw_cat}'.", "INVALID_CATEGORY")
    files_res = _parse_path_list(item.get("files", []), f"{ctx}.files")
    if files_res.is_fail:
        return Result.fail(files_res.error or "Neplatné súbory.", files_res.error_code or "INVALID_PATH")
    accepted = item.get("accepted", False)
    if not isinstance(accepted, bool):
        return Result.fail(f"{ctx}: pole 'accepted' musí byť bool.", "INVALID_FIELD")
    return Result.ok(
        ImprovementProposal(
            proposal_id=id_res.unwrap(),
            title=title_res.unwrap(),
            description=desc_res.unwrap(),
            category=category,
            files=files_res.unwrap(),
            accepted=accepted,
        )
    )


def _parse_question_option(item: Any, ctx: str) -> Result[QuestionOption]:
    if not isinstance(item, dict):
        return Result.fail(f"{ctx}: očakával sa objekt možnosti.", "INVALID_FIELD")
    id_res = _require_non_empty_str(item, "option_id", ctx)
    label_res = _require_non_empty_str(item, "label", ctx)
    if id_res.is_fail:
        return Result.fail(id_res.error or "Chýba option_id.", id_res.error_code or "MISSING_FIELD")
    if label_res.is_fail:
        return Result.fail(label_res.error or "Chýba label.", label_res.error_code or "MISSING_FIELD")
    desc = item.get("description", "")
    if not isinstance(desc, str):
        return Result.fail(f"{ctx}: 'description' musí byť reťazec.", "INVALID_FIELD")
    return Result.ok(QuestionOption(option_id=id_res.unwrap(), label=label_res.unwrap(), description=desc))


def _parse_question_item(item: Any, idx: int) -> Result[QuestionItem]:
    ctx = f"{KEY_QUESTIONNAIRE}.questions[{idx}]"
    if not isinstance(item, dict):
        return Result.fail(f"{ctx}: očakával sa objekt otázky.", "INVALID_FIELD")
    id_res = _require_non_empty_str(item, "question_id", ctx)
    prompt_res = _require_non_empty_str(item, "prompt", ctx)
    if id_res.is_fail:
        return Result.fail(id_res.error or "Chýba question_id.", id_res.error_code or "MISSING_FIELD")
    if prompt_res.is_fail:
        return Result.fail(prompt_res.error or "Chýba prompt.", prompt_res.error_code or "MISSING_FIELD")
    raw_type = item.get("question_type")
    if not isinstance(raw_type, str):
        return Result.fail(f"{ctx}: chýba pole 'question_type'.", "INVALID_QUESTION_TYPE")
    try:
        qtype = QuestionType(raw_type.strip().lower())
    except ValueError:
        return Result.fail(f"{ctx}: neplatný typ otázky '{raw_type}'.", "INVALID_QUESTION_TYPE")
    raw_options = item.get("options", [])
    if not isinstance(raw_options, list):
        return Result.fail(f"{ctx}: pole 'options' musí byť zoznam.", "INVALID_FIELD")
    if qtype in _CHOICE_TYPES and not raw_options:
        return Result.fail(f"{ctx}: výberová otázka vyžaduje neprázdny zoznam možností.", "EMPTY_QUESTION_OPTIONS")
    options: list[QuestionOption] = []
    for opt_idx, raw_opt in enumerate(raw_options):
        opt_res = _parse_question_option(raw_opt, f"{ctx}.options[{opt_idx}]")
        if opt_res.is_fail:
            return Result.fail(opt_res.error or "Neplatná možnosť.", opt_res.error_code or "INVALID_FIELD")
        options.append(opt_res.unwrap())
    required = item.get("required", True)
    if not isinstance(required, bool):
        return Result.fail(f"{ctx}: pole 'required' musí byť bool.", "INVALID_FIELD")
    return Result.ok(
        QuestionItem(
            question_id=id_res.unwrap(),
            prompt=prompt_res.unwrap(),
            question_type=qtype,
            options=tuple(options),
            required=required,
        )
    )


def _parse_questionnaire(raw: Any) -> Result[Questionnaire | None]:
    if raw is None:
        return Result.ok(None)
    if not isinstance(raw, dict):
        return Result.fail(f"{KEY_QUESTIONNAIRE}: očakával sa objekt.", "INVALID_FIELD")
    id_res = _require_non_empty_str(raw, "questionnaire_id", KEY_QUESTIONNAIRE)
    title_res = _require_non_empty_str(raw, "title", KEY_QUESTIONNAIRE)
    if id_res.is_fail:
        return Result.fail(id_res.error or "Chýba questionnaire_id.", id_res.error_code or "MISSING_FIELD")
    if title_res.is_fail:
        return Result.fail(title_res.error or "Chýba title.", title_res.error_code or "MISSING_FIELD")
    raw_questions = raw.get("questions", [])
    if not isinstance(raw_questions, list):
        return Result.fail(f"{KEY_QUESTIONNAIRE}.questions: očakával sa zoznam.", "INVALID_FIELD")
    questions: list[QuestionItem] = []
    for idx, raw_q in enumerate(raw_questions):
        q_res = _parse_question_item(raw_q, idx)
        if q_res.is_fail:
            return Result.fail(q_res.error or "Neplatná otázka.", q_res.error_code or "INVALID_QUESTION_TYPE")
        questions.append(q_res.unwrap())
    return Result.ok(
        Questionnaire(questionnaire_id=id_res.unwrap(), title=title_res.unwrap(), questions=tuple(questions))
    )


def _parse_list_section[T](data: dict[str, Any], key: str, parser: Any, required: bool = False) -> Result[tuple[T, ...]]:
    if key not in data:
        if required:
            return Result.fail(f"Chýba povinné pole '{key}'.", "MISSING_FIELD")
        return Result.ok(())
    raw = data[key]
    if not isinstance(raw, list):
        return Result.fail(f"Pole '{key}' musí byť zoznam.", "INVALID_FIELD")
    items: list[T] = []
    for idx, entry in enumerate(raw):
        parsed = parser(entry, idx)
        if parsed.is_fail:
            return Result.fail(parsed.error or "Chyba položky.", parsed.error_code or "INVALID_FIELD")
        items.append(parsed.unwrap())
    return Result.ok(tuple(items))


def _normalize_aliases(raw: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(raw)
    for alias, canonical in _KEY_ALIASES.items():
        if canonical not in normalized and alias in normalized:
            normalized[canonical] = normalized.pop(alias)
    return normalized


def parse_ai_response(raw_text: str) -> Result[ParsedAiResponse]:
    """Extrahuje a striktne sparsuje JSON odpoveď AI na typované DTO objekty."""
    if not isinstance(raw_text, str) or not raw_text.strip():
        return Result.fail("Vstupná odpoveď AI je prázdna.", "EMPTY_RESPONSE")
    try:
        data = _normalize_aliases(parse_json_object(raw_text))
    except ValueError as exc:
        return Result.fail(str(exc), "INVALID_JSON")
    edits_res: Result[tuple[PatchOperation, ...]] = _parse_list_section(data, KEY_EDITS, _parse_edit, required=True)
    if edits_res.is_fail:
        return Result.fail(edits_res.error or "Neplatné edits.", edits_res.error_code or "INVALID_FIELD")
    wip_res: Result[tuple[WipTask, ...]] = _parse_list_section(data, KEY_WIP_UPDATES, _parse_wip_task)
    if wip_res.is_fail:
        return Result.fail(wip_res.error or "Neplatné wip_updates.", wip_res.error_code or "INVALID_FIELD")
    imp_res: Result[tuple[ImprovementProposal, ...]] = _parse_list_section(data, KEY_IMPROVEMENTS, _parse_improvement)
    if imp_res.is_fail:
        return Result.fail(imp_res.error or "Neplatné improvements.", imp_res.error_code or "INVALID_CATEGORY")
    tests_res = _parse_str_list(data.get(KEY_TEST_TARGETS, []), KEY_TEST_TARGETS)
    if tests_res.is_fail:
        return Result.fail(tests_res.error or "Neplatné test_targets.", tests_res.error_code or "INVALID_FIELD")
    need_res = _parse_path_list(data.get(KEY_NEED_FILES, []), KEY_NEED_FILES)
    if need_res.is_fail:
        return Result.fail(need_res.error or "Neplatné need_files.", need_res.error_code or "INVALID_PATH")
    q_res = _parse_questionnaire(data.get(KEY_QUESTIONNAIRE))
    if q_res.is_fail:
        return Result.fail(q_res.error or "Neplatný dotazník.", q_res.error_code or "INVALID_QUESTION_TYPE")
    tldr = data.get(KEY_OVERVIEW_TLDR)
    if tldr is not None and not isinstance(tldr, str):
        return Result.fail(f"Pole '{KEY_OVERVIEW_TLDR}' musí byť reťazec alebo null.", "INVALID_FIELD")
    return Result.ok(
        ParsedAiResponse(
            edits=edits_res.unwrap(),
            wip_updates=wip_res.unwrap(),
            test_targets=tests_res.unwrap(),
            need_files=need_res.unwrap(),
            improvements=imp_res.unwrap(),
            questionnaire=q_res.unwrap(),
            overview_tldr=normalize_newlines(tldr).strip() if isinstance(tldr, str) else None,
            raw_text=raw_text,
        )
    )
