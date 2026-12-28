from __future__ import annotations
#FP: [V3|ui:C] | Spúšťač aktívneho projektu (src/main.py) s predbežnou kontrolou importov a živým monitoringom chýb.
#FD: id=ui.main_window.project_launcher | triggers=start_project_run,on_run_finished | inputs=AppContainer,MainWindowView,MainWindowSignals | outputs=auto_fix_prompt

import logging
import os
import subprocess
import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.bootstrap import AppContainer
    from src.gui.main_window.signals import MainWindowSignals
    from src.gui.main_window.view import MainWindowView

_LOG = logging.getLogger(__name__)


def _stream_project_process(
    proc: subprocess.Popen[str],
    signals: MainWindowSignals,
    detect_fn: object,
) -> None:
    lines: list[str] = []
    if proc.stdout is not None:
        for raw in proc.stdout:
            clean = raw.rstrip("\r\n")
            lines.append(clean)
            signals.project_log_ready.emit(clean)
    code = proc.wait()
    output = "\n".join(lines[-200:])
    has_err, err_kind = detect_fn(output, code)  # type: ignore[operator]
    signals.project_run_finished.emit(code, err_kind if has_err else "", output)


def _run_preflight(
    container: AppContainer,
    view: MainWindowView,
    on_auto_fix: object,
) -> bool:
    view.switch_to_tests_tab()
    view.tests_panel.set_console_output(
        "Prebieha statická a headless kontrola importov...",
        summary="Kontrola pred spustením src/main.py...",
    )
    preflight_res = container.verify_workflow.run_preflight_checks()
    if preflight_res.is_fail:
        msg = preflight_res.error or "Kontrola importov zlyhala."
        view.tests_panel.set_console_output(msg, failed=True, summary="Kontrola importov zlyhala.")
        on_auto_fix("preflight", msg, ("src/main.py",))  # type: ignore[operator]
        return False
    check = preflight_res.unwrap()
    if not check.passed:
        view.tests_panel.set_console_output(check.error_output, failed=True, summary=check.summary)
        on_auto_fix(f"{check.stage}_import", check.error_output, check.affected_files)  # type: ignore[operator]
        return False
    view.tests_panel.append_console_line(f"OK: {check.summary}")
    return True


def launch_project_with_monitoring(
    container: AppContainer,
    view: MainWindowView,
    signals: MainWindowSignals,
    on_auto_fix: object,
) -> None:
    """Spustí statickú+headless kontrolu importov a následne src/main.py s monitoringom chýb."""
    if not _run_preflight(container, view, on_auto_fix):
        return
    view.tests_panel.append_console_line("Spúšťam src/main.py s faulthandler monitoringom...")
    py_exe = container.verify_workflow.resolve_project_python()
    env = {**os.environ, "PYTHONFAULTHANDLER": "1", "PYTHONUNBUFFERED": "1"}
    try:
        proc = subprocess.Popen(
            [py_exe, "-X", "faulthandler", "-u", "src/main.py"],
            cwd=container.project_root,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        err = f"Nepodarilo sa spustiť src/main.py: {exc}"
        _LOG.warning(err)
        view.tests_panel.set_console_output(err, failed=True, summary="Spustenie projektu zlyhalo.")
        on_auto_fix("launch", err, ("src/main.py",))  # type: ignore[operator]
        return
    view.set_status_text("Projekt beží (src/main.py)...")
    threading.Thread(
        target=_stream_project_process,
        args=(proc, signals, container.verify_workflow.detect_run_error),
        name="codeup-project-monitor",
        daemon=True,
    ).start()


def trigger_auto_fix_prompt(
    container: AppContainer,
    view: MainWindowView,
    stage: str,
    error_output: str,
    affected_files: tuple[str, ...],
    on_pack: object,
) -> None:
    """Zapíše chybu do errors.json, predvyplní opravný prompt a automaticky ho zabalí pre AI."""
    if container.error_log_repo is not None:
        container.error_log_repo.record_error("project_runner", stage, error_output[:240], traceback_text=error_output)
        view.set_runtime_error_count(len(container.error_log_repo.load_entries().unwrap_or(())))
    fix_prompt = container.verify_workflow.build_run_error_fix_prompt(stage, error_output, affected_files)
    view.file_tree.set_checked_files(affected_files or ("src/main.py",))
    view.prompt_edit.setPlainText(fix_prompt)
    view.set_status_text(f"Chyba ({stage}) — automaticky posielam opravu do AI.")
    on_pack()  # type: ignore[operator]


def handle_project_run_finished(
    container: AppContainer,
    view: MainWindowView,
    exit_code: int,
    err_kind: str,
    output: str,
    on_pack: object,
) -> None:
    """Vyhodnotí koniec behu src/main.py; pri chybe automaticky spustí opravný prompt."""
    if not err_kind:
        view.tests_panel.set_console_output(output or "Projekt ukončený bez chýb.", failed=False, summary=f"Projekt ukončený (exit={exit_code}).")
        return
    view.tests_panel.set_console_output(output, failed=True, summary=f"Zachytená chyba projektu: {err_kind}")
    trigger_auto_fix_prompt(container, view, err_kind, output, ("src/main.py",), on_pack)
