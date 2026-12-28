from __future__ import annotations
#FP: [V3|svc:C] | Token splitter rozdeľujúci hlavičku a súbory do prompt_01.txt .. prompt_N.txt bez ZIP a bez I/O.
#FD: id=svc.prompt_splitter | trigger=split_prompt | input=header,source_files,limits | output=Result[SplitPromptBundle]
#FD: id=svc.prompt_splitter.validate | trigger=check_limits | input=files,tokens | output=Result[None]

from dataclasses import dataclass

from collections.abc import Sequence

from src.domain.constants import (
    MAX_FILES,
    MAX_TOKENS_PER_FILE,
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
    """Zdrojový súbor určený na zabalenie do častí promptu."""

    rel_path: str
    content: str


@dataclass(frozen=True, slots=True)
class PromptPart:
    """Jeden vygenerovaný výstupný súbor prompt_XX.txt."""

    filename: str
    index: int
    content: str
    token_count: int
    included_files: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SplitPromptBundle:
    """Kompletný výsledok rozdelenia promptu do očíslovaných častí."""

    parts: tuple[PromptPart, ...]
    total_tokens: int
    max_tokens_per_file: int
    max_files: int


@dataclass(frozen=True, slots=True)
class PackBudgetEstimate:
    """Živý odhad tokenového rozpočtu, počtu častí prompt_XX a varovaní limitov."""

    total_tokens: int
    header_tokens: int
    files_tokens: int
    estimated_parts: int
    max_tokens_per_file: int
    max_files: int
    warnings: tuple[str, ...] = ()
    exceeds_limits: bool = False


def format_part_filename(index: int, max_files: int = MAX_FILES) -> str:
    """Naformátuje deterministický názov časti prompt_01.txt .. prompt_N.txt."""
    if index < 1:
        raise ValueError("Index časti musí byť aspoň 1.")
    width = max(2, len(str(max_files)))
    return f"prompt_{index:0{width}d}.txt"


def _format_source_block(rel_path: str, content: str) -> str:
    clean_content = normalize_newlines(content).rstrip()
    return f"## - {rel_path}\n{clean_content}"


def _validate_limits(
    max_tokens_per_file: int,
    max_files: int,
    chars_per_token: float,
) -> Result[None]:
    if max_tokens_per_file <= 0:
        return Result.fail("Limit max_tokens_per_file musí byť kladné číslo.", error_code="INVALID_TOKEN_LIMIT")
    if max_files <= 0:
        return Result.fail("Limit max_files musí byť kladné číslo.", error_code="INVALID_MAX_FILES")
    if chars_per_token <= 0:
        return Result.fail("Koeficient chars_per_token musí byť kladné číslo.", error_code="INVALID_TOKEN_COEFFICIENT")
    return Result.ok(None)


def _prepare_file_blocks(
    source_files: tuple[PromptSourceFile, ...],
    max_tokens_per_file: int,
    chars_per_token: float,
) -> Result[list[tuple[str, str, int]]]:
    prepared: list[tuple[str, str, int]] = []
    for source in source_files:
        try:
            norm_path = validate_relative_path(source.rel_path)
        except ValueError as exc:
            return Result.fail(
                f"Neplatná relatívna cesta súboru '{source.rel_path}': {exc}",
                error_code="INVALID_FILE_PATH",
            )
        block_text = _format_source_block(norm_path, source.content)
        block_tokens = estimate_tokens(block_text, chars_per_token)
        if block_tokens > max_tokens_per_file:
            return Result.fail(
                f"Súbor '{norm_path}' sám prekračuje limit tokenov ({block_tokens} > {max_tokens_per_file}).",
                error_code="FILE_TOKEN_LIMIT_EXCEEDED",
            )
        prepared.append((norm_path, block_text, block_tokens))
    prepared.sort(key=lambda item: item[0])
    return Result.ok(prepared)


def _pack_into_raw_parts(
    header_text: str,
    blocks: list[tuple[str, str, int]],
    max_tokens_per_file: int,
    chars_per_token: float,
) -> list[tuple[str, tuple[str, ...], int]]:
    raw_parts: list[tuple[str, tuple[str, ...], int]] = []
    current_text = header_text
    current_files: list[str] = []
    for rel_path, block_text, _block_tokens in blocks:
        candidate = f"{current_text}{SECTION_SEPARATOR}{block_text}"
        if estimate_tokens(candidate, chars_per_token) <= max_tokens_per_file:
            current_text = candidate
            current_files.append(rel_path)
            continue
        raw_parts.append((current_text, tuple(current_files), estimate_tokens(current_text, chars_per_token)))
        current_text = block_text
        current_files = [rel_path]
    raw_parts.append((current_text, tuple(current_files), estimate_tokens(current_text, chars_per_token)))
    return raw_parts


def _build_max_files_error(
    raw_parts: list[tuple[str, tuple[str, ...], int]],
    max_files: int,
    block_tokens_map: dict[str, int],
) -> Result[SplitPromptBundle]:
    overflow_part = raw_parts[max_files]
    overflow_file = overflow_part[1][0] if overflow_part[1] else "neznámy súbor"
    overflow_tokens = block_tokens_map.get(overflow_file, overflow_part[2])
    return Result.fail(
        (
            f"Prekročený maximálny počet súborov promptu ({len(raw_parts)} > {max_files}). "
            f"Nadlimitný súbor: '{overflow_file}' ({overflow_tokens} tokenov)."
        ),
        error_code="MAX_FILES_EXCEEDED",
    )


def split_prompt_context(
    header_text: str,
    source_files: tuple[PromptSourceFile, ...] = (),
    max_tokens_per_file: int = MAX_TOKENS_PER_FILE,
    max_files: int = MAX_FILES,
    chars_per_token: float = DEFAULT_CHARS_PER_TOKEN,
) -> Result[SplitPromptBundle]:
    """Rozdelí hlavičku a súbory do prompt_01.txt .. prompt_N.txt bez ZIP a bez I/O."""
    limits_res = _validate_limits(max_tokens_per_file, max_files, chars_per_token)
    if limits_res.is_fail:
        return Result.fail(limits_res.error or "Neplatné limity.", limits_res.error_code or "INVALID_LIMIT")
    clean_header = normalize_newlines(header_text).strip()
    if not clean_header:
        return Result.fail("Hlavička promptu nesmie byť prázdna.", error_code="EMPTY_HEADER")
    header_tokens = estimate_tokens(clean_header, chars_per_token)
    if header_tokens > max_tokens_per_file:
        return Result.fail(
            f"Hlavička promptu sama prekračuje limit tokenov ({header_tokens} > {max_tokens_per_file}).",
            error_code="HEADER_TOKEN_LIMIT_EXCEEDED",
        )
    blocks_res = _prepare_file_blocks(source_files, max_tokens_per_file, chars_per_token)
    if blocks_res.is_fail:
        return Result.fail(blocks_res.error or "Chyba prípravy súborov.", blocks_res.error_code or "FILE_PREP_ERROR")
    blocks = blocks_res.unwrap()
    raw_parts = _pack_into_raw_parts(clean_header, blocks, max_tokens_per_file, chars_per_token)
    if len(raw_parts) > max_files:
        token_map = {path: tokens for path, _text, tokens in blocks}
        return _build_max_files_error(raw_parts, max_files, token_map)
    parts = tuple(
        PromptPart(
            filename=format_part_filename(idx, max_files),
            index=idx,
            content=text,
            token_count=tokens,
            included_files=included,
        )
        for idx, (text, included, tokens) in enumerate(raw_parts, start=1)
    )
    total_tokens = sum(part.token_count for part in parts)
    return Result.ok(SplitPromptBundle(parts=parts, total_tokens=total_tokens, max_tokens_per_file=max_tokens_per_file, max_files=max_files))


def estimate_pack_budget(
    header_text: str,
    source_files: tuple[PromptSourceFile, ...] = (),
    max_tokens_per_file: int = MAX_TOKENS_PER_FILE,
    max_files: int = MAX_FILES,
    chars_per_token: float = DEFAULT_CHARS_PER_TOKEN,
) -> PackBudgetEstimate:
    """Vypočíta odhad tokenov, počtu častí prompt_XX a varovaní prekročenia limitov."""
    clean_header = normalize_newlines(header_text).strip()
    header_tokens = estimate_tokens(clean_header, chars_per_token)
    warnings: list[str] = []
    if max_tokens_per_file <= 0 or max_files <= 0:
        warnings.append("Limity max_tokens_per_file a max_files musia byť kladné.")
        return PackBudgetEstimate(header_tokens, header_tokens, 0, 1, max_tokens_per_file, max_files, tuple(warnings), True)
    if header_tokens > max_tokens_per_file:
        warnings.append(f"Hlavička promptu prekračuje limit ({header_tokens} > {max_tokens_per_file} tokenov).")
    blocks: list[tuple[str, str, int]] = []
    files_tokens = 0
    for src in source_files:
        block_text = _format_source_block(src.rel_path, src.content)
        tokens = estimate_tokens(block_text, chars_per_token)
        files_tokens += tokens
        if tokens > max_tokens_per_file:
            warnings.append(f"Súbor '{src.rel_path}' prekračuje limit ({tokens} > {max_tokens_per_file} tokenov).")
        blocks.append((src.rel_path, block_text, tokens))
    blocks.sort(key=lambda item: item[0])
    raw_parts = _pack_into_raw_parts(clean_header, blocks, max_tokens_per_file, chars_per_token)
    estimated_parts = len(raw_parts)
    if estimated_parts > max_files:
        warnings.append(f"Odhadovaný počet častí ({estimated_parts}) prekračuje limit ({max_files}).")
    total_tokens = sum(part[2] for part in raw_parts)
    return PackBudgetEstimate(
        total_tokens=total_tokens,
        header_tokens=header_tokens,
        files_tokens=files_tokens,
        estimated_parts=estimated_parts,
        max_tokens_per_file=max_tokens_per_file,
        max_files=max_files,
        warnings=tuple(warnings),
        exceeds_limits=bool(warnings),
    )


def _split_text_by_lines(text: str, max_tokens: int, chars_per_token: float) -> list[str]:
    lines = normalize_newlines(text).splitlines()
    chunks: list[str] = []
    current: list[str] = []
    for line in lines:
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
    # Rozdelí dlhú hlavičku po sekciách; jednotlivú nadlimitnú sekciu delí po riadkoch.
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
    # Rozdelí veľký súbor po riadkoch s rozsahom v nadpise bez čísel riadkov v kóde.
    try:
        norm_path = validate_relative_path(rel_path)
    except ValueError as exc:
        return Result.fail(f"Neplatná cesta súboru '{rel_path}': {exc}", "INVALID_FILE_PATH")
    lines = normalize_newlines(content).rstrip("\n").split("\n")
    total = len(lines)
    if estimate_tokens(_format_source_block(norm_path, content), chars_per_token) <= max_tokens_per_part:
        return Result.ok([(norm_path, _format_source_block(norm_path, content))])
    blocks: list[tuple[str, str]] = []
    start = 0
    while start < total:
        end = start
        while end < total:
            header = f"## - {norm_path} (riadky {start + 1}-{end + 1} z {total})"
            body = "\n".join(lines[start:end + 1])
            block = f"{header}\n{body}"
            if end > start and estimate_tokens(block, chars_per_token) > max_tokens_per_part:
                break
            end += 1
        final_end = max(start + 1, end)
        header = f"## - {norm_path} (riadky {start + 1}-{final_end} z {total})"
        block = f"{header}\n" + "\n".join(lines[start:final_end])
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
    parts: list[tuple[str, list[str]]] = [(chunk, []) for chunk in header_chunks]
    if not parts:
        parts.append(("", []))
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
            parts.append((cur_text, cur_files))
            parts.append((suffix, []))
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
    # Generuje prompt1.txt..promptN.txt v prísnom poradí bez preusporiadania súborov.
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
        return Result.fail(
            f"Prekročený maximálny počet prompt súborov ({len(packed)} > {max_files}).",
            "MAX_FILES_EXCEEDED",
        )
    parts = tuple(
        PromptPart(
            filename=f"prompt{idx}.txt",
            index=idx,
            content=text,
            token_count=estimate_tokens(text, chars_per_token),
            included_files=files,
        )
        for idx, (text, files) in enumerate(packed, start=1)
    )
    for part in parts:
        if part.token_count > hard_max_tokens:
            return Result.fail(
                f"Časť '{part.filename}' prekračuje tvrdý limit tokenov ({part.token_count} > {hard_max_tokens}).",
                "PART_TOKEN_LIMIT_EXCEEDED",
            )
    return Result.ok(SplitPromptBundle(parts, sum(p.token_count for p in parts), hard_max_tokens, max_files))
