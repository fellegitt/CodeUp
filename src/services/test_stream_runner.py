from __future__ import annotations
#FP: [V3|svc:C] | Streamované spúšťanie testov s priebežným hlásením progresu pre TestRunnerDialog.
#FD: id=svc.test_stream_runner | triggers=run_command_streaming | inputs=command,cwd,on_progress,cancel_token | outputs=Result[TestResult]

from collections.abc import Callable, Mapping, Sequence
import os
from pathlib import Path
import re
import subprocess
import time
from typing import Protocol

from src.domain.constants import COMMAND_TIMEOUT_SEC, UTF8_ENCODING
from src.domain.models_patch import TestProgressEvent, TestResult
from src.domain.result import Result
from src.services.command_runner import (
    compact_error_output,
    extract_failed_tests,
    resolve_venv_executable,
    terminate_process,
)
from src.utils.text_utils import normalize_newlines

_PYTEST_STATUS_RE = re.compile(r"^(.+?::\S+)\s+(PASSED|FAILED|ERROR|SKIPPED)\b")
_PYTEST_COLLECTED_RE = re.compile(r"\bcollected\s+(\d+)\s+items?\b")
_PYTEST_PERCENT_RE = re.compile(r"\[\s*(\d+)%\s*\]\s*$")


class _CancelTokenProtocol(Protocol):
    @property
    def is_cancelled(self) -> bool: ...


def _prepare_streaming_args(command: Sequence[str], work_dir: Path | None) -> list[str]:
    args = resolve_venv_executable([str(p) for p in command if str(p).strip()], work_dir)
    if args and any("pytest" in part.lower() for part in args[:2]):
        filtered = [part for part in args if part not in ("-q", "--quiet")]
        return filtered if ("-v" in filtered or "--verbose" in filtered) else [*filtered, "-v"]
    return args


def _compute_percent(passed: int, failed: int, total: int, line_pct: int) -> int:
    if line_pct > 0:
        return max(0, min(100, line_pct))
    if total > 0:
        return max(0, min(100, int(round(((passed + failed) / total) * 100))))
    return 0


def _emit_line_progress(
    line: str, passed: int, failed: int, total: int, fail_lines: list[str], cur: str,
    on_progress: Callable[[TestProgressEvent], None] | None,
) -> tuple[int, int, int, str]:
    stripped = line.strip()
    if col_match := _PYTEST_COLLECTED_RE.search(stripped):
        total = int(col_match.group(1))
        if on_progress is not None:
            on_progress(TestProgressEvent(cur, passed, failed, "\n".join(fail_lines[-200:]), False, total, 0))
        return passed, failed, total, cur
    match = _PYTEST_STATUS_RE.match(stripped)
    pct_match = _PYTEST_PERCENT_RE.search(stripped)
    line_pct = int(pct_match.group(1)) if pct_match else 0
    notify = False
    if match:
        cur, status = match.group(1), match.group(2)
        if status == "PASSED":
            passed += 1
        elif status in ("FAILED", "ERROR"):
            failed += 1
            fail_lines.append(line.rstrip())
        notify = True
    elif line.lstrip().startswith(("FAILED ", "ERROR ", "E   ")):
        fail_lines.append(line.rstrip())
        notify = True
    if notify and on_progress is not None:
        pct = _compute_percent(passed, failed, total, line_pct)
        on_progress(TestProgressEvent(cur, passed, failed, "\n".join(fail_lines[-200:]), False, total, pct))
    return passed, failed, total, cur


def _drain_stream(
    proc: subprocess.Popen[str], display_cmd: str, started: float, timeout_sec: int | float,
    cancel_token: _CancelTokenProtocol | None, on_progress: Callable[[TestProgressEvent], None] | None,
) -> Result[tuple[list[str], list[str], int, int, int, str]]:
    passed, failed, total, cur, out_lines, fail_lines = 0, 0, 0, display_cmd, [], []
    if on_progress is not None:
        on_progress(TestProgressEvent(current_test=cur))
    assert proc.stdout is not None
    while True:
        if cancel_token is not None and cancel_token.is_cancelled:
            terminate_process(proc)
            return Result.fail(f"Príkaz '{display_cmd}' bol zrušený.", error_code="COMMAND_CANCELLED")
        if time.monotonic() - started > timeout_sec:
            terminate_process(proc)
            return Result.fail(f"Príkaz '{display_cmd}' vypršal po {timeout_sec}s.", error_code="COMMAND_TIMEOUT")
        raw = proc.stdout.readline()
        if raw == "" and proc.poll() is not None:
            break
        if not raw:
            continue
        clean = normalize_newlines(raw).rstrip("\n")
        out_lines.append(clean)
        passed, failed, total, cur = _emit_line_progress(clean, passed, failed, total, fail_lines, cur, on_progress)
    return Result.ok((out_lines, fail_lines, passed, failed, total, cur))


def run_command_streaming(
    command: Sequence[str],
    cwd: Path | str | None = None,
    timeout_sec: int | float = COMMAND_TIMEOUT_SEC,
    env: Mapping[str, str] | None = None,
    cancel_token: _CancelTokenProtocol | None = None,
    on_progress: Callable[[TestProgressEvent], None] | None = None,
) -> Result[TestResult]:
    """Spustí testovací príkaz so streamovaním priebežných výsledkov riadok po riadku."""
    # FUNCTION-EXCEPTION: streaming_process_runner
    work_dir = Path(cwd) if cwd is not None else None
    if work_dir is not None and not work_dir.is_dir():
        return Result.fail(f"Pracovný priečinok neexistuje: {work_dir}", error_code="INVALID_CWD")
    args = _prepare_streaming_args(command, work_dir)
    if not args:
        return Result.fail("Príkaz na spustenie nesmie byť prázdny.", error_code="EMPTY_COMMAND")
    display_cmd, started = " ".join(args), time.monotonic()
    try:
        proc = subprocess.Popen(
            args, cwd=work_dir, env=({**os.environ, **env} if env is not None else None),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding=UTF8_ENCODING, errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except OSError as exc:
        return Result.fail(f"Spustenie príkazu '{display_cmd}' zlyhalo: {exc}", error_code="COMMAND_OS_ERROR")
    stream_res = _drain_stream(proc, display_cmd, started, timeout_sec, cancel_token, on_progress)
    if stream_res.is_fail:
        return Result.fail(stream_res.error or "Streamovanie zlyhalo.", stream_res.error_code or "COMMAND_ERROR")
    out_lines, fail_lines, passed_cnt, failed_cnt, total_cnt, cur = stream_res.unwrap()
    exit_code = proc.returncode if proc.returncode is not None else 1
    stdout_all, ok = "\n".join(out_lines), exit_code == 0
    stderr_summary = "" if ok else compact_error_output(stdout_all, "")
    if on_progress is not None:
        on_progress(TestProgressEvent(
            cur, passed_cnt, failed_cnt if ok else max(1, failed_cnt),
            stderr_summary or "\n".join(fail_lines[-200:]), True,
            max(total_cnt, passed_cnt + failed_cnt), 100,
        ))
    return Result.ok(TestResult(
        command=display_cmd, passed=ok, exit_code=exit_code, duration_sec=max(0.0, time.monotonic() - started),
        stdout=stdout_all, stderr=stderr_summary, failed_tests=() if ok else extract_failed_tests(stdout_all),
    ))
