from __future__ import annotations
#FP: [V3|repo:C] | Čítanie/zápis zdrojových súborov, undo snapshot a čistý zápis .codeup/out/prompt_01..N.txt.

import hashlib
import json
import logging
import os
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from src.domain.constants import ALLOWED_SCREENSHOT_EXTS, HISTORY_DIR, SCREENSHOTS_DIR
from src.domain.result import Result
from src.repositories.fs_atomic import (
    atomic_write_json,
    atomic_write_text,
    delete_file_safe,
    ensure_dir,
    read_json_object,
    read_text_safe,
)
from src.utils.path_utils import validate_relative_path

_LOG = logging.getLogger(__name__)
PROMPT_OUT_DIR: Final[str] = ".codeup/out"
PROMPT_TXT_PATH: Final[str] = ".codeup/prompt.txt"
UNDO_SNAPSHOT_PATH: Final[str] = f"{HISTORY_DIR}/last_undo.json"
UNDO_HISTORY_PREFIX: Final[str] = "undo_"
UNDO_HISTORY_GLOB: Final[str] = "undo_*.json"
MAX_UNDO_HISTORY: Final[int] = 10
PROMPT_FILE_PREFIX: Final[str] = "prompt_"
PROMPT_FILE_GLOB: Final[str] = "prompt_*.txt"
MANIFEST_FILENAME: Final[str] = "manifest.json"
VALID_TX_OPERATIONS: Final[frozenset[str]] = frozenset({"create", "replace", "overwrite", "delete"})
VALID_TX_STATUSES: Final[frozenset[str]] = frozenset({"in_progress", "committed", "rolled_back"})
VALID_TX_ENCODINGS: Final[frozenset[str]] = frozenset({"utf-8", "utf-8-bom"})


@dataclass(frozen=True, slots=True)
class UndoEntry:
    """Záznam pôvodného stavu jedného súboru pre undo operáciu."""

    rel_path: str
    existed: bool
    original_content: str = ""


@dataclass(frozen=True, slots=True)
class UndoSnapshot:
    """Sada záloh pred aplikáciou patchu."""

    entries: tuple[UndoEntry, ...] = ()


def _log_if_fail[T](res: Result[T], context: str) -> None:
    if res.is_fail:
        _LOG.warning("%s: %s", context, res.error)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _validate_manifest_entry(rel_path: str, entry: Any) -> str | None:
    if not isinstance(entry, dict):
        return f"Položka manifestu '{rel_path}' musí byť objekt."
    op = entry.get("operation")
    enc = entry.get("encoding")
    if op not in VALID_TX_OPERATIONS or enc not in VALID_TX_ENCODINGS:
        return f"Neplatná operácia alebo kódovanie v položke '{rel_path}'."
    for key in ("existed_before", "written", "deleted"):
        if not isinstance(entry.get(key), bool):
            return f"Pole '{key}' v položke '{rel_path}' musí byť bool."
    for key in ("pre_hash", "expected_post_hash", "post_hash"):
        val = entry.get(key)
        if val is not None and not isinstance(val, str):
            return f"Pole '{key}' v položke '{rel_path}' musí byť text alebo null."
    return None


def validate_manifest_payload(raw: Any) -> Result[dict[str, Any]]:
    """Overí povinnú schému transakčného manifestu."""
    if not isinstance(raw, dict):
        return Result.fail("Manifest musí byť JSON objekt.", "MANIFEST_INVALID")
    status = raw.get("transaction_status")
    files = raw.get("files")
    if status not in VALID_TX_STATUSES or not isinstance(files, dict):
        return Result.fail("Manifest má neplatný stav alebo sekciu 'files'.", "MANIFEST_INVALID")
    for rel_path, entry in files.items():
        if not isinstance(rel_path, str):
            return Result.fail("Kľúč súboru v manifeste musí byť text.", "MANIFEST_INVALID")
        err = _validate_manifest_entry(rel_path, entry)
        if err is not None:
            return Result.fail(err, "MANIFEST_INVALID")
    return Result.ok(raw)


def _check_entry_conflict(target: Path, rel_path: str, entry: dict[str, Any]) -> str | None:
    exists = target.exists()
    actual = _sha256_file(target) if exists and target.is_file() else None
    op = entry["operation"]
    if entry["written"] and entry["deleted"]:
        return f"ROLLBACK_CONFLICT {rel_path}: zmazaný súbor medzitým znova vznikol." if exists else None
    if entry["written"]:
        return None if exists and actual == entry["post_hash"] else f"ROLLBACK_CONFLICT {rel_path}: hash nezodpovedá post_hash."
    if op == "delete":
        if not exists or actual == entry["pre_hash"]:
            return None
        return f"ROLLBACK_CONFLICT {rel_path}: súbor na zmazanie bol externe zmenený."
    if (op == "create" and not exists) or (exists and actual in (entry["pre_hash"], entry["expected_post_hash"])):
        return None
    return f"ROLLBACK_CONFLICT {rel_path}: neočakávaný stav pri written=false."


