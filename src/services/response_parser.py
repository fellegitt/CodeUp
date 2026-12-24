from __future__ import annotations
#FP: [V3|svc:C] | Striktne typovaný parser JSON odpovede AI na DTOs s validáciou ciest, kategórií a dotazníka.
#FD: id=svc.response_parser | triggers=parse_ai_response | inputs=raw_text:str | outputs=Result[ParsedAiResponse]

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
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


def _fail_from[T](res: Result[Any], msg: str, code: str) -> Result[T]:
    return Result.fail(res.error or msg, res.error_code or code)


def _req_str(data: dict[str, Any], key: str, ctx: str) -> Result[str]:
    val = data.get(key)
    if not isinstance(val, str) or not val.strip():
        return Result.fail(f"{ctx}: pole '{key}' musí byť neprázdny reťazec.", "MISSING_FIELD")
    return Result.ok(normalize_newlines(val).strip())


def _parse_enum[E: Enum](raw: Any, cls: type[E], ctx: str, field: str, code: str) -> Result[E]:
    if not isinstance(raw, str):
        return Result.fail(f"{ctx}: pole '{field}' musí byť reťazec.", code)
    try:
        return Result.ok(cls(raw.strip().lower()))
    except ValueError:
        return Result.fail(f"{ctx}: neplatná hodnota '{raw}' pre '{field}'.", code)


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
    out: list[str] = []
    for idx, item in enumerate(raw):
        res = _parse_rel_path(item, f"{ctx}[{idx}]")
        if res.is_fail:
            return _fail_from(res, "Neplatná cesta.", "INVALID_PATH")
        out.append(res.unwrap())
    return Result.ok(tuple(out))


def _parse_str_list(raw: Any, ctx: str) -> Result[tuple[str, ...]]:
    if not isinstance(raw, list):
        return Result.fail(f"{ctx}: očakával sa zoznam reťazcov.", "INVALID_FIELD")
    out: list[str] = []
    for idx, entry in enumerate(raw):
        if not isinstance(entry, str) or not entry.strip():
            return Result.fail(f"{ctx}[{idx}]: položka musí byť neprázdny reťazec.", "INVALID_FIELD")
        out.append(normalize_newlines(entry).strip())
    return Result.ok(tuple(out))


def _parse_edit(item: Any, idx: int) -> Result[PatchOperation]:
    ctx = f"{KEY_EDITS}[{idx}]"
    if not isinstance(item, dict):
        return Result.fail(f"{ctx}: očakával sa objekt.", "INVALID_FIELD")
    act_res = _parse_enum(item.get("action"), PatchAction, ctx, "action", "INVALID_ACTION")
    path_res = _parse_rel_path(item.get("rel_path") if "rel_path" in item else item.get("path"), ctx)
    if act_res.is_fail or path_res.is_fail:
        return _fail_from(act_res if act_res.is_fail else path_res, "Neplatná úprava.", "INVALID_FIELD")
    action, rel_path = act_res.unwrap(), path_res.unwrap()
    if action == PatchAction.WRITE:
        content = item.get("content")
        if not isinstance(content, str):
            return Result.fail(f"{ctx}: akcia 'write' vyžaduje textové pole 'content'.", "MISSING_FIELD")
        return Result.ok(PatchOperation(action=action, rel_path=rel_path, content=normalize_newlines(content)))
    if action == PatchAction.REPLACE:
        search, replace = item.get("search"), item.get("replace")
        if not isinstance(search, str) or not search or not isinstance(replace, str):
            return Result.fail(f"{ctx}: akcia 'replace' vyžaduje neprázdne 'search' a textové 'replace'.", "MISSING_FIELD")
        return Result.ok(PatchOperation(action=action, rel_path=rel_path, search=normalize_newlines(search), replace=normalize_newlines(replace)))
    return Result.ok(PatchOperation(action=action, rel_path=rel_path))


