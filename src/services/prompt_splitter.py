from __future__ import annotations
#FP: [V3|svc:C] | Token splitter rozdeľujúci hlavičku a súbory do prompt1.txt .. promptN.txt v prísnom poradí bez I/O.
#FD: id=svc.prompt_splitter | trigger=split_budgeted_prompt | input=header_sections,source_files,suffix_sections | outputs=Result[SplitPromptBundle]

from collections.abc import Sequence
from dataclasses import dataclass

from src.domain.constants import (
    MAX_FILES,
    PROMPT_HARD_MAX_TOKENS,
    PROMPT_MAX_ATTACHMENTS,
    PROMPT_TARGET_TOKENS,
)
from src.domain.result import Result
from src.utils.path_utils import validate_relative_path
from src.utils.text_utils import normalize_newlines
from src.utils.token_utils import DEFAULT_CHARS_PER_TOKEN, estimate_tokens

SECTION_SEPARATOR: str = "\n\n"


@dataclass(frozen=True, slots=True)
class PromptSourceFile:
    rel_path: str
    content: str


@dataclass(frozen=True, slots=True)
class PromptPart:
    filename: str
    index: int
    content: str
    token_count: int
    included_files: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SplitPromptBundle:
    parts: tuple[PromptPart, ...]
    total_tokens: int
    max_tokens_per_file: int
    max_files: int


def format_part_filename(index: int, max_files: int = MAX_FILES) -> str:
    if index < 1:
        raise ValueError("Index časti musí byť aspoň 1.")
    return f"prompt_{index:0{max(2, len(str(max_files)))}d}.txt"


def _format_source_block(rel_path: str, content: str) -> str:
    return f"## - {rel_path}\n{normalize_newlines(content).rstrip()}"


def _split_text_by_lines(text: str, max_tokens: int, chars_per_token: float) -> list[str]:
    chunks: list[str] = []
    current: list[str] = []
    for line in normalize_newlines(text).splitlines():
        candidate = "\n".join([*current, line]) if current else line
        if current and estimate_tokens(candidate, chars_per_token) > max_tokens:
            chunks.append("\n".join(current))
            current = [line]
        else:
            current.append(line)
    if current:
        chunks.append("\n".join(current))
    return chunks


def split_header_by_sections(
    sections: Sequence[str],
    max_tokens_per_part: int = PROMPT_TARGET_TOKENS,
    chars_per_token: float = DEFAULT_CHARS_PER_TOKEN,
) -> list[str]:
    chunks: list[str] = []
    current = ""
    for raw_section in sections:
        sec = normalize_newlines(raw_section).strip()
        if not sec:
            continue
        if estimate_tokens(sec, chars_per_token) > max_tokens_per_part:
            if current:
                chunks.append(current)
                current = ""
            chunks.extend(_split_text_by_lines(sec, max_tokens_per_part, chars_per_token))
            continue
        candidate = f"{current}{SECTION_SEPARATOR}{sec}" if current else sec
        if current and estimate_tokens(candidate, chars_per_token) > max_tokens_per_part:
            chunks.append(current)
            current = sec
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def split_file_by_lines(
    rel_path: str,
    content: str,
    max_tokens_per_part: int = PROMPT_TARGET_TOKENS,
    chars_per_token: float = DEFAULT_CHARS_PER_TOKEN,
) -> Result[list[tuple[str, str]]]:
    try:
        norm_path = validate_relative_path(rel_path)
    except ValueError as exc:
        return Result.fail(f"Neplatná cesta súboru '{rel_path}': {exc}", "INVALID_FILE_PATH")
    whole = _format_source_block(norm_path, content)
    if estimate_tokens(whole, chars_per_token) <= max_tokens_per_part:
        return Result.ok([(norm_path, whole)])
    lines = normalize_newlines(content).rstrip("\n").split("\n")
    total, start, blocks = len(lines), 0, []
    while start < total:
        end = start
        while end < total:
            cand = f"## - {norm_path} (riadky {start + 1}-{end + 1} z {total})\n" + "\n".join(lines[start:end + 1])
            if end > start and estimate_tokens(cand, chars_per_token) > max_tokens_per_part:
                break
            end += 1
        final_end = max(start + 1, end)
        block = f"## - {norm_path} (riadky {start + 1}-{final_end} z {total})\n" + "\n".join(lines[start:final_end])
        blocks.append((f"{norm_path}:{start + 1}-{final_end}", block))
        start = final_end
    return Result.ok(blocks)


