from __future__ import annotations
#FP: [V3|repo:C] | Bezpečné čítanie/zápis zdrojových súborov, screenshotov a čistý zápis .codeup/out/prompt_01..N.txt.

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from src.domain.constants import ALLOWED_SCREENSHOT_EXTS, PROMPT_FILE_PATH, PROMPT_OUT_DIR, SCREENSHOTS_DIR
from src.domain.result import Result
from src.repositories.fs_atomic import (
    atomic_write_bytes,
    atomic_write_text,
    delete_file_safe,
    ensure_dir,
    read_text_safe,
    validate_safe_path,
)

PROMPT_FILE_PREFIX: Final[str] = "prompt_"
PROMPT_FILE_GLOB: Final[str] = "prompt_*.txt"


@dataclass(frozen=True, slots=True)
class ProjectFsRepository:
    """Bezpečný prístup k zdrojovým súborom projektu, screenshotom a prompt výstupom."""

    project_root: Path
    out_rel_dir: str = field(default=PROMPT_OUT_DIR)

    def read_file(self, rel_path: str) -> Result[str]:
        res = validate_safe_path(self.project_root, rel_path)
        return read_text_safe(res.unwrap()[1]) if res.is_ok else Result.fail(res.error or "Neplatná cesta", res.error_code or "INVALID_PATH")

    def write_file(self, rel_path: str, content: str) -> Result[Path]:
        res = validate_safe_path(self.project_root, rel_path)
        return atomic_write_text(res.unwrap()[1], content) if res.is_ok else Result.fail(res.error or "Neplatná cesta", res.error_code or "INVALID_PATH")

    def delete_file(self, rel_path: str) -> Result[bool]:
        res = validate_safe_path(self.project_root, rel_path)
        return delete_file_safe(res.unwrap()[1]) if res.is_ok else Result.fail(res.error or "Neplatná cesta", res.error_code or "INVALID_PATH")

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
        clean = Path(filename.strip()).name
        if not clean or clean != filename.strip() or ".." in clean:
            return Result.fail(f"Neplatný názov screenshotu: '{filename}'.", "INVALID_PATH")
        if Path(clean).suffix.lower() not in ALLOWED_SCREENSHOT_EXTS:
            return Result.fail(f"Nepodporovaná prípona screenshotu: '{clean}'.", "INVALID_EXT")
        return Result.ok(self.project_root / SCREENSHOTS_DIR / clean)

    def save_screenshot(self, filename: str, data: bytes) -> Result[Path]:
        if not data:
            return Result.fail("Obsah screenshotu je prázdny.", "EMPTY_DATA")
        path_res = self._resolve_screenshot_path(filename)
        return atomic_write_bytes(path_res.unwrap(), data) if path_res.is_ok else path_res

    def list_screenshots(self) -> Result[tuple[Path, ...]]:
        shot_dir = self.project_root / SCREENSHOTS_DIR
        if not shot_dir.is_dir():
            return Result.ok(())
        try:
            items = sorted(p for p in shot_dir.iterdir() if p.is_file() and p.suffix.lower() in ALLOWED_SCREENSHOT_EXTS)
        except OSError as exc:
            return Result.fail(f"Čítanie screenshotov zlyhalo: {exc}", "IO_ERROR")
        return Result.ok(tuple(items))

    def delete_screenshot(self, filename: str) -> Result[bool]:
        path_res = self._resolve_screenshot_path(filename)
        if path_res.is_fail:
            return Result.fail(path_res.error or "Neplatný názov screenshotu", "INVALID_PATH")
        return delete_file_safe(path_res.unwrap())

    def write_prompt_text(self, content: str) -> Result[Path]:
        return self.write_file(PROMPT_FILE_PATH, content)

    def write_prompt_pack(self, parts: Sequence[str]) -> Result[tuple[Path, ...]]:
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
