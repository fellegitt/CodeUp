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

import installer.src.installer as gui_installer
import src.services.local_installer as local_installer
from src.domain.result import Result
from src.services.local_installer import (
    APP_ICON_REL_PATH,
    InstallOptions,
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


def test_project_fs_repo_undo_count(tmp_path: Path) -> None:
    repo = ProjectFsRepository(project_root=tmp_path)
    assert repo.count_undo_snapshots() == 0
    (tmp_path / "a.txt").write_text("v1", encoding="utf-8")
    assert repo.create_undo_snapshot(["a.txt"]).is_ok
    assert repo.count_undo_snapshots() == 1
    assert repo.create_undo_snapshot(["a.txt"]).is_ok
    assert repo.count_undo_snapshots() == 2
    assert repo.restore_undo_snapshot().is_ok
    assert repo.count_undo_snapshots() == 1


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
    container = build_app_container(tmp_path, app_state_path=tmp_path / "state.json")
    assert container.project_workflow.open_project(name="demo").is_ok
    tokens = container.pack_workflow.estimate_file_tokens(["mod.py"])
    assert tokens["mod.py"] >= 1
    budget = container.pack_workflow.estimate_budget("Zadanie", ["mod.py"])
    assert budget.used_tokens >= 1
    assert ProjectFsRepository(project_root=tmp_path).count_undo_snapshots() == 0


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


def test_installer_and_local_installer_share_paths_and_uninstall_script(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    src_root = tmp_path / "source"
    (src_root / "src").mkdir(parents=True)
    (src_root / "config.json").write_text("{}", encoding="utf-8")
    (src_root / "start.pyw").write_text("print('ok')\n", encoding="utf-8")

    local_app_data = tmp_path / "LocalAppData"
    desktop_root = tmp_path / "Desktop"
    programs_root = tmp_path / "StartMenu" / "Programs"
    monkeypatch.setenv("LOCALAPPDATA", str(local_app_data))
    monkeypatch.setattr(local_installer, "get_desktop_dir", lambda: desktop_root)
    monkeypatch.setattr(local_installer, "get_start_menu_programs_dir", lambda: programs_root)
    monkeypatch.setattr(gui_installer, "get_desktop_shortcut_path", local_installer.get_desktop_shortcut_path)
    monkeypatch.setattr(gui_installer, "get_start_menu_shortcut_path", local_installer.get_start_menu_shortcut_path)
    monkeypatch.setattr(gui_installer, "get_start_menu_programs_dir", local_installer.get_start_menu_programs_dir)

    cfg = {
        "app_name": "CodeUp",
        "app_version": "1.2.3",
        "install_subdir": "CodeUp",
        "entry_script": "start.pyw",
        "shortcut_name": "CodeUp Custom.lnk",
        "icon_path": APP_ICON_REL_PATH,
    }
    monkeypatch.setattr(gui_installer, "load_config", lambda: cfg)
    monkeypatch.setattr(gui_installer, "_resolve_local_source_root", lambda _cfg: src_root)
    monkeypatch.setattr(gui_installer.winreg, "CreateKey", lambda *_args: (_ for _ in ()).throw(OSError("skip reg")))

    recorded_calls: list[tuple[Path, Path, Path | None]] = []

    def _fake_create_shortcut(
        shortcut_path: Path,
        target_exe: Path,
        arguments: str = "",
        working_dir: Path | None = None,
        icon_path: Path | None = None,
        description: str = "",
    ) -> Result[Path]:
        del target_exe, arguments, working_dir, description
        recorded_calls.append((shortcut_path, shortcut_path.parent, icon_path))
        return Result.ok(shortcut_path)

    monkeypatch.setattr(gui_installer, "_canonical_create_windows_shortcut", _fake_create_shortcut)

    _pyw, run_script = gui_installer.execute_local_installation()
    install_dir = local_app_data / "CodeUp"
    expected_desktop = get_desktop_shortcut_path("CodeUp Custom.lnk")
    expected_start_menu = get_start_menu_shortcut_path("CodeUp Custom.lnk")
    expected_icon = resolve_app_icon_path(install_dir)

    assert run_script == install_dir / "run.pyw"
    assert expected_icon.is_file()
    assert [item[0] for item in recorded_calls] == [expected_desktop, expected_start_menu]
    assert all(item[2] == expected_icon for item in recorded_calls)

    uninstall_bat = (install_dir / "uninstall.bat").read_text(encoding="utf-8")
    assert str(expected_desktop) in uninstall_bat
    assert str(expected_start_menu) in uninstall_bat
    assert f'rd "{expected_start_menu.parent}"' in uninstall_bat


def test_installer_create_windows_shortcut_raises_on_canonical_failure(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(
        gui_installer,
        "_canonical_create_windows_shortcut",
        lambda **_kwargs: Result.fail("Chyba zástupcu", "SHORTCUT_FAILED"),
    )
    with pytest.raises(RuntimeError, match="Chyba zástupcu"):
        gui_installer.create_windows_shortcut(tmp_path / "pythonw.exe", tmp_path / "CodeUp.lnk", "CodeUp")
