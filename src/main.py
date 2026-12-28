from __future__ import annotations
#FP: [V3|app:C] | Vstupný bod aplikácie CodeUp spúšťajúci bootstrap a 3-panelové GUI bez import-time efektov.
#FD: id=app.main | triggers=main,create_main_window | inputs=project_root,argv | outputs=exit_code

import faulthandler
import logging
import sys
import threading
import traceback
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import IO

from PySide6.QtCore import QtMsgType, qInstallMessageHandler
from PySide6.QtWidgets import QApplication

from src.bootstrap import AppContainer, build_app_container
from src.domain.constants import CODEUP_DIR
from src.gui.main_window.events import MainWindowController
from src.gui.main_window.signals import MainWindowSignals
from src.gui.main_window.view import MainWindowView
from src.gui.theme.app_icon import load_app_icon, set_windows_app_id
from src.gui.theme.stylesheet import apply_theme
from src.repositories.app_state_repo import AppStateRepository
from src.repositories.error_log_repo import ErrorLogRepository
from src.repositories.global_config_repo import GlobalConfigRepository

_LOG = logging.getLogger(__name__)


class ErrorHooksHandle:
    """Kontextový manažér pre bezpečné odpojenie error hookov a faulthandler streamu."""

    def __init__(
        self,
        *,
        prev_excepthook: Callable[[type[BaseException], BaseException, object], object],
        prev_thread_hook: Callable[[threading.ExceptHookArgs], object],
        prev_qt_handler: Callable[[QtMsgType, object, str], object] | None,
        faulthandler_stream: IO[str] | None = None,
    ) -> None:
        self._prev_excepthook = prev_excepthook
        self._prev_thread_hook = prev_thread_hook
        self._prev_qt_handler = prev_qt_handler
        self._faulthandler_stream = faulthandler_stream
        self._closed = False

    def close(self) -> None:
        """Idempotentne vypne faulthandler, zatvorí stream a obnoví predchádzajúce hooky."""
        if self._closed:
            return
        self._closed = True
        if self._faulthandler_stream is not None:
            try:
                faulthandler.disable()
            finally:
                if not self._faulthandler_stream.closed:
                    self._faulthandler_stream.close()
                self._faulthandler_stream = None
        sys.excepthook = self._prev_excepthook
        threading.excepthook = self._prev_thread_hook
        qInstallMessageHandler(self._prev_qt_handler)

    def __enter__(self) -> ErrorHooksHandle:
        return self

    def __exit__(self, _exc_type: object, _exc_val: object, _exc_tb: object) -> None:
        self.close()


def configure_logging(level: int = logging.INFO) -> None:
    """Nastaví centrálne logovanie aplikácie CodeUp."""
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )


def install_error_hooks(
    error_log_repo: ErrorLogRepository,
    faulthandler_path: Path | None = None,
) -> ErrorHooksHandle:
    """Zapojí sys.excepthook, threading.excepthook, Qt message handler a faulthandler do errors.json."""
    prev_excepthook = sys.excepthook
    prev_thread_hook = threading.excepthook

    def _sys_hook(exc_type: type[BaseException], exc_val: BaseException, exc_tb: object) -> None:
        details = "".join(traceback.format_exception(exc_type, exc_val, exc_tb))
        error_log_repo.record_error(
            source="sys.excepthook",
            message=str(exc_val) or exc_type.__name__,
            error_type=exc_type.__name__,
            traceback_text=details,
        )
        prev_excepthook(exc_type, exc_val, exc_tb)

    def _thread_hook(args: threading.ExceptHookArgs) -> None:
        details = "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))
        error_log_repo.record_error(
            source="threading.excepthook",
            message=str(args.exc_value) or args.exc_type.__name__,
            error_type=args.exc_type.__name__,
            traceback_text=details,
        )
        prev_thread_hook(args)

    def _qt_handler(msg_type: QtMsgType, _context: object, message: str) -> None:
        if msg_type in (QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg):
            error_log_repo.record_error(
                source="qt_message_handler",
                message=message,
                error_type=msg_type.name,
            )

    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook
    prev_qt_handler = qInstallMessageHandler(_qt_handler)

    stream: IO[str] | None = None
    if faulthandler_path is not None:
        try:
            faulthandler_path.parent.mkdir(parents=True, exist_ok=True)
            if faulthandler_path.is_file():
                error_log_repo.ingest_faulthandler_dump()
            stream = faulthandler_path.open("a", encoding="utf-8")
            faulthandler.enable(file=stream, all_threads=True)
        except OSError as exc:
            _LOG.warning("Nepodarilo sa zapnúť faulthandler do %s: %s", faulthandler_path, exc)
            if stream is not None and not stream.closed:
                stream.close()
                stream = None

    return ErrorHooksHandle(
        prev_excepthook=prev_excepthook,
        prev_thread_hook=prev_thread_hook,
        prev_qt_handler=prev_qt_handler,
        faulthandler_stream=stream,
    )


def create_main_window(
    project_root: Path | str | None = None,
) -> tuple[AppContainer, MainWindowView, MainWindowController]:
    """Vytvorí a prepojí AppContainer, MainWindowView a MainWindowController."""
    resolved_root = Path(project_root).resolve() if project_root is not None else Path.cwd().resolve()
    container = build_app_container(project_root=resolved_root)
    signals = MainWindowSignals()
    view = MainWindowView(signals=signals)
    controller = MainWindowController(container=container, view=view, signals=signals)
    return container, view, controller


def _resolve_startup_root(args: Sequence[str]) -> Path:
    if len(args) > 1 and str(args[1]).strip():
        return Path(args[1]).resolve()
    state_res = AppStateRepository().load()
    if state_res.is_ok and state_res.unwrap().last_project_path:
        candidate = Path(state_res.unwrap().last_project_path)
        if candidate.is_dir():
            return candidate.resolve()
    return Path.cwd().resolve()


def main(argv: Sequence[str] | None = None) -> int:
    """Spustí grafické rozhranie aplikácie CodeUp."""
    configure_logging()
    set_windows_app_id()
    args = list(argv) if argv is not None else sys.argv
    app = QApplication.instance()
    if app is None:
        app = QApplication(args)
    if isinstance(app, QApplication):
        g_res = GlobalConfigRepository().load()
        apply_theme(app, appearance=g_res.unwrap().appearance if g_res.is_ok else None)
        app.setWindowIcon(load_app_icon())

    target_root = _resolve_startup_root(args)
    container, view, controller = create_main_window(project_root=target_root)
    hooks_handle: ErrorHooksHandle | None = None
    if container.error_log_repo is not None:
        hooks_handle = install_error_hooks(
            container.error_log_repo,
            faulthandler_path=target_root / CODEUP_DIR / "faulthandler.log",
        )
    controller.initialize_project()
    view.show()
    try:
        return int(app.exec())
    finally:
        controller.shutdown()
        container.task_runner.shutdown(wait=True)
        if hooks_handle is not None:
            hooks_handle.close()


if __name__ == "__main__":
    raise SystemExit(main())
