from __future__ import annotations
#FP: [V3|svc:C] | Parser bez-JSON blokového protokolu (#@@) a JSON delty (#!!#) s detekciou TRUNCATED_RESPONSE.
#FD: id=svc.block_parser | triggers=parse_block_response | inputs=raw_text,expected_session,expected_round,applied_rounds | outputs=Result[ParsedBlockResponse]

from collections.abc import Collection
from dataclasses import dataclass
import json
import re
from typing import Final

from src.domain.enums import DeltaQuestionType, IdeaCategory, PatchAction
from src.domain.models_patch import (
    BlockDelta,
    BlockHeader,
    DeltaFileNote,
    DeltaIdea,
    DeltaQuestion,
    DeltaTask,
    ParsedBlockResponse,
    PatchOperation,
)
from src.domain.result import Result

_MAX_IDEAS_PER_ROUND: Final[int] = 2
_FENCE_PREFIX: Final[str] = "~~~~"
_DELTA_MARKER: Final[str] = "#!!#"
_TAG_PREFIX: Final[str] = "#@@ "
_BACKTICK_FENCE_RE: Final[re.Pattern[str]] = re.compile(r"^`{3,}[^`]*$")
_HEADER_PAIR_RE: Final[re.Pattern[str]] = re.compile(
    r"([A-Za-z_][A-Za-z0-9_]*)\s*[:=]\s*(\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)
_HEADER_MODES: Final[frozenset[str]] = frozenset({"WORK", "REPAIR", "PLAN", "AUDIT"})


@dataclass(frozen=True, slots=True)
class _RawHeader:
    session: str
    round: int | None
    mode: str


def _strip_outer_fence(raw_text: str) -> Result[list[str]]:
    lines = raw_text.splitlines()
    if not any(line.strip() for line in lines):
        return Result.fail("Odpoveď je prázdna.", "TRUNCATED_RESPONSE")
    fence_indices = [idx for idx, line in enumerate(lines) if line.lstrip().startswith(_FENCE_PREFIX)]
    if not fence_indices:
        return Result.ok(lines)
    open_idx = fence_indices[0]
    if any(line.strip().startswith("#@@ HEADER") for line in lines[:open_idx]):
        return Result.ok(lines)
    if len(fence_indices) < 2:
        return Result.fail("Neuzavretý vonkajší blok ~~~~.", "TRUNCATED_RESPONSE")
    close_idx = fence_indices[-1]
    return Result.ok(lines[open_idx + 1:close_idx])


def _split_path_and_token(raw_arg: str) -> Result[tuple[str, str]]:
    arg = raw_arg.strip()
    if not arg:
        return Result.fail("Chýba cesta súboru v bloku.", "INVALID_BLOCK")
    if " ::" in arg:
        path_part, token = arg.rsplit(" ::", 1)
        token = token.strip()
        if not path_part.strip() or not token or " " in token:
            return Result.fail(f"Neplatný delimiter v direktíve: {raw_arg}", "INVALID_DELIMITER")
        return Result.ok((path_part.strip(), token))
    return Result.ok((arg, ""))


def _parse_header_line(raw_args: str) -> Result[_RawHeader]:
    pairs: dict[str, str] = {}
    for match in _HEADER_PAIR_RE.finditer(raw_args):
        key = match.group(1).strip().lower()
        value = match.group(2).strip().strip("\"'").strip()
        pairs[key] = value
    remainder = _HEADER_PAIR_RE.sub("", raw_args).strip(" ,;|")
    if remainder:
        if remainder.upper() in _HEADER_MODES and "mode" not in pairs:
            pairs["mode"] = remainder.upper()
        else:
            return Result.fail(f"Neplatný token v #@@ HEADER: {remainder}", "INVALID_HEADER")
    session = pairs.get("session", "").strip()
    raw_round = pairs.get("round", "").strip()
    mode = (pairs.get("mode", "WORK") or "WORK").strip() or "WORK"
    round_val: int | None = None
    if raw_round:
        if not raw_round.isdigit():
            return Result.fail("Hlavička #@@ HEADER vyžaduje session a celé nezáporné round.", "INVALID_HEADER")
        round_val = int(raw_round)
    return Result.ok(_RawHeader(session=session, round=round_val, mode=mode))


def _expected_tag(base: str, token: str) -> str:
    return f"{base} ::{token}" if token else base


def _parse_write_block(lines: list[str], start: int, raw_arg: str) -> Result[tuple[PatchOperation, int]]:
    split_res = _split_path_and_token(raw_arg)
    if split_res.is_fail:
        return Result.fail(split_res.error or "Neplatná WRITE direktíva.", split_res.error_code or "INVALID_BLOCK")
    rel_path, token = split_res.unwrap()
    end_tag = _expected_tag("#@@ END", token)
    for idx in range(start, len(lines)):
        if lines[idx].strip() == end_tag:
            body_lines = lines[start:idx]
            content = "\n".join(body_lines) + ("\n" if body_lines else "")
            op = PatchOperation(action=PatchAction.WRITE, rel_path=rel_path, content=content)
            return Result.ok((op, idx + 1))
    return Result.fail(f"Neuzavretý blok WRITE pre '{rel_path}' (očakáva sa '{end_tag}').", "TRUNCATED_RESPONSE")


def _parse_replace_block(lines: list[str], start: int, raw_arg: str) -> Result[tuple[PatchOperation, int]]:
    split_res = _split_path_and_token(raw_arg)
    if split_res.is_fail:
        return Result.fail(split_res.error or "Neplatná REPLACE direktíva.", split_res.error_code or "INVALID_BLOCK")
    rel_path, token = split_res.unwrap()
    search_tag = _expected_tag("#@@ SEARCH", token)
    with_tag = _expected_tag("#@@ WITH", token)
    end_tag = _expected_tag("#@@ END", token)
    idx = start
    while idx < len(lines) and not lines[idx].strip():
        idx += 1
    if idx >= len(lines) or lines[idx].strip() != search_tag:
        return Result.fail(f"Chýba '{search_tag}' pre REPLACE '{rel_path}'.", "INVALID_BLOCK")
    idx += 1
    with_pos = next((pos for pos in range(idx, len(lines)) if lines[pos].strip() == with_tag), -1)
    if with_pos < 0:
        return Result.fail(f"Chýba '{with_tag}' pre REPLACE '{rel_path}'.", "TRUNCATED_RESPONSE")
    end_pos = next((pos for pos in range(with_pos + 1, len(lines)) if lines[pos].strip() == end_tag), -1)
    if end_pos < 0:
        return Result.fail(f"Chýba '{end_tag}' pre REPLACE '{rel_path}'.", "TRUNCATED_RESPONSE")
    search_lines = lines[idx:with_pos]
    replace_lines = lines[with_pos + 1:end_pos]
    if not search_lines:
        return Result.fail(f"Prázdny SEARCH blok pre '{rel_path}'.", "EMPTY_SEARCH")
    search_text = "\n".join(search_lines) + "\n"
    replace_text = "\n".join(replace_lines) + ("\n" if replace_lines else "")
    op = PatchOperation(action=PatchAction.REPLACE, rel_path=rel_path, search=search_text, replace=replace_text)
    return Result.ok((op, end_pos + 1))


def _parse_blocks(lines: list[str]) -> Result[tuple[_RawHeader, tuple[PatchOperation, ...], int]]:
    # FUNCTION-EXCEPTION: protocol_state_machine
    header: _RawHeader | None = None
    ops: list[PatchOperation] = []
    idx = 0
    while idx < len(lines):
        stripped = lines[idx].strip()
        if not stripped or _BACKTICK_FENCE_RE.match(stripped) or stripped.startswith(_FENCE_PREFIX):
            idx += 1
            continue
        if stripped == _DELTA_MARKER:
            if header is None:
                return Result.fail("Chýba povinná hlavička #@@ HEADER.", "INVALID_HEADER")
            return Result.ok((header, tuple(ops), idx + 1))
        if not stripped.startswith(_TAG_PREFIX):
            if header is None:
                idx += 1
                continue
            return Result.fail(f"Neočakávaný riadok mimo bloku: {stripped[:60]}", "INVALID_BLOCK")
        parts = stripped[len(_TAG_PREFIX):].split(None, 1)
        cmd = parts[0]
        arg = parts[1] if len(parts) > 1 else ""
        if cmd == "HEADER":
            if header is not None:
                return Result.fail("Duplicitná hlavička #@@ HEADER.", "INVALID_HEADER")
            res = _parse_header_line(arg)
            if res.is_fail:
                return Result.fail(res.error or "Neplatná hlavička.", res.error_code or "INVALID_HEADER")
            header = res.unwrap()
            idx += 1
        elif header is None:
            return Result.fail(f"Operácia #@@ {cmd} pred hlavičkou #@@ HEADER.", "INVALID_HEADER")
        elif cmd == "WRITE":
            res_w = _parse_write_block(lines, idx + 1, arg)
            if res_w.is_fail:
                return Result.fail(res_w.error or "Neplatný WRITE.", res_w.error_code or "INVALID_BLOCK")
            op, idx = res_w.unwrap()
            ops.append(op)
        elif cmd == "REPLACE":
            res_r = _parse_replace_block(lines, idx + 1, arg)
            if res_r.is_fail:
                return Result.fail(res_r.error or "Neplatný REPLACE.", res_r.error_code or "INVALID_BLOCK")
            op, idx = res_r.unwrap()
            ops.append(op)
        elif cmd == "DELETE":
            if not arg.strip():
                return Result.fail("Chýba cesta v direktíve #@@ DELETE.", "INVALID_BLOCK")
            ops.append(PatchOperation(action=PatchAction.DELETE, rel_path=arg.strip()))
            idx += 1
        else:
            return Result.fail(f"Neznáma značka bloku: #@@ {cmd}", "INVALID_BLOCK")
    return Result.fail("Chýba oddeľovač JSON delty '#!!#'.", "TRUNCATED_RESPONSE")


def _parse_str_list(raw: object, field_name: str) -> Result[tuple[str, ...]]:
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        return Result.fail(f"Pole '{field_name}' v delte musí byť zoznam reťazcov.", "INVALID_DELTA")
    return Result.ok(tuple(raw))


def _parse_tasks(raw: object) -> Result[tuple[DeltaTask, ...]]:
    if not isinstance(raw, list):
        return Result.fail("Pole 'tasks' musí byť zoznam.", "INVALID_DELTA")
    tasks: list[DeltaTask] = []
    for item in raw:
        if not isinstance(item, dict):
            return Result.fail("Položka v 'tasks' musí byť objekt.", "INVALID_DELTA")
        tid, title_raw, status = item.get("id"), item.get("title"), item.get("status")
        if not isinstance(tid, str) or not tid.strip() or not isinstance(status, str) or not status.strip():
            return Result.fail("Úloha v 'tasks' vyžaduje id a status (title je povinné len pri novej úlohe).", "INVALID_DELTA")
        title = title_raw.strip() if isinstance(title_raw, str) else ""
        files_res = _parse_str_list(item.get("files", []), "tasks.files")
        if files_res.is_fail:
            return Result.fail(files_res.error or "Neplatné súbory úlohy.", "INVALID_DELTA")
        tasks.append(DeltaTask(
            id=tid, title=title, status=status, parent=str(item.get("parent", "")),
            done_criteria=str(item.get("done_criteria", "")), files=files_res.unwrap(), note=str(item.get("note", "")),
        ))
    return Result.ok(tuple(tasks))


def _parse_file_notes(raw: object) -> Result[tuple[DeltaFileNote, ...]]:
    if not isinstance(raw, list):
        return Result.fail("Pole 'file_notes' musí byť zoznam.", "INVALID_DELTA")
    notes: list[DeltaFileNote] = []
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str) or not isinstance(item.get("note"), str):
            return Result.fail("Položka 'file_notes' vyžaduje path a note.", "INVALID_DELTA")
        notes.append(DeltaFileNote(path=item["path"], note=item["note"]))
    return Result.ok(tuple(notes))


