from __future__ import annotations
#FP: [V3|repo:C] | Atomický UTF-8 zápis (temp + os.replace), validácia bezpečných ciest a transakčný manifest.

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Final

from src.domain.constants import UTF8_ENCODING
from src.domain.result import Result
from src.utils.path_utils import validate_relative_path

VALID_TRANSACTION_STATUSES: Final[frozenset[str]] = frozenset({"in_progress", "committed", "rolled_back"})
VALID_TRANSACTION_OPERATIONS: Final[frozenset[str]] = frozenset({"create", "replace", "overwrite", "delete"})
VALID_TRANSACTION_ENCODINGS: Final[frozenset[str]] = frozenset({"utf-8", "utf-8-bom"})
_MANIFEST_ENTRY_KEYS: Final[frozenset[str]] = frozenset({
    "existed_before", "operation", "pre_hash", "expected_post_hash", "encoding", "written", "deleted", "post_hash",
})


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def ensure_dir(path: Path) -> Result[Path]:
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return Result.fail(f"Nepodarilo sa vytvoriť priečinok {path}: {exc}", error_code="IO_ERROR")
    return Result.ok(path)


def validate_safe_path(project_root: Path, rel_path: str) -> Result[tuple[str, Path]]:
    """Overí relatívnu cestu, zakáže symlinky (vrátane rodičov) aj únik mimo project_root."""
    try:
        clean_rel = validate_relative_path(rel_path)
        current = project_root
        for part in Path(clean_rel).parts:
            current = current / part
            if current.is_symlink():
                return Result.fail(f"Cesta '{clean_rel}' obsahuje symlink.", error_code="SYMLINK_FORBIDDEN")
        if not current.resolve().is_relative_to(project_root.resolve()):
            return Result.fail(f"Cesta '{clean_rel}' smeruje mimo koreň projektu.", error_code="INVALID_PATH")
    except (ValueError, OSError) as exc:
        return Result.fail(f"Neplatná cesta '{rel_path}': {exc}", error_code="INVALID_PATH")
    return Result.ok((clean_rel, current))


def atomic_write_bytes(path: Path, data: bytes) -> Result[Path]:
    """Atomicky zapíše bajty cez dočasný súbor, flush, fsync a os.replace."""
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
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        return Result.fail(f"Atomický zápis do {path} zlyhal: {exc}", error_code="IO_ERROR")
    return Result.ok(path)


def atomic_write_text(path: Path, content: str, encoding: str = UTF8_ENCODING) -> Result[Path]:
    """Atomicky zapíše text v UTF-8 s LF koncami riadkov."""
    try:
        raw = content.replace("\r\n", "\n").encode(encoding)
    except UnicodeEncodeError as exc:
        return Result.fail(f"Kódovanie textu pre {path} zlyhalo: {exc}", error_code="IO_ERROR")
    return atomic_write_bytes(path, raw)


def read_bytes_safe(path: Path) -> Result[bytes]:
    if not path.exists():
        return Result.fail(f"Súbor neexistuje: {path}", error_code="NOT_FOUND")
    if not path.is_file():
        return Result.fail(f"Cesta nie je súbor: {path}", error_code="INVALID_PATH")
    try:
        return Result.ok(path.read_bytes())
    except OSError as exc:
        return Result.fail(f"Čítanie súboru {path} zlyhalo: {exc}", error_code="IO_ERROR")


def read_text_safe(path: Path, encoding: str = UTF8_ENCODING) -> Result[str]:
    raw_res = read_bytes_safe(path)
    if raw_res.is_fail:
        return Result.fail(raw_res.error or "Chyba čítania", error_code=raw_res.error_code or "IO_ERROR")
    try:
        return Result.ok(raw_res.unwrap().decode(encoding))
    except UnicodeDecodeError as exc:
        return Result.fail(f"Čítanie súboru {path} zlyhalo: {exc}", error_code="IO_ERROR")


def atomic_write_json(path: Path, payload: Any) -> Result[Path]:
    try:
        serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    except (TypeError, ValueError) as exc:
        return Result.fail(f"Serializácia JSON pre {path} zlyhala: {exc}", error_code="JSON_ERROR")
    return atomic_write_text(path, serialized)


