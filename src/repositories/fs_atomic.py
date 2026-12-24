from __future__ import annotations
#FP: [V3|repo:C] | Atomický UTF-8 zápis (temp + os.replace), bezpečné čítanie a správa súborov cez Result.

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from src.domain.constants import UTF8_ENCODING
from src.domain.result import Result


def ensure_dir(path: Path) -> Result[Path]:
    """Vytvorí priečinok vrátane chýbajúcich rodičovských adresárov."""
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return Result.fail(f"Nepodarilo sa vytvoriť priečinok {path}: {exc}", error_code="IO_ERROR")
    return Result.ok(path)


def atomic_write_text(path: Path, content: str, encoding: str = UTF8_ENCODING) -> Result[Path]:
    """Atomicky zapíše text do súboru cez dočasný súbor a os.replace."""
    dir_res = ensure_dir(path.parent)
    if dir_res.is_fail:
        return dir_res
    tmp_path: Path | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", suffix=path.suffix or ".tmp", dir=str(path.parent))
        tmp_path = Path(tmp_name)
        with os.fdopen(fd, "w", encoding=encoding, newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except (OSError, UnicodeEncodeError) as exc:
        _cleanup_temp(tmp_path)
        return Result.fail(f"Atomický zápis do {path} zlyhal: {exc}", error_code="IO_ERROR")
    return Result.ok(path)


def _cleanup_temp(tmp_path: Path | None) -> None:
    if tmp_path is None:
        return
    try:
        tmp_path.unlink(missing_ok=True)
    except OSError:
        return


def read_text_safe(path: Path, encoding: str = UTF8_ENCODING) -> Result[str]:
    """Bezpečne prečíta textový súbor v kódovaní UTF-8."""
    if not path.exists():
        return Result.fail(f"Súbor neexistuje: {path}", error_code="NOT_FOUND")
    if not path.is_file():
        return Result.fail(f"Cesta nie je súbor: {path}", error_code="INVALID_PATH")
    try:
        return Result.ok(path.read_text(encoding=encoding))
    except (OSError, UnicodeDecodeError) as exc:
        return Result.fail(f"Čítanie súboru {path} zlyhalo: {exc}", error_code="IO_ERROR")


def atomic_write_json(path: Path, payload: Any) -> Result[Path]:
    """Serializuje dáta do UTF-8 JSON a atomicky ich uloží."""
    try:
        serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    except (TypeError, ValueError) as exc:
        return Result.fail(f"Serializácia JSON pre {path} zlyhala: {exc}", error_code="JSON_ERROR")
    return atomic_write_text(path, serialized)


def read_json_object(path: Path) -> Result[dict[str, Any]]:
    """Načíta a striktne validuje JSON objekt zo súboru."""
    raw_res = read_text_safe(path)
    if raw_res.is_fail:
        return Result.fail(raw_res.error or "Chyba čítania", error_code=raw_res.error_code or "IO_ERROR")
    try:
        parsed = json.loads(raw_res.unwrap())
    except json.JSONDecodeError as exc:
        return Result.fail(f"Poškodený JSON v {path}: {exc}", error_code="JSON_ERROR")
    if not isinstance(parsed, dict):
        return Result.fail(f"JSON v {path} nie je objekt.", error_code="JSON_ERROR")
    return Result.ok(parsed)


def delete_file_safe(path: Path) -> Result[bool]:
    """Bezpečne zmaže súbor; vráti True ak existoval a bol zmazaný."""
    if not path.exists():
        return Result.ok(False)
    try:
        path.unlink()
    except OSError as exc:
        return Result.fail(f"Nepodarilo sa zmazať súbor {path}: {exc}", error_code="IO_ERROR")
    return Result.ok(True)