_QUESTION_TYPE_ALIASES: Final[dict[str, str]] = {
    "single_choice": "single",
    "multiple_choice": "multiple",
    "boolean": "yes_no",
}


def _parse_questions(raw: object) -> Result[tuple[DeltaQuestion, ...]]:
    if not isinstance(raw, list):
        return Result.fail("Pole 'questions' musí byť zoznam.", "INVALID_DELTA")
    items: list[DeltaQuestion] = []
    for entry in raw:
        if not isinstance(entry, dict):
            return Result.fail("Položka 'questions' musí byť objekt.", "INVALID_DELTA")
        qid = entry.get("id")
        text = entry.get("question") or entry.get("prompt") or entry.get("text")
        opts_res = _parse_str_list(entry.get("options", []), "questions.options")
        if opts_res.is_fail:
            return Result.fail(opts_res.error or "Neplatné options otázky.", "INVALID_DELTA")
        options = opts_res.unwrap()
        qtype_raw = entry.get("type")
        if not isinstance(qtype_raw, str) or not qtype_raw.strip():
            qtype_raw = "single" if options else "yes_no"
        norm_type = _QUESTION_TYPE_ALIASES.get(qtype_raw.strip().lower(), qtype_raw.strip().lower())
        if not isinstance(qid, str) or not qid.strip() or not isinstance(text, str) or not text.strip():
            return Result.fail("Otázka vyžaduje id a question (type: single|multiple|yes_no).", "INVALID_DELTA")
        try:
            qtype = DeltaQuestionType(norm_type)
        except ValueError:
            return Result.fail(f"Neplatný typ otázky: {qtype_raw}", "INVALID_DELTA")
        if qtype in (DeltaQuestionType.SINGLE, DeltaQuestionType.MULTIPLE) and (
            not options or any(not opt.strip() for opt in options)
        ):
            return Result.fail(
                f"Otázka '{qid}' typu '{qtype.value}' vyžaduje neprázdne options.",
                "INVALID_DELTA",
            )
        items.append(DeltaQuestion(id=qid, question=text, question_type=qtype, options=options))
    return Result.ok(tuple(items))


