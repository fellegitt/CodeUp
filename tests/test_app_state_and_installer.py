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
from src.services.local_installer import InstallOptions, install_local, uninstall_local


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
    assert budget.total_tokens >= 1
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
