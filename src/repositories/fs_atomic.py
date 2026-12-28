from __future__ import annotations
#FP: [V3|repo:C] | Atomický UTF-8 zápis (temp + os.replace), bezpečné čítanie a správa súborov cez Result.

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Final

from src.domain.constants import UTF8_ENCODING
from src.domain.result import Result

VALID_TRANSACTION_STATUSES: Final[frozenset[str]] = frozenset({"in_progress", "committed", "rolled_back"})
VALID_TRANSACTION_OPERATIONS: Final[frozenset[str]] = frozenset({"create", "replace", "overwrite", "delete"})
VALID_TRANSACTION_ENCODINGS: Final[frozenset[str]] = frozenset({"utf-8", "utf-8-bom"})
_MANIFEST_ENTRY_KEYS: Final[frozenset[str]] = frozenset({
    "existed_before", "operation", "pre_hash", "expected_post_hash", "encoding", "written", "deleted", "post_hash",
})


def sha256_bytes(data: bytes) -> str:
    """Vypočíta SHA-256 hexadecimálny hash z bajtov."""
    return hashlib.sha256(data).hexdigest()


def atomic_write_bytes(path: Path, data: bytes) -> Result[Path]:
    """Atomicky zapíše bajty do súboru cez dočasný súbor, flush, fsync a os.replace."""
    dir_res = ensure_dir(path.parent)
    if dir_res.is_fail:
        return dir_res
    tmp_path: Path | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", suffix=path.suffix or ".tmp", dir=str(path.parent))
        tmp_path = Path(tmp_name)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except OSError as exc:
        _cleanup_temp(tmp_path)
        return Result.fail(f"Atomický zápis bajtov do {path} zlyhal: {exc}", error_code="IO_ERROR")
    return Result.ok(path)


def read_bytes_safe(path: Path) -> Result[bytes]:
    """Bezpečne načíta bajty zo súboru."""
    if not path.exists():
        return Result.fail(f"Súbor neexistuje: {path}", error_code="NOT_FOUND")
    if not path.is_file():
        return Result.fail(f"Cesta nie je súbor: {path}", error_code="INVALID_PATH")
    try:
        return Result.ok(path.read_bytes())
    except OSError as exc:
        return Result.fail(f"Čítanie bajtov zo súboru {path} zlyhalo: {exc}", error_code="IO_ERROR")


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


def _validate_manifest_entry(rel_path: str, entry: object) -> Result[None]:
    if not isinstance(entry, dict):
        return Result.fail(f"Neplatný záznam manifestu pre '{rel_path}'.", error_code="INVALID_MANIFEST")
    missing = _MANIFEST_ENTRY_KEYS - entry.keys()
    if missing:
        return Result.fail(f"V manifeste chýbajú kľúče pre '{rel_path}': {sorted(missing)}", error_code="INVALID_MANIFEST")
    if not isinstance(entry["existed_before"], bool) or not isinstance(entry["written"], bool) or not isinstance(entry["deleted"], bool):
        return Result.fail(f"Boolean polia v manifeste pre '{rel_path}' sú neplatné.", error_code="INVALID_MANIFEST")
    if entry["operation"] not in VALID_TRANSACTION_OPERATIONS:
        return Result.fail(f"Neplatná operácia v manifeste pre '{rel_path}': {entry['operation']}", error_code="INVALID_MANIFEST")
    if entry["encoding"] not in VALID_TRANSACTION_ENCODINGS:
        return Result.fail(f"Neplatné kódovanie v manifeste pre '{rel_path}': {entry['encoding']}", error_code="INVALID_MANIFEST")
    for hash_key in ("pre_hash", "expected_post_hash", "post_hash"):
        if entry[hash_key] is not None and not isinstance(entry[hash_key], str):
            return Result.fail(f"Neplatný hash '{hash_key}' pre '{rel_path}'.", error_code="INVALID_MANIFEST")
    return Result.ok(None)


def validate_transaction_manifest(payload: object) -> Result[dict[str, Any]]:
    """Overí povinnú schému transakčného manifestu pred nahradením alebo rollbackom."""
    if not isinstance(payload, dict):
        return Result.fail("Transakčný manifest musí byť JSON objekt.", error_code="INVALID_MANIFEST")
    status = payload.get("transaction_status")
    if status not in VALID_TRANSACTION_STATUSES:
        return Result.fail(f"Neplatný transaction_status v manifeste: {status}", error_code="INVALID_MANIFEST")
    files = payload.get("files")
    if not isinstance(files, dict):
        return Result.fail("Pole 'files' v transakčnom manifeste musí byť objekt.", error_code="INVALID_MANIFEST")
    for rel_path, entry in files.items():
        if not isinstance(rel_path, str) or not rel_path:
            return Result.fail("Kľúč súboru v manifeste musí byť neprázdny reťazec.", error_code="INVALID_MANIFEST")
        res = _validate_manifest_entry(rel_path, entry)
        if res.is_fail:
            return Result.fail(res.error or "Neplatný manifest.", res.error_code or "INVALID_MANIFEST")
    return Result.ok(payload)