def _parse_ideas(raw: object) -> Result[tuple[DeltaIdea, ...]]:
    if not isinstance(raw, list):
        return Result.fail("Pole 'ideas' musí byť zoznam.", "INVALID_DELTA")
    if len(raw) > _MAX_IDEAS_PER_ROUND:
        return Result.fail(f"Prekročený limit nápadov za kolo ({len(raw)} > {_MAX_IDEAS_PER_ROUND}).", "TOO_MANY_IDEAS")
    items: list[DeltaIdea] = []
    for entry in raw:
        if not isinstance(entry, dict):
            return Result.fail("Položka 'ideas' musí byť objekt.", "INVALID_DELTA")
        cat_raw = entry.get("category")
        title = entry.get("title")
        if not isinstance(cat_raw, str) or not isinstance(title, str) or not title.strip():
            return Result.fail("Nápad vyžaduje category a neprázdny title.", "INVALID_DELTA")
        try:
            category = IdeaCategory(cat_raw)
        except ValueError:
            return Result.fail(f"Neplatná kategória nápadu: {cat_raw}", "INVALID_DELTA")
        items.append(DeltaIdea(category=category, title=title, description=str(entry.get("description", ""))))
    return Result.ok(tuple(items))


def _parse_json_delta(raw_json: str) -> Result[BlockDelta]:
    # FUNCTION-EXCEPTION: delta_schema_validation
    delta_lines = raw_json.splitlines()
    while delta_lines and (not delta_lines[0].strip() or _BACKTICK_FENCE_RE.match(delta_lines[0].strip())):
        delta_lines.pop(0)
    while delta_lines and (not delta_lines[-1].strip() or _BACKTICK_FENCE_RE.match(delta_lines[-1].strip())):
        delta_lines.pop()
    stripped = "\n".join(delta_lines).strip()
    if not stripped:
        return Result.fail("Prázdna JSON delta za '#!!#'.", "TRUNCATED_RESPONSE")
    brace_pos = stripped.find("{")
    if brace_pos >= 0:
        try:
            payload, _end = json.JSONDecoder().raw_decode(stripped[brace_pos:])
        except json.JSONDecodeError as exc:
            return Result.fail(f"Neplatná alebo neuzavretá JSON delta: {exc}", "TRUNCATED_RESPONSE")
    else:
        try:
            payload = json.loads(stripped)
        except json.JSONDecodeError as exc:
            return Result.fail(f"Neplatná alebo neuzavretá JSON delta: {exc}", "TRUNCATED_RESPONSE")
    if not isinstance(payload, dict):
        return Result.fail("JSON delta musí byť objekt.", "INVALID_DELTA")
    session = payload.get("session")
    round_no = payload.get("round")
    summary = payload.get("summary")
    if not isinstance(session, str) or not session.strip():
        return Result.fail("V delte chýba povinné pole 'session'.", "INVALID_DELTA")
    if not isinstance(round_no, int) or isinstance(round_no, bool) or round_no < 0:
        return Result.fail("V delte chýba platné celé číslo 'round'.", "INVALID_DELTA")
    if not isinstance(summary, str) or not summary.strip():
        return Result.fail("V delte chýba povinné pole 'summary'.", "INVALID_DELTA")
    tasks_r = _parse_tasks(payload.get("tasks", []))
    notes_r = _parse_file_notes(payload.get("file_notes", []))
    lessons_r = _parse_str_list(payload.get("lessons", []), "lessons")
    questions_r = _parse_questions(payload.get("questions", []))
    ideas_r = _parse_ideas(payload.get("ideas", []))
    need_r = _parse_str_list(payload.get("need_files", []), "need_files")
    tests_r = _parse_str_list(payload.get("tests", []), "tests")
    for sub in (tasks_r, notes_r, lessons_r, questions_r, ideas_r, need_r, tests_r):
        if sub.is_fail:
            return Result.fail(sub.error or "Neplatná JSON delta.", sub.error_code or "INVALID_DELTA")
    return Result.ok(BlockDelta(
        session=session.strip(),
        round=round_no,
        summary=summary.strip(),
        tasks=tasks_r.unwrap(),
        file_notes=notes_r.unwrap(),
        lessons=lessons_r.unwrap(),
        questions=questions_r.unwrap(),
        ideas=ideas_r.unwrap(),
        need_files=need_r.unwrap(),
        tests=tests_r.unwrap(),
    ))


