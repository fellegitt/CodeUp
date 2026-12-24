from __future__ import annotations
#FP: [V3|app:C] | Vstupný bod aplikácie CodeUp spúšťajúci bootstrap a 3-panelové GUI bez import-time efektov.
#FD: id=app.main | triggers=main,create_main_window | inputs=project_root,argv | outputs=exit_code

import logging
import sys
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtWidgets import QApplication

from src.bootstrap import AppContainer, build_app_container
from src.gui.main_window.events import MainWindowController
from src.gui.main_window.signals import MainWindowSignals
from src.gui.main_window.view import MainWindowView
from src.gui.theme.app_icon import load_app_icon, set_windows_app_id
from src.gui.theme.stylesheet import apply_theme
from src.repositories.app_state_repo import AppStateRepository


def configure_logging(level: int = logging.INFO) -> None:
    """Nastaví centrálne logovanie aplikácie CodeUp."""
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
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
        apply_theme(app)
        app.setWindowIcon(load_app_icon())

    target_root = _resolve_startup_root(args)
    container, view, controller = create_main_window(project_root=target_root)
    controller.initialize_project()
    view.show()
    try:
        return int(app.exec())
    finally:
        controller.shutdown()
        container.task_runner.shutdown(wait=True)


if __name__ == "__main__":
    raise SystemExit(main())