def _parse_wip_task(item: Any, idx: int) -> Result[WipTask]:
    ctx = f"{KEY_WIP_UPDATES}[{idx}]"
    if not isinstance(item, dict):
        return Result.fail(f"{ctx}: očakával sa objekt.", "INVALID_FIELD")
    tid, title = _req_str(item, "task_id", ctx), _req_str(item, "title", ctx)
    status_res = _parse_enum(item.get("status", WipStatus.TODO.value), WipStatus, ctx, "status", "INVALID_STATUS")
    files_res = _parse_path_list(item.get("files", []), f"{ctx}.files")
    deps_res = _parse_str_list(item.get("depends_on", []), f"{ctx}.depends_on")
    for res in (tid, title, status_res, files_res, deps_res):
        if res.is_fail:
            return _fail_from(res, "Neplatná WIP úloha.", "INVALID_FIELD")
    prio, desc, err = item.get("priority", 1), item.get("description", ""), item.get("last_error", "")
    if isinstance(prio, bool) or not isinstance(prio, int) or prio < 1:
        return Result.fail(f"{ctx}: pole 'priority' musí byť celé číslo >= 1.", "INVALID_FIELD")
    if not isinstance(desc, str) or not isinstance(err, str):
        return Result.fail(f"{ctx}: 'description' a 'last_error' musia byť reťazce.", "INVALID_FIELD")
    return Result.ok(WipTask(
        tid.unwrap(), title.unwrap(), normalize_newlines(desc), status_res.unwrap(),
        files_res.unwrap(), prio, deps_res.unwrap(), normalize_newlines(err),
    ))


def _parse_improvement(item: Any, idx: int) -> Result[ImprovementProposal]:
    ctx = f"{KEY_IMPROVEMENTS}[{idx}]"
    if not isinstance(item, dict):
        return Result.fail(f"{ctx}: očakával sa objekt.", "INVALID_FIELD")
    pid, title, desc = _req_str(item, "proposal_id", ctx), _req_str(item, "title", ctx), _req_str(item, "description", ctx)
    cat_res = _parse_enum(item.get("category"), ImprovementCategory, ctx, "category", "INVALID_CATEGORY")
    files_res = _parse_path_list(item.get("files", []), f"{ctx}.files")
    for res in (pid, title, desc, cat_res, files_res):
        if res.is_fail:
            return _fail_from(res, "Neplatný návrh.", "INVALID_FIELD")
    accepted = item.get("accepted", False)
    if not isinstance(accepted, bool):
        return Result.fail(f"{ctx}: pole 'accepted' musí byť bool.", "INVALID_FIELD")
    return Result.ok(ImprovementProposal(pid.unwrap(), title.unwrap(), desc.unwrap(), cat_res.unwrap(), files_res.unwrap(), accepted))


def _parse_question_option(item: Any, idx: int) -> Result[QuestionOption]:
    ctx = f"{KEY_QUESTIONNAIRE}.options[{idx}]"
    if not isinstance(item, dict):
        return Result.fail(f"{ctx}: očakával sa objekt možnosti.", "INVALID_FIELD")
    oid, label = _req_str(item, "option_id", ctx), _req_str(item, "label", ctx)
    if oid.is_fail or label.is_fail:
        return _fail_from(oid if oid.is_fail else label, "Neplatná možnosť.", "MISSING_FIELD")
    desc = item.get("description", "")
    if not isinstance(desc, str):
        return Result.fail(f"{ctx}: 'description' musí byť reťazec.", "INVALID_FIELD")
    return Result.ok(QuestionOption(option_id=oid.unwrap(), label=label.unwrap(), description=desc))