def _validate_session_round(
    header: BlockHeader,
    delta: BlockDelta,
    expected_session: str | None,
    expected_round: int | None,
    applied_rounds: Collection[int],
) -> Result[None]:
    if header.session != delta.session:
        return Result.fail("Nezhoda session medzi hlavičkou a JSON deltou.", "SESSION_MISMATCH")
    if header.round != delta.round:
        return Result.fail("Nezhoda round medzi hlavičkou a JSON deltou.", "ROUND_MISMATCH")
    if expected_session is not None and delta.session != expected_session:
        return Result.fail(
            f"Očakávaná session '{expected_session}', prijatá '{delta.session}'.",
            "SESSION_MISMATCH",
        )
    if expected_round is not None and delta.round != expected_round:
        return Result.fail(
            f"Očakávaný round {expected_round}, prijatý {delta.round}.",
            "ROUND_MISMATCH",
        )
    if delta.round in applied_rounds:
        return Result.fail(f"Round {delta.round} už bol aplikovaný.", "DUPLICATE_ROUND")
    return Result.ok(None)


def parse_block_response(
    raw_text: str,
    *,
    expected_session: str | None = None,
    expected_round: int | None = None,
    applied_rounds: Collection[int] = (),
) -> Result[ParsedBlockResponse]:
    """Spracuje kompletnú bez-JSON blokovú odpoveď a vráti typované DTO."""
    fence_res = _strip_outer_fence(raw_text)
    if fence_res.is_fail:
        return Result.fail(fence_res.error or "Neplatný rámec.", fence_res.error_code or "TRUNCATED_RESPONSE")
    body_lines = fence_res.unwrap()
    blocks_res = _parse_blocks(body_lines)
    if blocks_res.is_fail:
        return Result.fail(blocks_res.error or "Neplatný blok.", blocks_res.error_code or "INVALID_BLOCK")
    raw_header, operations, delta_start = blocks_res.unwrap()
    delta_res = _parse_json_delta("\n".join(body_lines[delta_start:]))
    if delta_res.is_fail:
        return Result.fail(delta_res.error or "Neplatná delta.", delta_res.error_code or "INVALID_DELTA")
    delta = delta_res.unwrap()
    eff_session = raw_header.session or delta.session
    eff_round = raw_header.round if raw_header.round is not None else delta.round
    header = BlockHeader(session=eff_session, round=eff_round, mode=raw_header.mode)
    chk_res = _validate_session_round(header, delta, expected_session, expected_round, applied_rounds)
    if chk_res.is_fail:
        return Result.fail(chk_res.error or "Nezhoda session/round.", chk_res.error_code or "SESSION_MISMATCH")
    return Result.ok(ParsedBlockResponse(header=header, operations=operations, delta=delta, raw_text=raw_text))
