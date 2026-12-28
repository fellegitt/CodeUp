from __future__ import annotations
#FP: [V3|test:C] | Deterministické unit testy pre event-driven schránku, kompakciu WIP v LoopWorkflow a odinštalátor.

import json
from pathlib import Path

from PySide6.QtCore import QEventLoop, QMimeData, QTimer
from PySide6.QtWidgets import QApplication

from src.domain.models_patch import TestResult
from src.domain.result import Result
from src.gui.components.clipboard_io import (
    MAX_CLIPBOARD_BYTES,
    ClipboardScanner,
    compute_payload_sha256,
)
from src.repositories.history_repo import HistoryRepository
from src.repositories.wip_repo import WipStateRepository
from src.services.local_installer import MANIFEST_FILENAME, uninstall_local
from src.workflows.loop_workflow import LoopWorkflow

_VALID_BLOCK = (
    "~~~~text\n"
    "#@@ HEADER session=abc12345 round=1 mode=WORK\n\n"
    "#@@ WRITE src/hello.py\n"
    "from __future__ import annotations\n"
    "#FP: [V3|util:C] | Testovací modul.\n"
    "X = 1\n"
    "#@@ END\n\n"
    "#!!#\n"
    "{\n"
    '  "session": "abc12345",\n'
    '  "round": 1,\n'
    '  "summary": "Pridaný hello.py.",\n'
    '  "tasks": [{"id": "t-1", "parent": "", "title": "Úloha", "status": "done", '
    '"done_criteria": "test", "files": ["src/hello.py"], "note": "dlhá poznámka"}],\n'
    '  "file_notes": [{"path": "src/hello.py", "note": "Modul hello"}],\n'
    '  "lessons": [],\n'
    '  "questions": [],\n'
    '  "ideas": [],\n'
    '  "need_files": [],\n'
    '  "tests": ["tests/test_hello.py"]\n'
    "}\n"
    "~~~~"
)


def _ensure_app() -> QApplication:
    app = QApplication.instance()
    if isinstance(app, QApplication):
        return app
    return QApplication([])


def test_clipboard_scanner_ignores_outgoing_hash_nontext_and_oversize() -> None:
    app = _ensure_app()
    clipboard = app.clipboard()
    assert clipboard is not None
    scanner = ClipboardScanner(clipboard=clipboard, debounce_ms=10)
    seen: list[str] = []
    scanner.contract_detected.connect(seen.append)

    outgoing = _VALID_BLOCK
    digest = scanner.register_outgoing_text(outgoing)
    assert digest == compute_payload_sha256(outgoing)
    clipboard.setText(outgoing)
    assert scanner.scan_once() is False
    assert seen == []

    mime = QMimeData()
    mime.setData("application/octet-stream", b"\x00\x01\x02")
    clipboard.setMimeData(mime)
    assert scanner.scan_once() is False

    oversized = _VALID_BLOCK + ("A" * (MAX_CLIPBOARD_BYTES + 16))
    clipboard.setText(oversized)
    assert scanner.scan_once() is False
    assert seen == []


def test_clipboard_scanner_event_driven_debounce() -> None:
    app = _ensure_app()
    clipboard = app.clipboard()
    assert clipboard is not None
    clipboard.clear()
    app.processEvents()
    scanner = ClipboardScanner(clipboard=clipboard, debounce_ms=20)
    seen: list[str] = []
    loop = QEventLoop()
    scanner.contract_detected.connect(lambda payload: (seen.append(payload), loop.quit()))
    scanner.start()
    assert scanner.is_active() is True
    try:
        clipboard.setText(_VALID_BLOCK)
        QTimer.singleShot(1500, loop.quit)
        loop.exec()
        assert len(seen) == 1
    finally:
        scanner.stop()
        assert scanner.is_active() is False


def test_loop_workflow_writes_pre_compact_backup_and_history_record(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir(parents=True)
    history = HistoryRepository(tmp_path)
    wip_repo = WipStateRepository(tmp_path)

    def _fake_runner(cmds: object, cwd: Path, timeout_sec: int = 120) -> Result[tuple[TestResult, ...]]:
        _ = (cmds, cwd, timeout_sec)
        return Result.ok((TestResult(command="pytest", passed=True, exit_code=0),))

    wf = LoopWorkflow(
        project_root=tmp_path,
        wip_state_repo=wip_repo,
        history_repo=history,
        run_commands=_fake_runner,
        test_command_builder=lambda targets, lvl: (("pytest", *targets),),
        wip_max_tokens=1,
    )
    session, _rnd = wf.prepare_next_round().unwrap()
    payload = _VALID_BLOCK.replace("abc12345", session)
    res = wf.execute_round(payload)
    assert res.is_ok, res.error
    pre_backups = list((tmp_path / ".codeup" / "backups").glob("wip_pre_compact_*.json"))
    assert len(pre_backups) == 1
    backup_data = json.loads(pre_backups[0].read_text(encoding="utf-8"))
    assert backup_data["event_type"] == "wip_pre_compact"
    records = history.read_records().unwrap()
    assert any(rec.event_type == "wip_compaction" for rec in records)


def test_local_installer_uninstall_handles_corrupted_manifest(tmp_path: Path) -> None:
    install_dir = tmp_path / "CodeUpInstalled"
    install_dir.mkdir(parents=True)
    (install_dir / MANIFEST_FILENAME).write_text("{corrupted json", encoding="utf-8")
    res = uninstall_local(install_dir)
    assert res.is_ok
    assert res.unwrap() is True
    assert not install_dir.exists()
