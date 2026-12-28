from __future__ import annotations
#FP: [V3|ui:C] | Pomocné akcie kontextového menu stromu súborov (otvorenie, blacklist, odstránenie).
#FD: id=ui.main_window.tree_actions | triggers=open_project_file,blacklist_pattern,delete_project_entry | inputs=project_root,rel_path | outputs=status_text

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox, QWidget

if TYPE_CHECKING:
    from src.domain.models_project import BlacklistConfig
    from src.workflows.project_workflow import ProjectWorkflow


def open_project_file(
    parent: QWidget,
    project_root: Path,
    rel_path: str,
    on_error: Callable[[str, str], None],
) -> None:
    """Otvorí vybraný projektový súbor v predvolenej aplikácii OS."""
    root = project_root.resolve()
    target = (root / rel_path.strip().replace("\\", "/")).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        on_error("Otvorenie súboru", "Cesta vedie mimo projektu.")
        return
    if not target.is_file():
        on_error("Otvorenie súboru", f"Súbor neexistuje: {rel_path}")
        return
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))


def add_pattern_to_blacklist(
    project_workflow: ProjectWorkflow,
    pattern: str,
    on_blacklist_updated: Callable[[BlacklistConfig], None],
    on_status: Callable[[str], None],
    on_refresh: Callable[[], None],
    on_error: Callable[[str, str], None],
) -> None:
    """Pridá vzor (súbor, priečinok alebo príponu) do blacklistu projektu."""
    res = project_workflow.add_blacklist_pattern(pattern)
    if res.is_fail:
        on_error("Blacklist", res.error or "Pridanie do blacklistu zlyhalo.")
        return
    on_blacklist_updated(res.unwrap().profile.blacklist)
    on_status(f"Pridané do blacklistu: {pattern}")
    on_refresh()


def delete_project_entry(
    parent: QWidget,
    project_workflow: ProjectWorkflow,
    rel_path: str,
    is_dir: bool,
    on_status: Callable[[str], None],
    on_refresh: Callable[[], None],
    on_error: Callable[[str, str], None],
) -> None:
    """Po potvrdení bezpečne odstráni súbor alebo priečinok z disku."""
    kind = "priečinok" if is_dir else "súbor"
    answer = QMessageBox.question(
        parent,
        f"Odstrániť {kind}",
        f"Naozaj chcete odstrániť {kind} '{rel_path}' z disku?",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if answer != QMessageBox.StandardButton.Yes:
        return
    res = project_workflow.delete_project_path(rel_path, is_dir=is_dir)
    if res.is_fail:
        on_error("Odstránenie zlyhalo", res.error or f"Nepodarilo sa odstrániť {rel_path}.")
        return
    on_status(f"Odstránený {kind}: {rel_path}")
    on_refresh()


def render_loop_console(view: object, res: object, round_lbl: object, status_msg: str) -> None:
    """Prepne na kartu Testy a vypíše výsledok aplikácie patchu a počty testov."""
    passed_t = sum(1 for tr in res.test_results if tr.passed)  # type: ignore[attr-defined]
    failed_t = sum(1 for tr in res.test_results if not tr.passed)  # type: ignore[attr-defined]
    err_out = res.error_output  # type: ignore[attr-defined]
    failed = not res.tests_passed  # type: ignore[attr-defined]
    view.set_status_text(status_msg)  # type: ignore[attr-defined]
    view.set_test_output(err_out or "Testy prešli.", failed=failed)  # type: ignore[attr-defined]
    view.switch_to_tests_tab()  # type: ignore[attr-defined]
    view.tests_panel.set_counts(passed_t, failed_t)  # type: ignore[attr-defined]
    view.tests_panel.set_console_output(  # type: ignore[attr-defined]
        err_out or f"Kolo {round_lbl}: patch aplikovaný — testy prešli.",
        failed=failed,
        summary=status_msg,
    )


def send_runtime_errors_to_ai(container: object, view: object, on_pack: object) -> None:
    """Po dvojkliku na indikátor runtime chýb odošle všetky chyby z errors.json do opravy AI."""
    repo = container.error_log_repo  # type: ignore[attr-defined]
    if repo is None:
        return
    res = repo.load_entries()
    entries = res.unwrap() if res.is_ok else ()
    view.set_runtime_error_count(len(entries))  # type: ignore[attr-defined]
    if not entries:
        view.set_status_text("Žiadne runtime chyby na opravu.")  # type: ignore[attr-defined]
        return
    lines = ["Oprav všetky nasledujúce runtime chyby projektu (.codeup/errors.json):"]
    details: list[str] = []
    for item in entries:
        lines.append(f"- [{item.error_hash}] ({item.source}) {item.error_type}: {item.message}")
        tb = str(item.traceback).strip()
        if tb:
            details.append(f"=== {item.error_type} ({item.error_hash}) ===\n{tb}")
    view.switch_to_tests_tab()  # type: ignore[attr-defined]
    view.tests_panel.set_console_output("\n\n".join(details) or "\n".join(lines), failed=True, summary=f"Runtime chyby: {len(entries)}")  # type: ignore[attr-defined]
    view.prompt_edit.setPlainText("\n".join(lines))  # type: ignore[attr-defined]
    view.set_status_text(f"Odosielam {len(entries)} runtime chýb do opravy AI...")  # type: ignore[attr-defined]
    on_pack()  # type: ignore[operator]
