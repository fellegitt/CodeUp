from __future__ import annotations
#FP: [V3|util:C] | Extrakcia a parsovanie JSON z textu/backtick blokov; nezabezpečuje atomický zápis ani schému wip_state.json.

import json
import re
from typing import Any

_FENCE_OPEN_RE = re.compile(r"^[ \t]*(`{3,})([a-zA-Z0-9_-]*)[ \t]*$")


def _find_fenced_blocks(text: str) -> list[tuple[str, str]]:
    """Nájde markdown code blocky s 3 alebo viacerými spätnými apostrofmi."""
    blocks: list[tuple[str, str]] = []
    lines = text.splitlines()
    idx = 0
    total = len(lines)
    while idx < total:
        match = _FENCE_OPEN_RE.match(lines[idx])
        if match is None:
            idx += 1
            continue
        fence = match.group(1)
        lang = match.group(2).lower()
        close_re = re.compile(rf"^[ \t]*{re.escape(fence)}[ \t]*$")
        idx += 1
        body_lines: list[str] = []
        while idx < total and close_re.match(lines[idx]) is None:
            body_lines.append(lines[idx])
            idx += 1
        if idx < total:
            blocks.append((lang, "\n".join(body_lines).strip()))
            idx += 1
    return blocks


def _try_decode_json_span(text: str) -> str | None:
    """Vyhľadá prvý syntakticky platný JSON objekt alebo pole v texte."""
    decoder = json.JSONDecoder()
    for pos, ch in enumerate(text):
        if ch not in "{[":
            continue
        try:
            _, end_pos = decoder.raw_decode(text, pos)
        except json.JSONDecodeError:
            continue
        return text[pos:end_pos].strip()
    return None


def _is_valid_json(candidate: str) -> bool:
    try:
        json.loads(candidate)
    except json.JSONDecodeError:
        return False
    return True


def extract_json_block(text: str) -> str | None:
    """Extrahuje platný JSON reťazec z 3+/4+ backtick bloku alebo čistého textu."""
    if not isinstance(text, str) or not text.strip():
        return None
    blocks = _find_fenced_blocks(text)
    json_blocks = [body for lang, body in blocks if lang == "json" and body]
    other_blocks = [body for lang, body in blocks if lang != "json" and body]
    for candidate in json_blocks + other_blocks:
        if _is_valid_json(candidate):
            return candidate
    stripped = text.strip()
    if _is_valid_json(stripped):
        return stripped
    return _try_decode_json_span(stripped)


def parse_json_object(text: str) -> dict[str, Any]:
    """Extrahuje a sparsuje JSON objekt; pri chybe vyhodí ValueError."""
    raw = extract_json_block(text)
    if raw is None:
        raise ValueError("V texte sa nepodarilo nájsť platný JSON objekt.")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Neplatný JSON formát: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("Extrahovaný JSON nie je objekt (dict).")
    return data


def safe_parse_json_object(text: str) -> dict[str, Any] | None:
    """Bezpečne sparsuje JSON objekt alebo vráti None pri neplatnom vstupe."""
    try:
        return parse_json_object(text)
    except ValueError:
        return None