def detect_rollback_conflicts(project_root: Path, manifest: dict[str, Any]) -> tuple[str, ...]:
    """Vráti zoznam ROLLBACK_CONFLICT problémov pred spustením obnovy."""
    valid = validate_manifest_payload(manifest)
    if valid.is_fail:
        return (valid.error or "MANIFEST_INVALID",)
    conflicts: list[str] = []
    for rel_path, entry in valid.unwrap()["files"].items():
        conflict = _check_entry_conflict(project_root / rel_path, rel_path, entry)
        if conflict is not None:
            conflicts.append(conflict)
    return tuple(conflicts)


def serialize_undo_snapshot(snapshot: UndoSnapshot) -> dict[str, Any]:
    """Serializuje UndoSnapshot do JSON-kompatibilného slovníka."""
    return {
        "entries": [
            {"rel_path": e.rel_path, "existed": e.existed, "original_content": e.original_content}
            for e in snapshot.entries
        ]
    }


def deserialize_undo_snapshot(raw: dict[str, Any]) -> UndoSnapshot:
    """Deserializuje a zvaliduje UndoSnapshot z JSON slovníka."""
    raw_entries = raw.get("entries")
    if not isinstance(raw_entries, list):
        raise ValueError("Pole 'entries' v undo snapshote musí byť zoznam.")
    entries: list[UndoEntry] = []
    for item in raw_entries:
        if not isinstance(item, dict):
            raise ValueError("Položka undo snapshotu musí byť objekt.")
        rel, existed, content = item.get("rel_path"), item.get("existed"), item.get("original_content", "")
        if not isinstance(rel, str) or not isinstance(existed, bool) or not isinstance(content, str):
            raise ValueError("Neplatné polia v položke undo snapshotu.")
        entries.append(UndoEntry(rel_path=validate_relative_path(rel), existed=existed, original_content=content))
    return UndoSnapshot(entries=tuple(entries))