def _parse_question_item(item: Any, idx: int) -> Result[QuestionItem]:
    ctx = f"{KEY_QUESTIONNAIRE}.questions[{idx}]"
    if not isinstance(item, dict):
        return Result.fail(f"{ctx}: očakával sa objekt otázky.", "INVALID_FIELD")
    qid, prompt = _req_str(item, "question_id", ctx), _req_str(item, "prompt", ctx)
    qtype = _parse_enum(item.get("question_type"), QuestionType, ctx, "question_type", "INVALID_QUESTION_TYPE")
    opts_res = _parse_list_section(item, "options", _parse_question_option)
    for res in (qid, prompt, qtype, opts_res):
        if res.is_fail:
            return _fail_from(res, "Neplatná otázka.", "INVALID_FIELD")
    if qtype.unwrap() in _CHOICE_TYPES and not opts_res.unwrap():
        return Result.fail(f"{ctx}: výberová otázka vyžaduje neprázdny zoznam možností.", "EMPTY_QUESTION_OPTIONS")
    required = item.get("required", True)
    if not isinstance(required, bool):
        return Result.fail(f"{ctx}: pole 'required' musí byť bool.", "INVALID_FIELD")
    return Result.ok(QuestionItem(qid.unwrap(), prompt.unwrap(), qtype.unwrap(), opts_res.unwrap(), required))


def _parse_questionnaire(raw: Any) -> Result[Questionnaire | None]:
    if raw is None:
        return Result.ok(None)
    if not isinstance(raw, dict):
        return Result.fail(f"{KEY_QUESTIONNAIRE}: očakával sa objekt.", "INVALID_FIELD")
    qid, title = _req_str(raw, "questionnaire_id", KEY_QUESTIONNAIRE), _req_str(raw, "title", KEY_QUESTIONNAIRE)
    qs_res = _parse_list_section(raw, "questions", _parse_question_item)
    for res in (qid, title, qs_res):
        if res.is_fail:
            return _fail_from(res, "Neplatný dotazník.", "INVALID_QUESTION_TYPE")
    return Result.ok(Questionnaire(qid.unwrap(), title.unwrap(), qs_res.unwrap()))


def _parse_list_section[T](
    data: dict[str, Any], key: str, parser: Callable[[Any, int], Result[T]], required: bool = False
) -> Result[tuple[T, ...]]:
    if key not in data:
        return Result.fail(f"Chýba povinné pole '{key}'.", "MISSING_FIELD") if required else Result.ok(())
    raw = data[key]
    if not isinstance(raw, list):
        return Result.fail(f"Pole '{key}' musí byť zoznam.", "INVALID_FIELD")
    items: list[T] = []
    for idx, entry in enumerate(raw):
        parsed = parser(entry, idx)
        if parsed.is_fail:
            return _fail_from(parsed, "Chyba položky.", "INVALID_FIELD")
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
    edits = _parse_list_section(data, KEY_EDITS, _parse_edit, required=True)
    wips = _parse_list_section(data, KEY_WIP_UPDATES, _parse_wip_task)
    imps = _parse_list_section(data, KEY_IMPROVEMENTS, _parse_improvement)
    tests = _parse_str_list(data.get(KEY_TEST_TARGETS, []), KEY_TEST_TARGETS)
    needs = _parse_path_list(data.get(KEY_NEED_FILES, []), KEY_NEED_FILES)
    quest = _parse_questionnaire(data.get(KEY_QUESTIONNAIRE))
    for res in (edits, wips, imps, tests, needs, quest):
        if res.is_fail:
            return _fail_from(res, "Neplatná AI odpoveď.", "INVALID_FIELD")
    tldr = data.get(KEY_OVERVIEW_TLDR)
    if tldr is not None and not isinstance(tldr, str):
        return Result.fail(f"Pole '{KEY_OVERVIEW_TLDR}' musí byť reťazec alebo null.", "INVALID_FIELD")
    return Result.ok(ParsedAiResponse(
        edits=edits.unwrap(), wip_updates=wips.unwrap(), test_targets=tests.unwrap(),
        need_files=needs.unwrap(), improvements=imps.unwrap(), questionnaire=quest.unwrap(),
        overview_tldr=normalize_newlines(tldr).strip() if isinstance(tldr, str) else None, raw_text=raw_text,
    ))
