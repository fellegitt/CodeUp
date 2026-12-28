from __future__ import annotations
#FP: [V3|svc:C] | Kontextový budgeter: 7-krokové poradie, rozpočty 20k/25k/150k/30k, limit 10 príloh a binárne súbory.
#FD: id=svc.context_budgeter | trigger=build_budgeted_prompt | input=ContextBudgetInput | output=Result[BudgetedPromptResult]
#FD: id=svc.context_budgeter.binary | trigger=classify_binary_attachments | input=files,raw_bytes | output=text_files,binary_paths

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from src.domain.constants import (
    BINARY_FILE_EXTENSIONS,
    DEFAULT_TOKEN_COEFFICIENT,
    PROMPT_BUNDLE_MAX_TOKENS,
    PROMPT_HARD_MAX_TOKENS,
    PROMPT_MAX_ATTACHMENTS,
    PROMPT_TARGET_TOKENS,
    WIP_MAX_TOKENS,
)
from src.domain.result import Result
from src.services.prompt_renderer import (
    OrderedPromptSpec,
    render_ordered_prefix_sections,
    render_ordered_suffix_sections,
)
from src.services.prompt_splitter import PromptPart, PromptSourceFile, split_budgeted_prompt
from src.utils.path_utils import normalize_slashes, validate_relative_path
from src.utils.token_utils import estimate_tokens


@dataclass(frozen=True, slots=True)
class BudgetLimits:
    # Rozpočtové limity pre zostavenie balíka prompt1.txt..promptN.txt.
    target_tokens_per_part: int = PROMPT_TARGET_TOKENS
    hard_max_tokens_per_part: int = PROMPT_HARD_MAX_TOKENS
    bundle_max_tokens: int = PROMPT_BUNDLE_MAX_TOKENS
    wip_max_tokens: int = WIP_MAX_TOKENS
    max_attachments: int = PROMPT_MAX_ATTACHMENTS
    chars_per_token: float = DEFAULT_TOKEN_COEFFICIENT


@dataclass(frozen=True, slots=True)
class AttachmentCandidate:
    # Vstupný súbor určený na zaradenie do textu promptu alebo ATTACHED_BINARY_FILES.
    rel_path: str
    content: str = ""
    raw_bytes: bytes | None = None


@dataclass(frozen=True, slots=True)
class ContextBudgetInput:
    # Kompletný vstup pre zostavenie kontextového balíka v 7-krokovom poradí.
    user_request: str
    global_manifest: str = ""
    global_sections: tuple[str, ...] = ()
    project_manifest: str = ""
    project_sections: tuple[str, ...] = ()
    wip_text: str = ""
    map_text: str = ""
    manual_files: tuple[AttachmentCandidate, ...] = ()
    wip_priority_files: tuple[AttachmentCandidate, ...] = ()
    need_files: tuple[AttachmentCandidate, ...] = ()
    other_files: tuple[AttachmentCandidate, ...] = ()
    maintenance_candidates: tuple[AttachmentCandidate, ...] = ()
    screenshot_paths: tuple[str, ...] = ()
    is_manual_round: bool = False
    wip_is_empty: bool = False
    limits: BudgetLimits = BudgetLimits()


@dataclass(frozen=True, slots=True)
class BudgetedPromptResult:
    # Výstup budgetera pripravený na zápis do .codeup/out/ a schránky.
    parts: tuple[PromptPart, ...]
    total_tokens: int
    included_files: tuple[str, ...]
    dropped_files: tuple[str, ...]
    attached_binary_files: tuple[str, ...]
    screenshot_paths: tuple[str, ...]
    maintenance_files: tuple[str, ...]
    total_attachments: int
    warnings: tuple[str, ...] = ()


def is_binary_attachment(rel_path: str, raw_bytes: bytes | None = None) -> bool:
    # Detekuje binárny alebo netextový súbor podľa prípony, null bytov alebo UTF-8.
    suffix = Path(rel_path).suffix.lower()
    if suffix in BINARY_FILE_EXTENSIONS:
        return True
    if raw_bytes is None:
        return False
    if b"\x00" in raw_bytes:
        return True
    try:
        raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return False