@dataclass(frozen=True, slots=True)
class ProjectFsRepository:
    """Bezpečný prístup k zdrojovým súborom projektu, undo zálohám a prompt výstupom."""

    project_root: Path
    out_rel_dir: str = field(default=PROMPT_OUT_DIR)
    undo_rel_path: str = field(default=UNDO_SNAPSHOT_PATH)

    def _has_symlink_component(self, rel_path: str) -> bool:
        current = self.project_root
        for part in Path(rel_path).parts:
            current = current / part
            if current.is_symlink():
                return True
        return False

    def _resolve_safe(self, rel_path: str) -> Result[tuple[str, Path]]:
        try:
            clean_rel = validate_relative_path(rel_path)
            if self._has_symlink_component(clean_rel):
                return Result.fail(f"Cesta '{clean_rel}' obsahuje symlink.", error_code="SYMLINK_FORBIDDEN")
            candidate = self.project_root / clean_rel
            root_resolved = self.project_root.resolve()
            candidate_resolved = candidate.resolve()
        except (ValueError, OSError) as exc:
            return Result.fail(f"Neplatná cesta '{rel_path}': {exc}", error_code="INVALID_PATH")
        if not candidate_resolved.is_relative_to(root_resolved):
            return Result.fail(f"Cesta '{clean_rel}' smeruje mimo koreň projektu.", error_code="INVALID_PATH")
        return Result.ok((clean_rel, candidate))

    def read_file(self, rel_path: str) -> Result[str]:
        """Bezpečne prečíta zdrojový súbor podľa relatívnej cesty."""
        resolved = self._resolve_safe(rel_path)
        if resolved.is_fail:
            return Result.fail(resolved.error or "Neplatná cesta", resolved.error_code or "INVALID_PATH")
        return read_text_safe(resolved.unwrap()[1])

    def write_file(self, rel_path: str, content: str) -> Result[Path]:
        """Atomicky zapíše zdrojový súbor podľa relatívnej cesty."""
        resolved = self._resolve_safe(rel_path)
        if resolved.is_fail:
            return Result.fail(resolved.error or "Neplatná cesta", resolved.error_code or "INVALID_PATH")
        return atomic_write_text(resolved.unwrap()[1], content)

    def delete_file(self, rel_path: str) -> Result[bool]:
        """Bezpečne zmaže zdrojový súbor podľa relatívnej cesty."""
        resolved = self._resolve_safe(rel_path)
        if resolved.is_fail:
            return Result.fail(resolved.error or "Neplatná cesta", resolved.error_code or "INVALID_PATH")
        return delete_file_safe(resolved.unwrap()[1])

    def _collect_undo_entries(self, rel_paths: Sequence[str]) -> Result[tuple[UndoEntry, ...]]:
        entries: list[UndoEntry] = []
        seen: set[str] = set()
        for raw_rel in rel_paths:
            resolved = self._resolve_safe(raw_rel)
            if resolved.is_fail:
                return Result.fail(resolved.error or "Neplatná cesta", error_code=resolved.error_code or "INVALID_PATH")
            clean_rel, full_path = resolved.unwrap()
            if clean_rel in seen:
                continue
            seen.add(clean_rel)
            if not full_path.exists():
                entries.append(UndoEntry(rel_path=clean_rel, existed=False))
                continue
            content_res = read_text_safe(full_path)
            if content_res.is_fail:
                return Result.fail(content_res.error or "Chyba čítania zálohy", content_res.error_code or "IO_ERROR")
            entries.append(UndoEntry(rel_path=clean_rel, existed=True, original_content=content_res.unwrap()))
        return Result.ok(tuple(entries))

    def create_undo_snapshot(self, rel_paths: Sequence[str]) -> Result[UndoSnapshot]:
        """Vytvorí a uloží undo snapshot pre zadané relatívne cesty."""
        entries_res = self._collect_undo_entries(rel_paths)
        if entries_res.is_fail:
            return Result.fail(entries_res.error or "Chyba zberu zálohy", entries_res.error_code or "IO_ERROR")
        snapshot = UndoSnapshot(entries=entries_res.unwrap())
        payload = serialize_undo_snapshot(snapshot)
        last_path = self.project_root / self.undo_rel_path
        save_res = atomic_write_json(last_path, payload)
        if save_res.is_fail:
            return Result.fail(save_res.error or "Chyba uloženia zálohy", save_res.error_code or "IO_ERROR")
        hist_save = self._save_rotating_history(last_path.parent, payload)
        if hist_save.is_fail:
            return Result.fail(hist_save.error or "Chyba histórie záloh", hist_save.error_code or "IO_ERROR")
        return Result.ok(snapshot)

    def load_undo_snapshot(self) -> Result[UndoSnapshot]:
        """Načíta posledný uložený undo snapshot (rotujúca história alebo last_undo.json)."""
        last_path = self.project_root / self.undo_rel_path
        history_files = self._list_history_files(last_path.parent)
        raw_res = read_json_object(history_files[-1] if history_files else last_path)
        if raw_res.is_fail:
            return Result.fail(raw_res.error or "Chyba čítania zálohy", raw_res.error_code or "IO_ERROR")
        try:
            return Result.ok(deserialize_undo_snapshot(raw_res.unwrap()))
        except ValueError as exc:
            return Result.fail(f"Neplatný undo snapshot: {exc}", error_code="UNDO_ERROR")

    def _resolve_undo_target(self, snapshot: UndoSnapshot | None) -> Result[tuple[UndoSnapshot, Path | None]]:
        if snapshot is not None:
            return Result.ok((snapshot, None))
        last_path = self.project_root / self.undo_rel_path
        history_files = self._list_history_files(last_path.parent)
        used_history = history_files[-1] if history_files else None
        loaded = self.load_undo_snapshot()
        if loaded.is_fail:
            return Result.fail(loaded.error or "Chýba undo snapshot", loaded.error_code or "UNDO_ERROR")
        return Result.ok((loaded.unwrap(), used_history))

    def restore_undo_snapshot(self, snapshot: UndoSnapshot | None = None) -> Result[tuple[str, ...]]:
        """Obnoví pôvodný obsah súborov zo snapshotu alebo najnovšej histórie undo."""
        target_res = self._resolve_undo_target(snapshot)
        if target_res.is_fail:
            return Result.fail(target_res.error or "Chýba undo snapshot", target_res.error_code or "UNDO_ERROR")
        active, used_history_file = target_res.unwrap()
        restored: list[str] = []
        for entry in active.entries:
            res = self.write_file(entry.rel_path, entry.original_content) if entry.existed else self.delete_file(entry.rel_path)
            if res.is_fail:
                return Result.fail(res.error or "Obnova zlyhala", res.error_code or "IO_ERROR")
            restored.append(entry.rel_path)
        if used_history_file is not None:
            _log_if_fail(delete_file_safe(used_history_file), f"Zmazanie použitej undo zálohy {used_history_file}")
            self._sync_last_undo_from_history()
        return Result.ok(tuple(restored))

    def count_undo_snapshots(self) -> int:
        """Vráti aktuálny počet dostupných undo snapshotov na disku."""
        last_path = self.project_root / self.undo_rel_path
        history_files = self._list_history_files(last_path.parent)
        return len(history_files) if history_files else (1 if last_path.is_file() else 0)

    def _list_history_files(self, history_dir: Path) -> list[Path]:
        if not history_dir.is_dir():
            return []
        try:
            return sorted(history_dir.glob(UNDO_HISTORY_GLOB))
        except OSError as exc:
            _LOG.warning("Nepodarilo sa načítať históriu undo v %s: %s", history_dir, exc)
            return []

    def _save_rotating_history(self, history_dir: Path, payload: dict[str, Any]) -> Result[Path]:
        existing = self._list_history_files(history_dir)
        nums = [int(p.stem[len(UNDO_HISTORY_PREFIX):]) for p in existing if p.stem[len(UNDO_HISTORY_PREFIX):].isdigit()]
        hist_path = history_dir / f"{UNDO_HISTORY_PREFIX}{(max(nums, default=0) + 1):04d}.json"
        res = atomic_write_json(hist_path, payload)
        if res.is_fail:
            return res
        for obsolete in self._list_history_files(history_dir)[:-MAX_UNDO_HISTORY]:
            _log_if_fail(delete_file_safe(obsolete), f"Čistenie starej undo zálohy {obsolete}")
        return res

    def _sync_last_undo_from_history(self) -> None:
        last_path = self.project_root / self.undo_rel_path
        remaining = self._list_history_files(last_path.parent)
        if not remaining:
            _log_if_fail(delete_file_safe(last_path), f"Zmazanie {last_path}")
            return
        prev_res = read_json_object(remaining[-1])
        if prev_res.is_fail:
            _LOG.warning("Čítanie predchádzajúcej undo zálohy zlyhalo: %s", prev_res.error)
            return
        _log_if_fail(atomic_write_json(last_path, prev_res.unwrap()), f"Synchronizácia {last_path}")

    def _clear_old_prompts(self, out_dir: Path) -> Result[None]:
        dir_res = ensure_dir(out_dir)
        if dir_res.is_fail:
            return Result.fail(dir_res.error or "Chyba vytvorenia priečinka", error_code="IO_ERROR")
        try:
            old_files = list(out_dir.glob(PROMPT_FILE_GLOB))
        except OSError as exc:
            return Result.fail(f"Chyba prehľadávania {out_dir}: {exc}", error_code="IO_ERROR")
        for old_file in old_files:
            del_res = delete_file_safe(old_file)
            if del_res.is_fail:
                return Result.fail(del_res.error or "Chyba mazania", error_code="IO_ERROR")
        return Result.ok(None)

    def _resolve_screenshot_path(self, filename: str) -> Result[Path]:
        clean_name = Path(filename.strip()).name
        if not clean_name or clean_name != filename.strip() or ".." in clean_name:
            return Result.fail(f"Neplatný názov screenshotu: '{filename}'.", "INVALID_PATH")
        if Path(clean_name).suffix.lower() not in ALLOWED_SCREENSHOT_EXTS:
            return Result.fail(f"Nepodporovaná prípona screenshotu: '{clean_name}'.", "INVALID_EXT")
        return Result.ok(self.project_root / SCREENSHOTS_DIR / clean_name)

    def save_screenshot(self, filename: str, data: bytes) -> Result[Path]:
        """Atomicky uloží obrázok screenshotu do .codeup/screenshots."""
        if not data:
            return Result.fail("Obsah screenshotu je prázdny.", "EMPTY_DATA")
        path_res = self._resolve_screenshot_path(filename)
        if path_res.is_fail:
            return path_res
        target = path_res.unwrap()
        dir_res = ensure_dir(target.parent)
        if dir_res.is_fail:
            return Result.fail(dir_res.error or "Chyba vytvorenia priečinka", "IO_ERROR")
        tmp = target.with_suffix(target.suffix + ".tmp")
        try:
            tmp.write_bytes(data)
            tmp.replace(target)
        except OSError as exc:
            return Result.fail(f"Zápis screenshotu zlyhal: {exc}", "IO_ERROR")
        return Result.ok(target)

    def list_screenshots(self) -> Result[tuple[Path, ...]]:
        """Vráti zoradený zoznam dočasných screenshotov v .codeup/screenshots."""
        shot_dir = self.project_root / SCREENSHOTS_DIR
        if not shot_dir.is_dir():
            return Result.ok(())
        try:
            items = sorted(p for p in shot_dir.iterdir() if p.is_file() and p.suffix.lower() in ALLOWED_SCREENSHOT_EXTS)
        except OSError as exc:
            return Result.fail(f"Čítanie screenshotov zlyhalo: {exc}", "IO_ERROR")
        return Result.ok(tuple(items))

    def delete_screenshot(self, filename: str) -> Result[bool]:
        """Bezpečne odstráni dočasný screenshot z .codeup/screenshots."""
        path_res = self._resolve_screenshot_path(filename)
        if path_res.is_fail:
            return Result.fail(path_res.error or "Neplatný názov screenshotu", "INVALID_PATH")
        return delete_file_safe(path_res.unwrap())

    def write_prompt_text(self, content: str) -> Result[Path]:
        """Atomicky zapíše hlavný vyrenderovaný prompt do .codeup/prompt.txt."""
        return self.write_file(PROMPT_TXT_PATH, content)

    def write_prompt_pack(self, parts: Sequence[str]) -> Result[tuple[Path, ...]]:
        """Vymaže staré prompt_*.txt a atomicky zapíše prompt_01..N.txt."""
        out_dir = self.project_root / self.out_rel_dir
        clear_res = self._clear_old_prompts(out_dir)
        if clear_res.is_fail:
            return Result.fail(clear_res.error or "Chyba čistenia promptov", error_code="IO_ERROR")
        written: list[Path] = []
        for idx, content in enumerate(parts, start=1):
            target = out_dir / f"{PROMPT_FILE_PREFIX}{idx:02d}.txt"
            write_res = atomic_write_text(target, content)
            if write_res.is_fail:
                return Result.fail(write_res.error or "Chyba zápisu promptu", error_code="IO_ERROR")
            written.append(target)
        return Result.ok(tuple(written))

    def write_transaction_manifest(self, backup_dir: Path, manifest: dict[str, Any]) -> Result[Path]:
        """Zvaliduje a atomicky zapíše transakčný manifest (temp + flush + fsync + validácia + os.replace)."""
        valid = validate_manifest_payload(manifest)
        if valid.is_fail:
            return Result.fail(valid.error or "Neplatný manifest.", valid.error_code or "MANIFEST_INVALID")
        dir_res = ensure_dir(backup_dir)
        if dir_res.is_fail:
            return Result.fail(dir_res.error or "Chyba vytvorenia priečinka zálohy.", "IO_ERROR")
        target = backup_dir / MANIFEST_FILENAME
        serialized = json.dumps(valid.unwrap(), ensure_ascii=False, indent=2)
        fd, tmp_name = tempfile.mkstemp(prefix=".manifest.", suffix=".tmp", dir=str(backup_dir))
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(serialized)
                handle.flush()
                os.fsync(handle.fileno())
            verify_res = self.read_transaction_manifest_file(tmp_path)
            if verify_res.is_fail:
                tmp_path.unlink(missing_ok=True)
                return Result.fail(verify_res.error or "Validácia temp manifestu zlyhala.", "MANIFEST_INVALID")
            os.replace(tmp_path, target)
            return Result.ok(target)
        except OSError as exc:
            tmp_path.unlink(missing_ok=True)
            return Result.fail(f"Atomický zápis manifestu zlyhal: {exc}", "IO_ERROR")

    def read_transaction_manifest_file(self, manifest_path: Path) -> Result[dict[str, Any]]:
        """Načíta a zvaliduje transakčný manifest zo zadanej cesty."""
        raw_res = read_json_object(manifest_path)
        if raw_res.is_fail:
            return Result.fail(raw_res.error or "Chyba čítania manifestu.", raw_res.error_code or "IO_ERROR")
        return validate_manifest_payload(raw_res.unwrap())

    def read_transaction_manifest(self, backup_dir: Path) -> Result[dict[str, Any]]:
        """Načíta a zvaliduje transakčný manifest z priečinka zálohy."""
        return self.read_transaction_manifest_file(backup_dir / MANIFEST_FILENAME)

    def check_rollback_conflicts(self, manifest: dict[str, Any]) -> tuple[str, ...]:
        """Skontroluje ROLLBACK_CONFLICT pre všetky súbory v transakčnom manifeste."""
        return detect_rollback_conflicts(self.project_root, manifest)
