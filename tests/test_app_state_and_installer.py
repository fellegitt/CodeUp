from __future__ import annotations
#FP: [V3|test:C] | Unit testy pre AppStateRepository, local_installer, .venv detekciu, undo_count, ikonu a start.pyw.

import ast
import os
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from src.bootstrap import build_app_container
from src.gui.theme.app_icon import get_icon_path, load_app_icon
from src.repositories.app_state_repo import AppStateRepository
from src.repositories.project_fs_repo import ProjectFsRepository
from src.services.command_runner import run_command
import pytest

import installer.src.installer_gui as installer_gui
import src.services.local_installer as local_installer
from src.domain.result import Result
from src.services.local_installer import (
    APP_ICON_REL_PATH,
    InstallOptions,
    InstallResult,
    ensure_app_icon,
    get_desktop_shortcut_path,
    get_start_menu_shortcut_path,
    install_local,
    resolve_app_icon_path,
    uninstall_local,
)


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if isinstance(app, QApplication):
        return app
    return QApplication([])


def test_app_state_repo_records_and_deduplicates(tmp_path: Path) -> None:
    repo = AppStateRepository(state_path=tmp_path / "app_state.json")
    p1 = tmp_path / "proj_a"
    p2 = tmp_path / "proj_b"
    p1.mkdir()
    p2.mkdir()

    r1 = repo.record_project(p1)
    assert r1.is_ok
    r2 = repo.record_project(p2)
    assert r2.is_ok
    r3 = repo.record_project(p1)
    assert r3.is_ok

    loaded = repo.load().unwrap()
    assert loaded.last_project_path == str(p1.resolve())
    assert loaded.recent_projects == (str(p1.resolve()), str(p2.resolve()))


def test_project_fs_repo_screenshots_and_prompt_pack(tmp_path: Path) -> None:
    repo = ProjectFsRepository(project_root=tmp_path)
    assert repo.write_prompt_pack(["p1", "p2"]).is_ok
    assert (tmp_path / ".codeup" / "out" / "prompt_01.txt").is_file()
    assert (tmp_path / ".codeup" / "out" / "prompt_02.txt").is_file()


def test_local_installer_copies_and_uninstalls(tmp_path: Path) -> None:
    src_root = tmp_path / "source"
    (src_root / "src" / "gui" / "icons").mkdir(parents=True)
    (src_root / "rules").mkdir(parents=True)
    (src_root / "start.pyw").write_text("print('ok')\n", encoding="utf-8")
    (src_root / "src" / "main.py").write_text("def main(): return 0\n", encoding="utf-8")
    (src_root / "src" / "gui" / "icons" / "codeup_app.ico").write_bytes(b"ICO")
    (src_root / "rules" / "default_coding_rules.md").write_text("rules\n", encoding="utf-8")

    install_dir = tmp_path / "installed"
    fake_scripts = install_dir / ".venv" / ("Scripts" if os.name == "nt" else "bin")
    fake_scripts.mkdir(parents=True)
    (fake_scripts / ("python.exe" if os.name == "nt" else "python")).write_text("", encoding="utf-8")
    if os.name == "nt":
        (fake_scripts / "pythonw.exe").write_text("", encoding="utf-8")

    opts = InstallOptions(
        source_root=src_root,
        install_dir=install_dir,
        create_desktop_shortcut=False,
        create_start_menu_shortcut=False,
        install_dependencies=False,
    )
    res = install_local(opts)
    assert res.is_ok
    assert (install_dir / "start.pyw").is_file()
    assert (install_dir / "src" / "main.py").is_file()
    assert (install_dir / "install_manifest.json").is_file()

    uninst = uninstall_local(install_dir)
    assert uninst.is_ok and uninst.unwrap() is True
    assert not install_dir.exists()