def _decode_candidate(item: AttachmentCandidate) -> tuple[str, str | None]:
    norm = validate_relative_path(normalize_slashes(item.rel_path))
    if is_binary_attachment(norm, item.raw_bytes):
        return norm, None
    if item.raw_bytes is not None:
        return norm, item.raw_bytes.decode("utf-8")
    return norm, item.content


def _extract_map_status(map_text: str) -> tuple[set[str], set[str]]:
    mapped: set[str] = set()
    stale: set[str] = set()
    for line in map_text.splitlines():
        clean = line.strip()
        if not clean or clean.startswith("#"):
            continue
        path = normalize_slashes(clean.split("|", 1)[0].strip())
        if not path:
            continue
        mapped.add(path)
        if "STALE" in clean:
            stale.add(path)
    return mapped, stale


def select_maintenance_files(
    map_text: str,
    candidates: Sequence[AttachmentCandidate],
    max_count: int = 3,
) -> tuple[AttachmentCandidate, ...]:
    # Pri prázdnom WIP v manuálnom kole vyberie nezmapované alebo STALE súbory.
    if max_count <= 0 or not candidates:
        return ()
    mapped, stale = _extract_map_status(map_text)
    selected: list[AttachmentCandidate] = []
    for item in candidates:
        norm = normalize_slashes(item.rel_path)
        if norm not in mapped or norm in stale:
            selected.append(item)
        if len(selected) >= max_count:
            break
    return tuple(selected)


def _classify_groups(
    data: ContextBudgetInput,
    maintenance: tuple[AttachmentCandidate, ...],
) -> tuple[list[tuple[str, PromptSourceFile]], list[str]]:
    seen: set[str] = set()
    binaries: list[str] = []
    ordered_text: list[tuple[str, PromptSourceFile]] = []
    groups = (
        ("manual", data.manual_files),
        ("wip", data.wip_priority_files),
        ("need", data.need_files),
        ("other", (*maintenance, *data.other_files)),
    )
    for tier, items in groups:
        for item in items:
            norm, text = _decode_candidate(item)
            if norm in seen:
                continue
            seen.add(norm)
            if text is None:
                binaries.append(norm)
            else:
                ordered_text.append((tier, PromptSourceFile(norm, text)))
    return ordered_text, binaries


def _try_pack(
    prefix: tuple[str, ...],
    suffix: tuple[str, ...],
    files: Sequence[PromptSourceFile],
    limits: BudgetLimits,
    extra_attachments: int,
) -> Result[tuple[tuple[PromptPart, ...], int]]:
    available_parts = limits.max_attachments - extra_attachments
    if available_parts < 1:
        return Result.fail(
            f"Prekročený limit príloh ({extra_attachments} + prompt > {limits.max_attachments}).",
            "MAX_ATTACHMENTS_EXCEEDED",
        )
    split_res = split_budgeted_prompt(
        header_sections=prefix,
        source_files=files,
        suffix_sections=suffix,
        target_tokens=limits.target_tokens_per_part,
        hard_max_tokens=limits.hard_max_tokens_per_part,
        max_files=available_parts,
        chars_per_token=limits.chars_per_token,
    )
    if split_res.is_fail:
        return Result.fail(split_res.error or "Chyba delenia balíka.", split_res.error_code or "SPLIT_ERROR")
    bundle = split_res.unwrap()
    if bundle.total_tokens > limits.bundle_max_tokens:
        return Result.fail(
            f"Balík prekračuje celkový rozpočet ({bundle.total_tokens} > {limits.bundle_max_tokens} tokenov).",
            "BUNDLE_BUDGET_EXCEEDED",
        )
    return Result.ok((bundle.parts, bundle.total_tokens))


def _validate_mandatory(data: ContextBudgetInput, limits: BudgetLimits) -> Result[None]:
    if limits.max_attachments < 1 or limits.bundle_max_tokens < 1:
        return Result.fail("Rozpočtové limity musia byť kladné čísla.", "INVALID_LIMIT")
    if data.wip_text.strip():
        wip_tokens = estimate_tokens(data.wip_text, limits.chars_per_token)
        if wip_tokens > limits.wip_max_tokens:
            return Result.fail(
                f"Súbor wip.txt prekračuje rozpočet ({wip_tokens} > {limits.wip_max_tokens} tokenov).",
                "WIP_BUDGET_EXCEEDED",
            )
    return Result.ok(None)


