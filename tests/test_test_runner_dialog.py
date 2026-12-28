from __future__ import annotations
#FP: [V3|test:C] | Deterministické testy pre TestRunnerDialog, test_stream_runner a ikony aplikácie.

import os
from pathlib import Path
import subprocess

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from src.domain.models_patch import TestProgressEvent, TestResult
from src.domain.models_wip import RoundStats, VerifyReport, WipState
from src.gui.components.screenshot_strip import ScreenshotStrip
from src.gui.dialogs.test_runner_dialog import TestRunnerDialog
from src.gui.theme.app_icon import load_app_icon
from src.gui.theme.icons import get_icon
from src.services.test_stream_runner import run_command_streaming
from src.workflows.verify_workflow import VerifyResult

_APP = QApplication.instance() or QApplication([])


def test_test_runner_dialog_progress_and_send_to_ai() -> None:
    dlg = TestRunnerDialog(show_tooltips=True)
    assert not dlg.send_to_ai_btn.isEnabled()

    dlg.update_progress(
        TestProgressEvent(
            current_test="tests/test_alpha.py::test_ok",
            passed_count=3,
            failed_count=1,
            failure_log="FAILED tests/test_alpha.py::test_bad",
        )
    )
    assert "tests/test_alpha.py::test_ok" in dlg.current_test_label.text()
    assert "3" in dlg.passed_label.text()
    assert "1" in dlg.failed_label.text()
    assert "test_bad" in dlg.failure_log_edit.toPlainText()

    verify_res = VerifyResult(
        report=VerifyReport(exit_code=1, command="pytest -v", error_output="FAILED test_bad", failed_tests=("test_bad",)),
        test_results=(TestResult(command="pytest -v", passed=False, exit_code=1, stderr="FAILED test_bad"),),
        round_stats=RoundStats(round_number=1),
        wip_state=WipState(),
    )
    dlg.set_finished(verify_res)
    assert dlg.send_to_ai_btn.isEnabled()

    sent: list[bool] = []
    dlg.send_failed_to_ai_requested.connect(lambda: sent.append(True))
    dlg.send_to_ai_btn.click()
    assert sent == [True]


def test_screenshot_strip_large_preview_without_visible_name(tmp_path: Path) -> None:
    from PySide6.QtGui import QImage

    img_path = tmp_path / "ukazka_obrazovky.png"
    img = QImage(320, 200, QImage.Format.Format_RGB32)
    img.fill(0xFF22AA44)
    assert img.save(str(img_path), "PNG")

    strip = ScreenshotStrip()
    strip.set_screenshots([img_path])
    labels = strip.findChildren(type(strip.layout().itemAt(0).widget()))
    assert labels
    from PySide6.QtWidgets import QLabel

    text_labels = [lbl for lbl in strip.findChildren(QLabel) if lbl.text() == img_path.name]
    assert text_labels == []
    pixmap_labels = [lbl for lbl in strip.findChildren(QLabel) if not lbl.pixmap().isNull()]
    assert len(pixmap_labels) == 1
    assert pixmap_labels[0].pixmap().width() >= 96
    assert pixmap_labels[0].toolTip() == img_path.name


def test_icons_and_cu_app_icon_not_null() -> None:
    assert not load_app_icon().isNull()
    assert not get_icon("test_run").isNull()
    assert not get_icon("play").isNull()


def test_run_command_streaming_parses_pytest_progress(tmp_path: Path, monkeypatch) -> None:
    lines = [
        "tests/test_one.py::test_a PASSED\n",
        "tests/test_one.py::test_b FAILED\n",
        "FAILED tests/test_one.py::test_b - AssertionError\n",
        "",
    ]

    class _FakeStdout:
        def __init__(self, items: list[str]) -> None:
            self._items = items
            self._idx = 0

        def readline(self) -> str:
            if self._idx >= len(self._items):
                return ""
            val = self._items[self._idx]
            self._idx += 1
            return val

    class _FakeProc:
        def __init__(self) -> None:
            self.stdout = _FakeStdout(lines)
            self.returncode = 1

        def poll(self) -> int:
            return self.returncode

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: _FakeProc())
    events: list[TestProgressEvent] = []
    res = run_command_streaming(["pytest", "-q"], cwd=tmp_path, on_progress=events.append)
    assert res.is_ok
    tr = res.unwrap()
    assert not tr.passed
    assert tr.exit_code == 1
    assert events[-1].passed_count == 1
    assert events[-1].failed_count == 1
    assert events[-1].finished is True
