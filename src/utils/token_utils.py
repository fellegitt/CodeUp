from __future__ import annotations
#FP: [V3|util:C] | Deterministický odhad tokenov a skracovanie textu so zachovaním hlavy a konca.

import math

from src.domain.constants import DEFAULT_TOKEN_COEFFICIENT

DEFAULT_CHARS_PER_TOKEN: float = DEFAULT_TOKEN_COEFFICIENT
TRUNCATION_MARKER: str = "\n... [výstup skrátený] ...\n"


def estimate_tokens(
    text: str,
    chars_per_token: float = DEFAULT_CHARS_PER_TOKEN,
) -> int:
    """Deterministicky odhadne počet tokenov z dĺžky textu."""
    if chars_per_token <= 0:
        raise ValueError("Koeficient chars_per_token musí byť kladné číslo.")
    if not text:
        return 0
    return max(1, math.ceil(len(text) / chars_per_token))


def truncate_head_tail(
    text: str,
    max_chars: int,
    head_ratio: float = 0.4,
    marker: str = TRUNCATION_MARKER,
) -> str:
    """Skráti text pri zachovaní začiatku (hlavy) a konca chyby."""
    if max_chars < 0:
        raise ValueError("Limit max_chars nesmie byť záporný.")
    if not 0.0 <= head_ratio <= 1.0:
        raise ValueError("Pomer head_ratio musí byť v intervale <0.0, 1.0>.")
    if len(text) <= max_chars:
        return text
    if max_chars <= len(marker):
        return text[:max_chars]
    available = max_chars - len(marker)
    head_len = int(available * head_ratio)
    tail_len = available - head_len
    tail = text[-tail_len:] if tail_len > 0 else ""
    return f"{text[:head_len]}{marker}{tail}"


def truncate_to_token_budget(
    text: str,
    max_tokens: int,
    chars_per_token: float = DEFAULT_CHARS_PER_TOKEN,
    head_ratio: float = 0.4,
) -> str:
    """Skráti text tak, aby sa vošiel do zadaného tokenového rozpočtu."""
    if max_tokens < 0:
        raise ValueError("Limit max_tokens nesmie byť záporný.")
    if estimate_tokens(text, chars_per_token) <= max_tokens:
        return text
    max_chars = int(max_tokens * chars_per_token)
    return truncate_head_tail(text, max_chars=max_chars, head_ratio=head_ratio)