def _trim_optional_and_pack(
    prefix: tuple[str, ...],
    suffix: tuple[str, ...],
    classified: list[tuple[str, PromptSourceFile]],
    limits: BudgetLimits,
    extra_attachments: int,
) -> Result[tuple[tuple[PromptPart, ...], int, list[str], list[str]]]:
    active = list(classified)
    dropped: list[str] = []
    while True:
        files = [src for _tier, src in active]
        pack_res = _try_pack(prefix, suffix, files, limits, extra_attachments)
        if pack_res.is_ok:
            parts, total_tokens = pack_res.unwrap()
            return Result.ok((parts, total_tokens, [f.rel_path for f in files], dropped))
        drop_idx = next(
            (i for i in range(len(active) - 1, -1, -1) if active[i][0] != "manual"),
            -1,
        )
        if drop_idx < 0:
            return Result.fail(
                f"Povinný obsah balíka sa nezmestí do limitov: {pack_res.error}",
                pack_res.error_code or "MANDATORY_BUDGET_EXCEEDED",
            )
        dropped.append(active.pop(drop_idx)[1].rel_path)


def build_budgeted_prompt(data: ContextBudgetInput) -> Result[BudgetedPromptResult]:
    # Zostaví balík prompt1.txt..promptN.txt v prísnom 7-krokovom poradí podľa kap. 5.6.
    # FUNCTION-EXCEPTION: seven_step_budgeter
    limits = data.limits
    check_res = _validate_mandatory(data, limits)
    if check_res.is_fail:
        return Result.fail(check_res.error or "Neplatné vstupy.", check_res.error_code or "INVALID_INPUT")
    maintenance = (
        select_maintenance_files(data.map_text, data.maintenance_candidates)
        if data.is_manual_round and data.wip_is_empty
        else ()
    )
    try:
        classified, binaries = _classify_groups(data, maintenance)
    except ValueError as exc:
        return Result.fail(f"Neplatná cesta prílohy: {exc}", "INVALID_FILE_PATH")
    spec = OrderedPromptSpec(
        global_manifest=data.global_manifest,
        global_sections=data.global_sections,
        project_manifest=data.project_manifest,
        project_sections=data.project_sections,
        wip_text=data.wip_text,
        map_text=data.map_text,
        user_request=data.user_request,
        binary_files=tuple(binaries),
        screenshot_paths=data.screenshot_paths,
    )
    prefix = render_ordered_prefix_sections(spec)
    suffix = render_ordered_suffix_sections(spec)
    extra = len(data.screenshot_paths) + len(binaries)
    packed_res = _trim_optional_and_pack(prefix, suffix, classified, limits, extra)
    if packed_res.is_fail:
        return Result.fail(packed_res.error or "Balík odmietnutý.", packed_res.error_code or "BUDGET_EXCEEDED")
    parts, total_tokens, included, dropped = packed_res.unwrap()
    warnings = (f"Vynechané voliteľné súbory ({len(dropped)}): {', '.join(dropped)}",) if dropped else ()
    return Result.ok(BudgetedPromptResult(
        parts=parts,
        total_tokens=total_tokens,
        included_files=tuple(included),
        dropped_files=tuple(dropped),
        attached_binary_files=tuple(binaries),
        screenshot_paths=data.screenshot_paths,
        maintenance_files=tuple(normalize_slashes(m.rel_path) for m in maintenance),
        total_attachments=len(parts) + extra,
        warnings=warnings,
    ))


def collect_file_candidates(root: Path, rel_paths: Sequence[str]) -> tuple[AttachmentCandidate, ...]:
    # Pomocník na bezpečné načítanie bajtov súborov mimo GUI pre budgeter.
    items: list[AttachmentCandidate] = []
    for rel in rel_paths:
        norm = validate_relative_path(normalize_slashes(rel))
        target = root / norm
        if target.is_file():
            items.append(AttachmentCandidate(rel_path=norm, raw_bytes=target.read_bytes()))
    return tuple(items)


def map_candidates_from_dict(raw_map: Mapping[str, bytes]) -> tuple[AttachmentCandidate, ...]:
    # Vytvorí kandidátov z pamäťovej mapy {rel_path: bytes} bez I/O (vhodné pre testy).
    return tuple(AttachmentCandidate(rel_path=k, raw_bytes=v) for k, v in raw_map.items())