def read_json_object(path: Path) -> Result[dict[str, Any]]:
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
    if not path.exists():
        return Result.ok(False)
    try:
        path.unlink()
    except OSError as exc:
        return Result.fail(f"Nepodarilo sa zmazať súbor {path}: {exc}", error_code="IO_ERROR")
    return Result.ok(True)


def _validate_manifest_entry(rel_path: str, entry: object) -> Result[None]:
    if not isinstance(entry, dict) or (_MANIFEST_ENTRY_KEYS - entry.keys()):
        return Result.fail(f"Neplatný záznam manifestu pre '{rel_path}'.", error_code="INVALID_MANIFEST")
    if not all(isinstance(entry[k], bool) for k in ("existed_before", "written", "deleted")):
        return Result.fail(f"Boolean polia v manifeste pre '{rel_path}' sú neplatné.", error_code="INVALID_MANIFEST")
    if entry["operation"] not in VALID_TRANSACTION_OPERATIONS or entry["encoding"] not in VALID_TRANSACTION_ENCODINGS:
        return Result.fail(f"Neplatná operácia/kódovanie v manifeste pre '{rel_path}'.", error_code="INVALID_MANIFEST")
    if any(entry[k] is not None and not isinstance(entry[k], str) for k in ("pre_hash", "expected_post_hash", "post_hash")):
        return Result.fail(f"Neplatný hash v manifeste pre '{rel_path}'.", error_code="INVALID_MANIFEST")
    return Result.ok(None)


def validate_transaction_manifest(payload: object) -> Result[dict[str, Any]]:
    if not isinstance(payload, dict) or payload.get("transaction_status") not in VALID_TRANSACTION_STATUSES:
        return Result.fail("Neplatný transakčný manifest alebo transaction_status.", error_code="INVALID_MANIFEST")
    files = payload.get("files")
    if not isinstance(files, dict):
        return Result.fail("Pole 'files' v transakčnom manifeste musí byť objekt.", error_code="INVALID_MANIFEST")
    for rel_path, entry in files.items():
        if not isinstance(rel_path, str) or not rel_path:
            return Result.fail("Kľúč súboru v manifeste musí byť neprázdny reťazec.", error_code="INVALID_MANIFEST")
        res = _validate_manifest_entry(rel_path, entry)
        if res.is_fail:
            return Result.fail(res.error or "Neplatný manifest.", "INVALID_MANIFEST")
    return Result.ok(payload)


def atomic_write_manifest(path: Path, payload: dict[str, Any]) -> Result[Path]:
    val_res = validate_transaction_manifest(payload)
    if val_res.is_fail:
        return Result.fail(val_res.error or "Neplatný manifest.", "INVALID_MANIFEST")
    return atomic_write_json(path, payload)


def read_manifest_safe(path: Path) -> Result[dict[str, Any]]:
    raw_res = read_json_object(path)
    return validate_transaction_manifest(raw_res.unwrap()) if raw_res.is_ok else raw_res


def _check_single_rollback_entry(project_root: Path, rel_path: str, entry: dict[str, Any]) -> tuple[bool, str | None]:
    target = project_root / rel_path
    exists = target.is_file()
    cur = sha256_bytes(target.read_bytes()) if exists else None
    written, deleted, op = entry["written"], entry["deleted"], entry["operation"]
    pre_h, exp_h, post_h = entry["pre_hash"], entry["expected_post_hash"], entry["post_hash"]
    if written and not deleted:
        return (True, None) if (exists and cur == post_h) else (False, f"{rel_path}: post_hash={post_h}, cur={cur}")
    if written and deleted:
        return (True, None) if not exists else (False, f"{rel_path}: súbor po zmazaní znova vznikol")
    if op == "delete":
        if exists and cur == pre_h:
            return (False, None)
        return (True, None) if not exists else (False, f"{rel_path}: zmena pred zmazaním (pre={pre_h}, cur={cur})")
    if (op == "create" and not exists) or (exists and cur == pre_h):
        return (False, None)
    return (True, None) if (exists and cur == exp_h) else (False, f"{rel_path}: konflikt po páde (pre={pre_h}, cur={cur})")


def check_rollback_conflicts(project_root: Path, manifest: dict[str, Any]) -> Result[tuple[str, ...]]:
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
