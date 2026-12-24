from __future__ import annotations
#FP: [V3|repo:C] | Čítanie/zápis zdrojových súborov, undo snapshot a čistý zápis .codeup/out/prompt_01..N.txt.

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from src.domain.constants import HISTORY_DIR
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

PROMPT_OUT_DIR: Final[str] = ".codeup/out"
UNDO_SNAPSHOT_PATH: Final[str] = f"{HISTORY_DIR}/last_undo.json"
UNDO_HISTORY_PREFIX: Final[str] = "undo_"
UNDO_HISTORY_GLOB: Final[str] = "undo_*.json"
MAX_UNDO_HISTORY: Final[int] = 10
PROMPT_FILE_PREFIX: Final[str] = "prompt_"
PROMPT_FILE_GLOB: Final[str] = "prompt_*.txt"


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


def _serialize_snapshot(snapshot: UndoSnapshot) -> dict[str, Any]:
    return {
        "entries": [
            {"rel_path": e.rel_path, "existed": e.existed, "original_content": e.original_content}
            for e in snapshot.entries
        ]
    }


def _deserialize_snapshot(raw: dict[str, Any]) -> UndoSnapshot:
    raw_entries = raw.get("entries")
    if not isinstance(raw_entries, list):
        raise ValueError("Pole 'entries' v undo snapshote musí byť zoznam.")
    entries: list[UndoEntry] = []
    for item in raw_entries:
        if not isinstance(item, dict):
            raise ValueError("Položka undo snapshotu musí byť objekt.")
        rel = item.get("rel_path")
        existed = item.get("existed")
        content = item.get("original_content", "")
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

    def _resolve_safe(self, rel_path: str) -> Result[tuple[str, Path]]:
        try:
            clean_rel = validate_relative_path(rel_path)
        except ValueError as exc:
            return Result.fail(str(exc), error_code="INVALID_PATH")
        candidate = self.project_root / clean_rel
        try:
            root_resolved = self.project_root.resolve()
            candidate_resolved = candidate.resolve()
        except OSError as exc:
            return Result.fail(f"Chyba vyhodnotenia cesty '{clean_rel}': {exc}", error_code="INVALID_PATH")
        if not candidate_resolved.is_relative_to(root_resolved):
            return Result.fail(
                f"Cesta '{clean_rel}' smeruje mimo koreň projektu.",
                error_code="INVALID_PATH",
            )
        return Result.ok((clean_rel, candidate))

    def read_file(self, rel_path: str) -> Result[str]:
        """Bezpečne prečíta zdrojový súbor podľa relatívnej cesty."""
        resolved = self._resolve_safe(rel_path)
        if resolved.is_fail:
            return Result.fail(resolved.error or "Neplatná cesta", error_code="INVALID_PATH")
        return read_text_safe(resolved.unwrap()[1])

    def write_file(self, rel_path: str, content: str) -> Result[Path]:
        """Atomicky zapíše zdrojový súbor podľa relatívnej cesty."""
        resolved = self._resolve_safe(rel_path)
        if resolved.is_fail:
            return Result.fail(resolved.error or "Neplatná cesta", error_code="INVALID_PATH")
        return atomic_write_text(resolved.unwrap()[1], content)

    def delete_file(self, rel_path: str) -> Result[bool]:
        """Bezpečne zmaže zdrojový súbor podľa relatívnej cesty."""
        resolved = self._resolve_safe(rel_path)
        if resolved.is_fail:
            return Result.fail(resolved.error or "Neplatná cesta", error_code="INVALID_PATH")
        return delete_file_safe(resolved.unwrap()[1])

    def create_undo_snapshot(self, rel_paths: Sequence[str]) -> Result[UndoSnapshot]:
        """Vytvorí a uloží undo snapshot pre zadané relatívne cesty."""
        entries: list[UndoEntry] = []
        seen: set[str] = set()
        for raw_rel in rel_paths:
            resolved = self._resolve_safe(raw_rel)
            if resolved.is_fail:
                return Result.fail(resolved.error or "Neplatná cesta", error_code="INVALID_PATH")
            clean_rel, full_path = resolved.unwrap()
            if clean_rel in seen:
                continue
            seen.add(clean_rel)
            if not full_path.exists():
                entries.append(UndoEntry(rel_path=clean_rel, existed=False))
                continue
            content_res = read_text_safe(full_path)
            if content_res.is_fail:
                return Result.fail(content_res.error or "Chyba čítania zálohy", error_code=content_res.error_code or "IO_ERROR")
            entries.append(UndoEntry(rel_path=clean_rel, existed=True, original_content=content_res.unwrap()))
        snapshot = UndoSnapshot(entries=tuple(entries))
        payload = _serialize_snapshot(snapshot)
        last_path = self.project_root / self.undo_rel_path
        save_res = atomic_write_json(last_path, payload)
        if save_res.is_fail:
            return Result.fail(save_res.error or "Chyba uloženia zálohy", error_code=save_res.error_code or "IO_ERROR")
        hist_save = self._save_rotating_history(last_path.parent, payload)
        if hist_save.is_fail:
            return Result.fail(hist_save.error or "Chyba histórie záloh", error_code=hist_save.error_code or "IO_ERROR")
        return Result.ok(snapshot)

    def load_undo_snapshot(self) -> Result[UndoSnapshot]:
        """Načíta posledný uložený undo snapshot (rotujúca história alebo last_undo.json)."""
        last_path = self.project_root / self.undo_rel_path
        history_files = self._list_history_files(last_path.parent)
        target_path = history_files[-1] if history_files else last_path
        raw_res = read_json_object(target_path)
        if raw_res.is_fail:
            return Result.fail(raw_res.error or "Chyba čítania zálohy", error_code=raw_res.error_code or "IO_ERROR")
        try:
            return Result.ok(_deserialize_snapshot(raw_res.unwrap()))
        except ValueError as exc:
            return Result.fail(f"Neplatný undo snapshot: {exc}", error_code="UNDO_ERROR")

    def restore_undo_snapshot(self, snapshot: UndoSnapshot | None = None) -> Result[tuple[str, ...]]:
        """Obnoví pôvodný obsah súborov zo snapshotu alebo najnovšej histórie undo."""
        active = snapshot
        used_history_file: Path | None = None
        if active is None:
            last_path = self.project_root / self.undo_rel_path
            history_files = self._list_history_files(last_path.parent)
            if history_files:
                used_history_file = history_files[-1]
            loaded = self.load_undo_snapshot()
            if loaded.is_fail:
                return Result.fail(loaded.error or "Chýba undo snapshot", error_code=loaded.error_code or "UNDO_ERROR")
            active = loaded.unwrap()
        restored: list[str] = []
        for entry in active.entries:
            res = self.write_file(entry.rel_path, entry.original_content) if entry.existed else self.delete_file(entry.rel_path)
            if res.is_fail:
                return Result.fail(res.error or "Obnova zlyhala", error_code=res.error_code or "IO_ERROR")
            restored.append(entry.rel_path)
        if used_history_file is not None:
            delete_file_safe(used_history_file)
            self._sync_last_undo_from_history()
        return Result.ok(tuple(restored))

    def count_undo_snapshots(self) -> int:
        """Vráti aktuálny počet dostupných undo snapshotov na disku."""
        last_path = self.project_root / self.undo_rel_path
        history_files = self._list_history_files(last_path.parent)
        if history_files:
            return len(history_files)
        return 1 if last_path.is_file() else 0

    def _list_history_files(self, history_dir: Path) -> list[Path]:
        if not history_dir.is_dir():
            return []
        try:
            return sorted(history_dir.glob(UNDO_HISTORY_GLOB))
        except OSError:
            return []

    def _save_rotating_history(self, history_dir: Path, payload: dict[str, Any]) -> Result[Path]:
        existing = self._list_history_files(history_dir)
        next_idx = 1
        for path in existing:
            stem_num = path.stem[len(UNDO_HISTORY_PREFIX):]
            if stem_num.isdigit():
                next_idx = max(next_idx, int(stem_num) + 1)
        hist_path = history_dir / f"{UNDO_HISTORY_PREFIX}{next_idx:04d}.json"
        res = atomic_write_json(hist_path, payload)
        if res.is_fail:
            return res
        updated = self._list_history_files(history_dir)
        for obsolete in updated[:-MAX_UNDO_HISTORY]:
            delete_file_safe(obsolete)
        return res

    def _sync_last_undo_from_history(self) -> None:
        last_path = self.project_root / self.undo_rel_path
        remaining = self._list_history_files(last_path.parent)
        if not remaining:
            delete_file_safe(last_path)
            return
        prev_res = read_json_object(remaining[-1])
        if prev_res.is_ok:
            atomic_write_json(last_path, prev_res.unwrap())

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
