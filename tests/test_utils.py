from __future__ import annotations

#FP: [V3|test:C] | Jednotkové testy utilít pre cesty, JSON extrakciu, tokeny a sanitizáciu textu.
import pytest
from src.utils.json_utils import (
    extract_json_block,
    parse_json_object,
    safe_parse_json_object,
)
from src.utils.path_utils import (
    is_safe_relative_path,
    join_relative_paths,
    normalize_slashes,
    validate_relative_path,
)
from src.utils.text_utils import (
    format_section,
    format_sections,
    normalize_newlines,
    sanitize_text,
    strip_emojis,
)
from src.domain.constants import DEFAULT_TOKEN_COEFFICIENT
from src.utils.token_utils import (
    DEFAULT_CHARS_PER_TOKEN,
    estimate_tokens,
    truncate_head_tail,
    truncate_to_token_budget,
)


def test_path_utils_valid_and_normalized() -> None:
    assert normalize_slashes(r" src\utils\a.py ") == "src/utils/a.py"
    assert validate_relative_path(r".\src\\utils\./a.py") == "src/utils/a.py"
    assert is_safe_relative_path("src/domain/enums.py") is True
    assert join_relative_paths("src", r"utils\path_utils.py") == "src/utils/path_utils.py"


@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        "   ",
        ".",
        "..",
        "../secret.py",
        "src/../../secret.py",
        "/etc/passwd",
        r"C:\Windows\system32",
        "D:/Dev/CodeUp",
        "//server/share/file.py",
        "src/a\x00b.py",
    ],
)
def test_path_utils_rejects_invalid_paths(bad_path: str) -> None:
    assert is_safe_relative_path(bad_path) is False
    with pytest.raises(ValueError):
        validate_relative_path(bad_path)


def test_json_utils_plain_and_fenced_blocks() -> None:
    plain = 'Odpoveď je {"ok": true, "count": 2} koniec.'
    assert parse_json_object(plain) == {"ok": True, "count": 2}

    fence3 = "Text\n```json\n{\"status\": \"COMPLETED\"}\n```\nKoniec"
    assert parse_json_object(fence3) == {"status": "COMPLETED"}

    fence4 = (
        "Text\n````json\n"
        '{"note": "obsahuje ```python\\nprint(1)\\n``` blok", "n": 4}\n'
        "````\nKoniec"
    )
    assert parse_json_object(fence4) == {
        "note": "obsahuje ```python\nprint(1)\n``` blok",
        "n": 4,
    }


def test_json_utils_invalid_inputs() -> None:
    assert extract_json_block("") is None
    assert extract_json_block("   ") is None
    assert safe_parse_json_object("ziadny json") is None
    assert safe_parse_json_object("[1, 2, 3]") is None
    with pytest.raises(ValueError):
        parse_json_object("[1, 2, 3]")


def test_token_utils_estimate_and_truncation() -> None:
    assert DEFAULT_CHARS_PER_TOKEN == DEFAULT_TOKEN_COEFFICIENT
    assert estimate_tokens("") == 0
    assert estimate_tokens("a" * 35) == estimate_tokens("a" * 35)
    assert estimate_tokens("abcd", chars_per_token=2.0) == 2
    with pytest.raises(ValueError):
        estimate_tokens("abc", chars_per_token=0.0)

    raw = "HLAVA-" + ("x" * 200) + "-KONIEC"
    short = truncate_head_tail(raw, max_chars=60, head_ratio=0.4)
    assert len(short) == 60
    assert short.startswith("HLAVA-")
    assert short.endswith("-KONIEC")
    assert truncate_head_tail("kratky", max_chars=20) == "kratky"

    budgeted = truncate_to_token_budget(raw, max_tokens=20, chars_per_token=3.0)
    assert len(budgeted) <= 60


def test_text_utils_newlines_emoji_and_sections() -> None:
    assert normalize_newlines("a\r\nb\rc\nd") == "a\nb\nc\nd"
    with_emoji = "Stav \U0001F600 hotovo \u2705"
    assert "\U0001F600" not in strip_emojis(with_emoji)
    assert "\u2705" not in strip_emojis(with_emoji)
    assert sanitize_text("  a \r\n  b \U0001F680  \r\n") == "  a\n  b"
    assert format_section("Sekcia", "Obsah") == "## Sekcia\nObsah"
    rendered = format_sections([("Prvá", "Text 1"), ("", "Ignoruj"), ("Druhá", "Text 2")])
    assert rendered == "## Prvá\nText 1\n\n## Druhá\nText 2"