def atomic_write_manifest(path: Path, payload: dict[str, Any]) -> Result[Path]:
    """Atomicky zapíše a zvaliduje transakčný manifest (temp + flush + fsync + validácia + os.replace)."""
    val_res = validate_transaction_manifest(payload)
    if val_res.is_fail:
        return Result.fail(val_res.error or "Neplatný manifest.", val_res.error_code or "INVALID_MANIFEST")
    dir_res = ensure_dir(path.parent)
    if dir_res.is_fail:
        return dir_res
    tmp_path: Path | None = None
    try:
        serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        fd, tmp_name = tempfile.mkstemp(prefix=".tmp_manifest_", suffix=".json", dir=str(path.parent))
        tmp_path = Path(tmp_name)
        with os.fdopen(fd, "w", encoding=UTF8_ENCODING, newline="\n") as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        re_read = json.loads(tmp_path.read_text(encoding=UTF8_ENCODING))
        re_val = validate_transaction_manifest(re_read)
        if re_val.is_fail:
            _cleanup_temp(tmp_path)
            return Result.fail(re_val.error or "Validácia temp manifestu zlyhala.", "INVALID_MANIFEST")
        os.replace(tmp_path, path)
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        _cleanup_temp(tmp_path)
        return Result.fail(f"Atomický zápis manifestu {path} zlyhal: {exc}", error_code="IO_ERROR")
    return Result.ok(path)


def read_manifest_safe(path: Path) -> Result[dict[str, Any]]:
    """Načíta a zvaliduje transakčný manifest zo súboru."""
    raw_res = read_json_object(path)
    if raw_res.is_fail:
        return raw_res
    return validate_transaction_manifest(raw_res.unwrap())


def _check_single_rollback_entry(project_root: Path, rel_path: str, entry: dict[str, Any]) -> tuple[bool, str | None]:
    target = project_root / rel_path
    exists = target.is_file()
    current_hash = sha256_bytes(target.read_bytes()) if exists else None
    written: bool = entry["written"]
    deleted: bool = entry["deleted"]
    op: str = entry["operation"]
    pre_hash: str | None = entry["pre_hash"]
    expected_post_hash: str | None = entry["expected_post_hash"]
    post_hash: str | None = entry["post_hash"]
    if written and not deleted:
        if exists and current_hash == post_hash:
            return (True, None)
        return (False, f"{rel_path}: očakávaný post_hash={post_hash}, aktuálny={current_hash}")
    if written and deleted:
        if not exists:
            return (True, None)
        return (False, f"{rel_path}: súbor bol po zmazaní opäť vytvorený (hash={current_hash})")
    if op == "delete":
        if exists and current_hash == pre_hash:
            return (False, None)
        if not exists:
            return (True, None)
        return (False, f"{rel_path}: neočakávaná zmena pred zmazaním (pre_hash={pre_hash}, aktuálny={current_hash})")
    if (op == "create" and not exists) or (exists and current_hash == pre_hash):
        return (False, None)
    if exists and current_hash == expected_post_hash:
        return (True, None)
    return (False, f"{rel_path}: konflikt pri obnove po páde (pre={pre_hash}, expected_post={expected_post_hash}, aktuálny={current_hash})")


def check_rollback_conflicts(project_root: Path, manifest: dict[str, Any]) -> Result[tuple[str, ...]]:
    """Skontroluje integritu súborov voči manifestu; vráti zoznam súborov na obnovu alebo ROLLBACK_CONFLICT."""
    val_res = validate_transaction_manifest(manifest)
    if val_res.is_fail:
        return Result.fail(val_res.error or "Neplatný manifest.", "INVALID_MANIFEST")
    to_restore: list[str] = []
    conflicts: list[str] = []
    for rel_path, entry in manifest["files"].items():
        should_restore, conflict = _check_single_rollback_entry(project_root, rel_path, entry)
        if conflict is not None:
            conflicts.append(conflict)
        elif should_restore:
            to_restore.append(rel_path)
    if conflicts:
        return Result.fail("ROLLBACK_CONFLICT: " + "; ".join(conflicts), error_code="ROLLBACK_CONFLICT")
    return Result.ok(tuple(to_restore))


def delete_file_safe(path: Path) -> Result[bool]:
    """Bezpečne zmaže súbor; vráti True ak existoval a bol zmazaný."""
    if not path.exists():
        return Result.ok(False)
    try:
        path.unlink()
    except OSError as exc:
        return Result.fail(f"Nepodarilo sa zmazať súbor {path}: {exc}", error_code="IO_ERROR")
    return Result.ok(True)