def test_pack_workflow_budget_and_apply_undo_count(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
    (tmp_path / "mod.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "img.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    container = build_app_container(tmp_path, app_state_path=tmp_path / "state.json")
    assert container.project_workflow.open_project(name="demo").is_ok
    tokens = container.pack_workflow.estimate_file_tokens(["mod.py", "img.png"])
    assert tokens["mod.py"] >= 1
    assert "img.png" not in tokens
    budget = container.pack_workflow.estimate_budget("Zadanie", ["mod.py"])
    assert budget.used_tokens > tokens["mod.py"]
    pack_res = container.pack_workflow.pack_prompt("Pridať výpočet DPH", ["mod.py"])
    assert pack_res.is_ok
    ws = pack_res.unwrap().wip_state
    assert ws is not None and len(ws.tasks) == 1
    assert ws.tasks[0].title == "Pridať výpočet DPH"
    assert ws.tasks[0].status.value == "in_progress"
    assert ws.tasks[0].files == ("mod.py",)
    # Opakované zabalenie tej istej úlohy neduplikuje záznam vo WIP
    pack_res2 = container.pack_workflow.pack_prompt("Pridať výpočet DPH", ["mod.py"])
    assert pack_res2.is_ok and pack_res2.unwrap().wip_state is not None
    assert len(pack_res2.unwrap().wip_state.tasks) == 1
    assert container.loop_workflow.backup_count() == 0


def test_command_runner_executes_python_without_console(tmp_path: Path) -> None:
    res = run_command([sys.executable, "-c", "print('ok')"], cwd=tmp_path, timeout_sec=15)
    assert res.is_ok
    assert res.unwrap().passed


def test_icon_and_root_launchers_integrity() -> None:
    _ensure_qapp()
    root = Path(__file__).resolve().parent.parent
    assert (root / "start.pyw").is_file()
    assert (root / "install.pyw").is_file()
    ast.parse((root / "start.pyw").read_text(encoding="utf-8"), filename="start.pyw")
    ast.parse((root / "install.pyw").read_text(encoding="utf-8"), filename="install.pyw")
    icon_path = get_icon_path()
    assert icon_path.is_file()
    icon = load_app_icon()
    assert not icon.isNull()


def test_canonical_icon_and_shortcut_paths_support_custom_names(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    assert APP_ICON_REL_PATH == "src/gui/icons/codeup_app.ico"
    assert resolve_app_icon_path(tmp_path) == tmp_path / "src" / "gui" / "icons" / "codeup_app.ico"

    custom_ico = tmp_path / "assets" / "custom.ico"
    custom_ico.parent.mkdir(parents=True)
    custom_ico.write_bytes(b"ICO")
    assert resolve_app_icon_path(tmp_path, "assets/custom.ico") == custom_ico
    assert resolve_app_icon_path(tmp_path, "assets/missing.ico") == tmp_path / APP_ICON_REL_PATH

    generated_ico = ensure_app_icon(tmp_path)
    assert generated_ico == tmp_path / APP_ICON_REL_PATH
    assert generated_ico.is_file()

    desktop_root = tmp_path / "Desktop"
    programs_root = tmp_path / "AppData" / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    monkeypatch.setattr(local_installer, "get_desktop_dir", lambda: desktop_root)
    monkeypatch.setattr(local_installer, "get_start_menu_programs_dir", lambda: programs_root)

    assert get_desktop_shortcut_path() == desktop_root / "CodeUp.lnk"
    assert get_desktop_shortcut_path("Moja Skratka") == desktop_root / "Moja Skratka.lnk"
    assert get_start_menu_shortcut_path() == programs_root / "CodeUp" / "CodeUp.lnk"
    assert get_start_menu_shortcut_path("Moja Skratka.lnk") == programs_root / "CodeUp" / "Moja Skratka.lnk"
    assert get_start_menu_shortcut_path("Moja Skratka", app_subdir=None) == programs_root / "Moja Skratka.lnk"


def test_installer_gui_map_progress_percent() -> None:
    assert installer_gui.map_progress_percent("Kopírujem súbory aplikácie CodeUp...") == 25
    assert installer_gui.map_progress_percent("Pripravujem virtuálne prostredie .venv a závislosti...") == 55
    assert installer_gui.map_progress_percent("Vytváram skratky s ikonkou CodeUp...") == 85
    assert installer_gui.map_progress_percent("Inštalácia aplikácie CodeUp bola dokončená.") == 100
    assert installer_gui.map_progress_percent("Iný stav") == 10


def test_installer_gui_worker_install_success_and_failure(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    class _FakeRoot:
        def after(self, _delay: int, fn: object) -> None:
            if callable(fn):
                fn()

    class _FakeWidget:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        def configure(self, **kwargs: object) -> None:
            self.calls.append(kwargs)

    def _make_stub_window() -> installer_gui.LocalInstallerWindow:
        win = object.__new__(installer_gui.LocalInstallerWindow)
        win.app_name = "CodeUp"
        win.root = _FakeRoot()  # type: ignore[assignment]
        win.lbl_status = _FakeWidget()  # type: ignore[assignment]
        win.progress = _FakeWidget()  # type: ignore[assignment]
        win.btn_install = _FakeWidget()  # type: ignore[assignment]
        return win

    target_dir = tmp_path / "AppData" / "Local" / "CodeUp"
    monkeypatch.setattr(installer_gui, "default_install_dir", lambda: target_dir)

    win_ok = _make_stub_window()
    launched: list[tuple[list[str], Path]] = []
    win_ok._ask_launch = lambda cmd, cwd: launched.append((cmd, cwd))  # type: ignore[method-assign]
    recorded_opts: list[InstallOptions] = []

    def _fake_install_ok(opts: InstallOptions, on_progress=None) -> Result[InstallResult]:
        recorded_opts.append(opts)
        if on_progress is not None:
            on_progress("Kopírujem súbory aplikácie CodeUp...")
            on_progress("Inštalácia aplikácie CodeUp bola dokončená.")
        return Result.ok(
            InstallResult(
                install_dir=target_dir,
                venv_pythonw=target_dir / ".venv" / "Scripts" / "pythonw.exe",
                launcher_path=target_dir / "start.pyw",
                icon_path=target_dir / APP_ICON_REL_PATH,
                shortcuts=(),
            )
        )

    monkeypatch.setattr(installer_gui, "install_local", _fake_install_ok)
    win_ok._worker_install()

    assert recorded_opts == [InstallOptions(source_root=installer_gui.ROOT_DIR, install_dir=target_dir)]
    assert launched == [
        ([str(target_dir / ".venv" / "Scripts" / "pythonw.exe"), str(target_dir / "start.pyw")], target_dir)
    ]
    assert win_ok.progress.calls[-1]["value"] == 100  # type: ignore[attr-defined]
    assert win_ok.btn_install.calls[-1]["state"] == "normal"  # type: ignore[attr-defined]

    win_fail = _make_stub_window()
    errors: list[tuple[str, str]] = []
    monkeypatch.setattr(
        installer_gui.messagebox,
        "showerror",
        lambda title, msg, **_kwargs: errors.append((title, msg)),
    )
    monkeypatch.setattr(
        installer_gui,
        "install_local",
        lambda _opts, on_progress=None: Result.fail("Zlyhalo kopírovanie", "COPY_FAILED"),
    )
    win_fail._worker_install()

    assert errors == [("Chyba inštalácie", "Zlyhalo kopírovanie")]
    assert "Zlyhalo kopírovanie" in str(win_fail.lbl_status.calls[-1]["text"])  # type: ignore[attr-defined]
    assert win_fail.progress.calls[-1]["value"] == 0  # type: ignore[attr-defined]
    assert win_fail.btn_install.calls[-1]["state"] == "normal"  # type: ignore[attr-defined]
