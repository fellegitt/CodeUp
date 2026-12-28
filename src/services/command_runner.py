from __future__ import annotations
#FP: [V3|svc:C] | Bezpečné spúšťanie testov a príkazov s timeoutom 120s, UTF-8 replace a kompaktným skrátením chýb.
#FD: id=svc.command_runner | triggers=run_command,run_commands | inputs=command,cwd,timeout_sec | outputs=Result[TestResult]
#FD: id=svc.command_runner.format | triggers=compact_error_output,extract_failed_tests | inputs=stdout,stderr | outputs=compact_str,failed_tuple

import os
import shlex
import subprocess
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Final, Protocol


from src.domain.constants import COMMAND_TIMEOUT_SEC, UTF8_ENCODING
from src.domain.models_patch import TestResult
from src.domain.result import Result
from src.utils.text_utils import normalize_newlines


class _CancelTokenProtocol(Protocol):
    @property
    def is_cancelled(self) -> bool: ...

DEFAULT_ERROR_MAX_LINES: Final[int] = 12
DEFAULT_ERROR_MAX_CHARS: Final[int] = 1200
_FAILED_PREFIXES: Final[tuple[str, ...]] = ("FAILED ", "ERROR ")


def _truncate_chars(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    if max_chars <= 3:
        return text[:max_chars]
    return f"...{text[-(max_chars - 3):]}"


def compact_error_output(
    stdout: str,
    stderr: str,
    max_lines: int = DEFAULT_ERROR_MAX_LINES,
    max_chars: int = DEFAULT_ERROR_MAX_CHARS,
) -> str:
    """Skráti výstup chyby na kompaktný tvar šetriaci tokeny."""
    if max_lines < 1 or max_chars < 1:
        raise ValueError("max_lines a max_chars musia byť kladné čísla.")
    raw_parts = [normalize_newlines(part).strip() for part in (stderr, stdout) if part and part.strip()]
    if not raw_parts:
        return ""
    lines = [line.rstrip() for part in raw_parts for line in part.split("\n") if line.strip()]
    if len(lines) > max_lines:
        if max_lines >= 6:
            head_count = 2
            tail_count = max_lines - head_count - 1
            skipped = len(lines) - head_count - tail_count
            lines = [*lines[:head_count], f"... (skrátených {skipped} riadkov) ...", *lines[-tail_count:]]
        else:
            lines = lines[-max_lines:]
    return _truncate_chars("\n".join(lines), max_chars)


def extract_failed_tests(output: str) -> tuple[str, ...]:
    """Extrahuje jedinečné názvy zlyhaných testov z výstupu príkazu."""
    found: list[str] = []
    seen: set[str] = set()
    for raw_line in normalize_newlines(output).split("\n"):
        line = raw_line.strip()
        for prefix in _FAILED_PREFIXES:
            if not line.startswith(prefix):
                continue
            test_name = line[len(prefix):].split(" - ", maxsplit=1)[0].strip()
            if test_name and test_name not in seen:
                seen.add(test_name)
                found.append(test_name)
    return tuple(found)


def _normalize_command(command: str | Sequence[str]) -> Result[tuple[list[str], str]]:
    if isinstance(command, str):
        stripped = command.strip()
        if not stripped:
            return Result.fail("Príkaz na spustenie nesmie byť prázdny.", error_code="EMPTY_COMMAND")
        try:
            args = shlex.split(stripped, posix=(os.name != "nt"))
        except ValueError as exc:
            return Result.fail(f"Neplatná syntax príkazu: {exc}", error_code="INVALID_COMMAND")
        cleaned = [part.strip("\"'") if os.name == "nt" else part for part in args if part]
        if not cleaned:
            return Result.fail("Príkaz na spustenie nesmie byť prázdny.", error_code="EMPTY_COMMAND")
        return Result.ok((cleaned, " ".join(cleaned)))
    cleaned = [str(part) for part in command if str(part).strip()]
    if not cleaned:
        return Result.fail("Zoznam argumentov príkazu nesmie byť prázdny.", error_code="EMPTY_COMMAND")
    return Result.ok((cleaned, " ".join(cleaned)))


def resolve_venv_executable(args: list[str], work_dir: Path | None) -> list[str]:
    if work_dir is None or not args:
        return args
    cmd = args[0]
    if "/" in cmd or "\\" in cmd:
        return args
    sub_dir = "Scripts" if os.name == "nt" else "bin"
    candidates = [f"{cmd}.exe", cmd] if (os.name == "nt" and not cmd.lower().endswith(".exe")) else [cmd]
    for venv_name in (".venv", "venv"):
        for exe_name in candidates:
            candidate = work_dir / venv_name / sub_dir / exe_name
            if candidate.is_file():
                return [str(candidate), *args[1:]]
    return args


def _decode_stream(data: str | bytes | None) -> str:
    if data is None:
        return ""
    if isinstance(data, bytes):
        return data.decode(UTF8_ENCODING, errors="replace")
    return data


def _build_timeout_result(
    display_cmd: str,
    timeout_sec: int | float,
    exc: subprocess.TimeoutExpired,
    max_lines: int,
    max_chars: int,
) -> Result[TestResult]:
    detail = compact_error_output(
        _decode_stream(exc.stdout),
        _decode_stream(exc.stderr),
        max_lines=max_lines,
        max_chars=max_chars,
    )
    suffix = f"\n{detail}" if detail else ""
    return Result.fail(
        f"Príkaz '{display_cmd}' vypršal po {timeout_sec}s.{suffix}",
        error_code="COMMAND_TIMEOUT",
    )


def terminate_process(proc: subprocess.Popen[str]) -> None:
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


def _execute_with_cancel(
    resolved_args: list[str],
    display_cmd: str,
    work_dir: Path | None,
    timeout_sec: int | float,
    run_env: dict[str, str] | None,
    creationflags: int,
    cancel_token: _CancelTokenProtocol,
    max_error_lines: int,
    max_error_chars: int,
) -> Result[tuple[subprocess.CompletedProcess[str], float]]:
    started = time.monotonic()
    deadline = started + timeout_sec
    proc = subprocess.Popen(
        resolved_args, cwd=work_dir, env=run_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding=UTF8_ENCODING, errors="replace", creationflags=creationflags,
    )
    while True:
        if cancel_token.is_cancelled:
            terminate_process(proc)
            return Result.fail(f"Príkaz '{display_cmd}' bol zrušený.", error_code="COMMAND_CANCELLED")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            terminate_process(proc)
            out, err = proc.communicate()
            exc = subprocess.TimeoutExpired(resolved_args, timeout_sec, output=out, stderr=err)
            return _build_timeout_result(display_cmd, timeout_sec, exc, max_error_lines, max_error_chars)
        try:
            out, err = proc.communicate(timeout=min(0.1, remaining))
        except subprocess.TimeoutExpired:
            continue
        completed = subprocess.CompletedProcess(resolved_args, proc.returncode or 0, out, err)
        return Result.ok((completed, max(0.0, time.monotonic() - started)))


def _build_subprocess_env(work_dir: Path | None, env: Mapping[str, str] | None) -> dict[str, str]:
    run_env = {**os.environ, **(env or {})}
    if work_dir is not None:
        root_str = str(work_dir.resolve())
        existing = run_env.get("PYTHONPATH", "")
        parts = [p for p in existing.split(os.pathsep) if p]
        if root_str not in parts:
            run_env["PYTHONPATH"] = os.pathsep.join([root_str, *parts])
    return run_env


def _execute_subprocess(
    args: list[str],
    display_cmd: str,
    work_dir: Path | None,
    timeout_sec: int | float,
    env: Mapping[str, str] | None,
    max_error_lines: int,
    max_error_chars: int,
    cancel_token: _CancelTokenProtocol | None = None,
) -> Result[tuple[subprocess.CompletedProcess[str], float]]:
    if cancel_token is not None and cancel_token.is_cancelled:
        return Result.fail(f"Príkaz '{display_cmd}' bol zrušený pred spustením.", error_code="COMMAND_CANCELLED")
    resolved_args = resolve_venv_executable(args, work_dir)
    run_env = _build_subprocess_env(work_dir, env)
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    started = time.monotonic()
    try:
        if cancel_token is not None:
            return _execute_with_cancel(
                resolved_args, display_cmd, work_dir, timeout_sec, run_env, creationflags,
                cancel_token, max_error_lines, max_error_chars,
            )
        completed = subprocess.run(
            resolved_args, cwd=work_dir, env=run_env, capture_output=True, text=True,
            encoding=UTF8_ENCODING, errors="replace", timeout=timeout_sec, check=False, creationflags=creationflags,
        )
    except subprocess.TimeoutExpired as exc:
        return _build_timeout_result(display_cmd, timeout_sec, exc, max_error_lines, max_error_chars)
    except FileNotFoundError as exc:
        return Result.fail(f"Príkaz '{args[0]}' nebol nájdený: {exc}", error_code="COMMAND_NOT_FOUND")
    except OSError as exc:
        return Result.fail(f"Systémová chyba príkazu '{display_cmd}': {exc}", error_code="COMMAND_OS_ERROR")
    return Result.ok((completed, max(0.0, time.monotonic() - started)))


def _build_test_result(
    completed: subprocess.CompletedProcess[str],
    display_cmd: str,
    elapsed: float,
    max_error_lines: int,
    max_error_chars: int,
) -> TestResult:
    stdout = normalize_newlines(completed.stdout)
    stderr = normalize_newlines(completed.stderr)
    passed = completed.returncode == 0
    failed_tests = () if passed else extract_failed_tests(f"{stdout}\n{stderr}")
    if not passed:
        stderr = compact_error_output(stdout, stderr, max_lines=max_error_lines, max_chars=max_error_chars)
        stdout = _truncate_chars(stdout, max_error_chars) if stdout else ""
    return TestResult(
        command=display_cmd, passed=passed, exit_code=completed.returncode,
        duration_sec=elapsed, stdout=stdout, stderr=stderr, failed_tests=failed_tests,
    )


def run_command(
    command: str | Sequence[str],
    cwd: Path | str | None = None,
    timeout_sec: int | float = COMMAND_TIMEOUT_SEC,
    env: Mapping[str, str] | None = None,
    max_error_lines: int = DEFAULT_ERROR_MAX_LINES,
    max_error_chars: int = DEFAULT_ERROR_MAX_CHARS,
    cancel_token: _CancelTokenProtocol | None = None,
) -> Result[TestResult]:
    """Spustí lokálny príkaz s explicitným timeoutom a vráti Result[TestResult]."""
    if timeout_sec <= 0:
        return Result.fail("Timeout príkazu musí byť kladné číslo.", error_code="INVALID_TIMEOUT")
    cmd_res = _normalize_command(command)
    if cmd_res.is_fail:
        return Result.fail(cmd_res.error or "Neplatný príkaz.", cmd_res.error_code or "INVALID_COMMAND")
    args, display_cmd = cmd_res.unwrap()
    work_dir = Path(cwd) if cwd is not None else None
    if work_dir is not None and not work_dir.is_dir():
        return Result.fail(f"Pracovný priečinok neexistuje: {work_dir}", error_code="INVALID_CWD")
    exec_res = _execute_subprocess(
        args, display_cmd, work_dir, timeout_sec, env, max_error_lines, max_error_chars, cancel_token=cancel_token,
    )
    if exec_res.is_fail:
        return Result.fail(exec_res.error or "Chyba príkazu.", exec_res.error_code or "COMMAND_ERROR")
    completed, elapsed = exec_res.unwrap()
    return Result.ok(_build_test_result(completed, display_cmd, elapsed, max_error_lines, max_error_chars))


def run_commands(
    commands: Sequence[str | Sequence[str]],
    cwd: Path | str | None = None,
    timeout_sec: int | float = COMMAND_TIMEOUT_SEC,
    env: Mapping[str, str] | None = None,
    cancel_token: _CancelTokenProtocol | None = None,
) -> Result[tuple[TestResult, ...]]:
    """Spustí sekvenciu príkazov a vráti zoznam TestResult alebo prvé systémové zlyhanie."""
    results: list[TestResult] = []
    for cmd in commands:
        if cancel_token is not None and cancel_token.is_cancelled:
            return Result.fail("Spúšťanie príkazov bolo zrušené.", error_code="COMMAND_CANCELLED")
        res = run_command(cmd, cwd=cwd, timeout_sec=timeout_sec, env=env, cancel_token=cancel_token)
        if res.is_fail:
            return Result.fail(res.error or "Chyba spustenia príkazu.", res.error_code or "COMMAND_ERROR")
        results.append(res.unwrap())
    return Result.ok(tuple(results))
