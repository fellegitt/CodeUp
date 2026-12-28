from __future__ import annotations
#FP: [V3|util:C] | Čisté textové utility (CRLF/LF, sanitizácia bez emoji, markdown); nezahŕňa I/O ani patchovanie súborov.

import re
from collections.abc import Sequence

_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001F5FF"
    "\U0001F600-\U0001F64F"
    "\U0001F680-\U0001F6FF"
    "\U0001F700-\U0001F77F"
    "\U0001F780-\U0001F7FF"
    "\U0001F800-\U0001F8FF"
    "\U0001F900-\U0001F9FF"
    "\U0001FA00-\U0001FA6F"
    "\U0001FA70-\U0001FAFF"
    "\u2600-\u26FF"
    "\u2700-\u27BF"
    "\u200D"
    "\uFE0F"
    "]+"
)


def normalize_newlines(text: str) -> str:
    """Zjednotí konce riadkov CRLF a CR na unixový LF."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def strip_emojis(text: str) -> str:
    """Odstráni emoji a piktogramy z textu."""
    return _EMOJI_RE.sub("", text)


def sanitize_text(text: str) -> str:
    """Normalizuje konce riadkov, odstráni emoji a oreže koncové medzery riadkov."""
    cleaned = strip_emojis(normalize_newlines(text))
    lines = [line.rstrip() for line in cleaned.split("\n")]
    return "\n".join(lines).strip("\n")


def format_section(title: str, body: str, level: int = 2) -> str:
    """Naformátuje jednu markdown sekciu s validáciou úrovne nadpisu."""
    if not 1 <= level <= 6:
        raise ValueError("Úroveň nadpisu musí byť v rozsahu 1 až 6.")
    clean_title = sanitize_text(title)
    if not clean_title:
        raise ValueError("Názov sekcie nesmie byť prázdny.")
    heading = f"{'#' * level} {clean_title}"
    clean_body = sanitize_text(body)
    if not clean_body:
        return heading
    return f"{heading}\n{clean_body}"


def format_sections(
    sections: Sequence[tuple[str, str]],
    level: int = 2,
) -> str:
    """Naformátuje viacero markdown sekcií oddelených prázdnym riadkom."""
    rendered: list[str] = []
    for title, body in sections:
        if not sanitize_text(title):
            continue
        rendered.append(format_section(title, body, level=level))
    return "\n\n".join(rendered)
