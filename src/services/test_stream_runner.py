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
from src.services.command_runner import compact_error_output, extract_failed_tests
from src.utils.text_utils import normalize_newlines

_PYTEST_STATUS_RE = re.compile(r"^(.+?::\S+)\s+(PASSED|FAILED|ERROR|SKIPPED)\b")


class _CancelTokenProtocol(Protocol):
    @property
    def is_cancelled(self) -> bool: ...


def _resolve_venv_executable(cmd: str, work_dir: Path | None) -> str:
    if "/" in cmd or "\\" in cmd or work_dir is None:
        return cmd
    sub_dir = "Scripts" if os.name == "nt" else "bin"
    candidates = [f"{cmd}.exe", cmd] if (os.name == "nt" and not cmd.lower().endswith(".exe")) else [cmd]
    for venv_name in (".venv", "venv"):
        for exe_name in candidates:
            candidate = work_dir / venv_name / sub_dir / exe_name
            if candidate.is_file():
                return str(candidate)
    return cmd


def _prepare_streaming_args(command: Sequence[str], work_dir: Path | None) -> list[str]:
    args = [str(part) for part in command if str(part).strip()]
    if not args:
        return []
    args = [_resolve_venv_executable(args[0], work_dir), *args[1:]]
    is_pytest = any("pytest" in part.lower() for part in args[:2])
    if is_pytest:
        filtered = [part for part in args if part not in ("-q", "--quiet")]
        if "-v" not in filtered and "--verbose" not in filtered:
            filtered.append("-v")
        return filtered
    return args


def _terminate(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=1.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=1.0)
    except OSError:
        return


def _emit_line_progress(
    line: str,
    passed_count: int,
    failed_count: int,
    failure_lines: list[str],
    current_test: str,
    on_progress: Callable[[TestProgressEvent], None] | None,
) -> tuple[int, int, str]:
    match = _PYTEST_STATUS_RE.match(line.strip())
    if match:
        test_name, status = match.group(1), match.group(2)
        current_test = test_name
        if status == "PASSED":
            passed_count += 1
        elif status in ("FAILED", "ERROR"):
            failed_count += 1
            failure_lines.append(line.rstrip())
        if on_progress is not None:
            on_progress(
                TestProgressEvent(
                    current_test=current_test,
                    passed_count=passed_count,
                    failed_count=failed_count,
                    failure_log="\n".join(failure_lines[-200:]),
                )
            )
    elif line.lstrip().startswith(("FAILED ", "ERROR ", "E   ")):
        failure_lines.append(line.rstrip())
        if on_progress is not None:
            on_progress(
                TestProgressEvent(
                    current_test=current_test,
                    passed_count=passed_count,
                    failed_count=failed_count,
                    failure_log="\n".join(failure_lines[-200:]),
                )
            )
    return passed_count, failed_count, current_test


def run_command_streaming(
    command: Sequence[str],
    cwd: Path | str | None = None,
    timeout_sec: int | float = COMMAND_TIMEOUT_SEC,
    env: Mapping[str, str] | None = None,
    cancel_token: _CancelTokenProtocol | None = None,
    on_progress: Callable[[TestProgressEvent], None] | None = None,
) -> Result[TestResult]:
    """Spustí testovací príkaz so streamovaním priebežných výsledkov riadok po riadku."""
    work_dir = Path(cwd) if cwd is not None else None
    if work_dir is not None and not work_dir.is_dir():
        return Result.fail(f"Pracovný priečinok neexistuje: {work_dir}", error_code="INVALID_CWD")
    args = _prepare_streaming_args(command, work_dir)
    if not args:
        return Result.fail("Príkaz na spustenie nesmie byť prázdny.", error_code="EMPTY_COMMAND")
    display_cmd = " ".join(args)
    run_env = {**os.environ, **env} if env is not None else None
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    started = time.monotonic()
    try:
        proc = subprocess.Popen(
            args,
            cwd=work_dir,
            env=run_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding=UTF8_ENCODING,
            errors="replace",
            creationflags=creationflags,
        )
    except OSError as exc:
        return Result.fail(f"Spustenie príkazu '{display_cmd}' zlyhalo: {exc}", error_code="COMMAND_OS_ERROR")

    passed_count = 0
    failed_count = 0
    current_test = display_cmd
    output_lines: list[str] = []
    failure_lines: list[str] = []
    if on_progress is not None:
        on_progress(TestProgressEvent(current_test=current_test, passed_count=0, failed_count=0))
    assert proc.stdout is not None
    while True:
        if cancel_token is not None and cancel_token.is_cancelled:
            _terminate(proc)
            return Result.fail(f"Príkaz '{display_cmd}' bol zrušený.", error_code="COMMAND_CANCELLED")
        if time.monotonic() - started > timeout_sec:
            _terminate(proc)
            return Result.fail(f"Príkaz '{display_cmd}' vypršal po {timeout_sec}s.", error_code="COMMAND_TIMEOUT")
        raw_line = proc.stdout.readline()
        if raw_line == "" and proc.poll() is not None:
            break
        if not raw_line:
            continue
        clean = normalize_newlines(raw_line).rstrip("\n")
        output_lines.append(clean)
        passed_count, failed_count, current_test = _emit_line_progress(
            clean, passed_count, failed_count, failure_lines, current_test, on_progress
        )

    exit_code = proc.returncode if proc.returncode is not None else 1
    stdout_all = "\n".join(output_lines)
    passed = exit_code == 0
    if not passed and failed_count == 0:
        failed_count = 1
    failed_tests = () if passed else extract_failed_tests(stdout_all)
    stderr_summary = "" if passed else compact_error_output(stdout_all, "")
    if on_progress is not None:
        on_progress(
            TestProgressEvent(
                current_test=current_test,
                passed_count=passed_count,
                failed_count=failed_count,
                failure_log=stderr_summary or "\n".join(failure_lines[-200:]),
                finished=True,
            )
        )
    return Result.ok(
        TestResult(
            command=display_cmd,
            passed=passed,
            exit_code=exit_code,
            duration_sec=max(0.0, time.monotonic() - started),
            stdout=stdout_all,
            stderr=stderr_summary,
            failed_tests=failed_tests,
        )
    )
