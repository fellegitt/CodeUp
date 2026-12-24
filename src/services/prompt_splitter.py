from __future__ import annotations
#FP: [V3|svc:C] | Token splitter rozdeľujúci hlavičku a súbory do prompt_01.txt .. prompt_N.txt bez ZIP a bez I/O.
#FD: id=svc.prompt_splitter | trigger=split_prompt | input=header,source_files,limits | output=Result[SplitPromptBundle]
#FD: id=svc.prompt_splitter.validate | trigger=check_limits | input=files,tokens | output=Result[None]

from dataclasses import dataclass

from src.domain.constants import MAX_FILES, MAX_TOKENS_PER_FILE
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