def _pack_ordered_blocks(
    header_chunks: list[str],
    file_blocks: list[tuple[str, str]],
    suffix_sections: Sequence[str],
    target_tokens: int,
    hard_max_tokens: int,
    chars_per_token: float,
) -> list[tuple[str, tuple[str, ...]]]:
    parts: list[tuple[str, list[str]]] = [(c, []) for c in header_chunks] or [("", [])]
    cur_text, cur_files = parts.pop()
    for label, block in file_blocks:
        candidate = f"{cur_text}{SECTION_SEPARATOR}{block}" if cur_text else block
        limit = target_tokens if cur_text else hard_max_tokens
        if cur_text and estimate_tokens(candidate, chars_per_token) > limit:
            parts.append((cur_text, cur_files))
            cur_text, cur_files = block, [label]
        else:
            cur_text = candidate
            cur_files.append(label)
    suffix = SECTION_SEPARATOR.join(s.strip() for s in suffix_sections if s.strip())
    if suffix:
        candidate = f"{cur_text}{SECTION_SEPARATOR}{suffix}" if cur_text else suffix
        if cur_text and estimate_tokens(candidate, chars_per_token) > hard_max_tokens:
            parts.extend([(cur_text, cur_files), (suffix, [])])
        else:
            parts.append((candidate, cur_files))
    else:
        parts.append((cur_text, cur_files))
    return [(text, tuple(files)) for text, files in parts]


def split_budgeted_prompt(
    header_sections: Sequence[str],
    source_files: Sequence[PromptSourceFile] = (),
    suffix_sections: Sequence[str] = (),
    target_tokens: int = PROMPT_TARGET_TOKENS,
    hard_max_tokens: int = PROMPT_HARD_MAX_TOKENS,
    max_files: int = PROMPT_MAX_ATTACHMENTS,
    chars_per_token: float = DEFAULT_CHARS_PER_TOKEN,
) -> Result[SplitPromptBundle]:
    # FUNCTION-EXCEPTION: part_splitting_algorithm
    if target_tokens <= 0 or hard_max_tokens < target_tokens or max_files <= 0:
        return Result.fail("Neplatné limity pre delenie balíka.", "INVALID_LIMIT")
    header_chunks = split_header_by_sections(header_sections, target_tokens, chars_per_token)
    file_blocks: list[tuple[str, str]] = []
    for src in source_files:
        split_res = split_file_by_lines(src.rel_path, src.content, target_tokens, chars_per_token)
        if split_res.is_fail:
            return Result.fail(split_res.error or "Chyba delenia súboru.", split_res.error_code or "SPLIT_ERROR")
        file_blocks.extend(split_res.unwrap())
    packed = _pack_ordered_blocks(header_chunks, file_blocks, suffix_sections, target_tokens, hard_max_tokens, chars_per_token)
    if len(packed) > max_files:
        return Result.fail(f"Prekročený maximálny počet prompt súborov ({len(packed)} > {max_files}).", "MAX_FILES_EXCEEDED")
    parts = tuple(
        PromptPart(f"prompt{i}.txt", i, text, estimate_tokens(text, chars_per_token), files)
        for i, (text, files) in enumerate(packed, start=1)
    )
    for part in parts:
        if part.token_count > hard_max_tokens:
            return Result.fail(f"Časť '{part.filename}' prekračuje tvrdý limit tokenov ({part.token_count} > {hard_max_tokens}).", "PART_TOKEN_LIMIT_EXCEEDED")
    return Result.ok(SplitPromptBundle(parts, sum(p.token_count for p in parts), hard_max_tokens, max_files))
