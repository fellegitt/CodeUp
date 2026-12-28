from __future__ import annotations
#FP: [V3|test:C] | Deterministické unit testy overujúce všetky opravy z auditu projektu (krok 1).

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QApplication

from src.domain.constants import OVERVIEW_DOC_PATH
from src.domain.enums import WipTaskStatus
from src.domain.models_project import GlobalConfig, ProjectOverrides, ProjectProfile
from src.domain.models_wip import WipEngineState, WipEngineTask
from src.domain.result import Result
from src.repositories.config_repo import StoredProjectConfig


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if isinstance(app, QApplication):
        return app
    return QApplication([])


def test_overview_doc_path_and_prompt_renderer_import() -> None:
    assert OVERVIEW_DOC_PATH == "docs/OVERVIEW.md"
    import src.services.prompt_renderer as prompt_renderer

    assert prompt_renderer is not None


def test_clipboard_io_strips_tilde_fence_and_supports_block_protocol() -> None:
    from src.gui.components.clipboard_io import _extract_json_dict, extract_contract_summary

    raw = (
        "kód\n"
        "#!!#\n"
        '{"session": "s1", "round": 3, "summary": "Oprava chýb"}\n'
        "~~~~\n"
    )
    parsed = _extract_json_dict(raw)
    assert isinstance(parsed, dict)
    assert parsed["session"] == "s1"
    assert parsed["round"] == 3
    assert parsed["summary"] == "Oprava chýb"

    summary = extract_contract_summary(raw)
    assert "s1" in summary
    assert "3" in summary
    assert "Oprava chýb" in summary


def test_browser_paster_read_clipboard_hash_uses_qapp_clipboard_when_none() -> None:
    app = _ensure_qapp()
    from src.gui.components.browser_paster import BrowserPaster

    cb = app.clipboard()
    assert cb is not None
    cb.setText("ina_hodnota_v_schranke")
    paster = BrowserPaster(clipboard=None)
    paster._expected_hash = "ocakavany_hash_ktory_sa_nezhoduje"
    current_hash = paster._read_clipboard_hash()
    assert current_hash != paster._expected_hash


def test_icons_copy_exists_and_settings_sections_uses_add_icon() -> None:
    _ensure_qapp()
    from src.gui.theme.icons import get_icon

    copy_icon = get_icon("copy")
    assert not copy_icon.isNull()

    src_text = Path("src/gui/dialogs/settings_sections.py").read_text(encoding="utf-8")
    assert 'get_icon("plus")' not in src_text
    assert 'get_icon("add")' in src_text


def test_settings_project_tab_preserves_command_timeout_sec() -> None:
    _ensure_qapp()
    from src.gui.dialogs.settings_project_tab import SettingsProjectTab

    profile = ProjectProfile(
        name="TestProjekt",
        root_path=".",
        overrides=ProjectOverrides(command_timeout_sec=77),
    )
    tab = SettingsProjectTab(profile=profile, global_config=GlobalConfig())
    collected = tab.collect_project_data()
    assert collected.overrides.command_timeout_sec == 77


def test_project_fs_repo_save_screenshot_uses_atomic_write_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import src.repositories.project_fs_repo as repo_mod
    from src.repositories.project_fs_repo import ProjectFsRepository

    called: list[tuple[Path, bytes]] = []
    real_atomic = repo_mod.atomic_write_bytes

    def _spy(path: Path, data: bytes) -> Result[Path]:
        called.append((path, data))
        return real_atomic(path, data)

    monkeypatch.setattr(repo_mod, "atomic_write_bytes", _spy)
    repo = ProjectFsRepository(tmp_path)
    res = repo.save_screenshot("shot.png", b"\x89PNGtest")
    assert res.is_ok
    assert len(called) == 1
    assert called[0][1] == b"\x89PNGtest"
    assert res.unwrap().read_bytes() == b"\x89PNGtest"


def test_loop_workflow_rollback_recompiles_wip_txt(tmp_path: Path) -> None:
    import hashlib
    import json

    from src.repositories.history_repo import HistoryRepository
    from src.repositories.wip_repo import WipStateRepository
    from src.services.wip_compiler import compile_wip_txt
    from src.workflows.loop_workflow import LoopWorkflow

    wip_repo = WipStateRepository(tmp_path)
    history_repo = HistoryRepository(tmp_path)
    initial_state = WipEngineState(
        current_round=2,
        tasks=(
            WipEngineTask(
                id="T1",
                title="Obnovená úloha",
                status=WipTaskStatus.PENDING,
            ),
        ),
    )
    assert wip_repo.save_state(initial_state).is_ok
    wip_backup_bytes = wip_repo.state_path.read_bytes()
    iter_dir = tmp_path / ".codeup" / "backups" / "iter_1"
    (iter_dir / "files").mkdir(parents=True, exist_ok=True)
    (iter_dir / "wip_state.backup.json").write_bytes(wip_backup_bytes)
    manifest = {
        "transaction_status": "committed",
        "session": "s1",
        "round": 2,
        "wip_state_existed": True,
        "wip_state_pre_hash": hashlib.sha256(wip_backup_bytes).hexdigest(),
        "files": [],
    }
    (iter_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    assert wip_repo.save_wip_txt("ZASTARALY_OBSAH_WIP_TXT").is_ok

    wf = LoopWorkflow(
        project_root=tmp_path,
        wip_state_repo=wip_repo,
        history_repo=history_repo,
        run_commands=lambda _cmds, _timeout: Result.ok(()),
    )
    res = wf.rollback()
    assert res.is_ok, res.error
    assert ".codeup/wip_state.json" in res.unwrap()
    expected_txt = compile_wip_txt(initial_state)
    assert wip_repo.txt_path.read_text(encoding="utf-8") == expected_txt
    updated_manifest = json.loads((iter_dir / "manifest.json").read_text(encoding="utf-8"))
    assert updated_manifest["transaction_status"] == "rolled_back"


def test_main_window_controller_budget_timer_signal_and_turn_review(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _ensure_qapp()
    from PySide6.QtWidgets import QWidget

    import src.gui.main_window.events as events_mod
    from src.gui.dialogs.turn_review_dialog import (
        ReviewIdeaDecision,
        ReviewQuestionAnswer,
        TurnReviewDecision,
    )
    from src.gui.main_window.events import MainWindowController
    from src.gui.main_window.signals import MainWindowSignals

    signals = MainWindowSignals()
    assert hasattr(signals, "budget_result_ready")

    budget_events: list[object] = []
    signals.budget_result_ready.connect(budget_events.append)

    class _SyncTaskRunner:
        def submit(self, fn, on_done=None, **_kwargs):
            val = fn(SimpleNamespace(is_cancelled=False))
            if on_done is not None:
                on_done(val if isinstance(val, Result) else Result.ok(val))
            return "task-1"

        def cancel_all(self) -> None:
            return None

        def shutdown(self, wait: bool = True) -> None:
            return None

    class _StubPackWorkflow:
        def estimate_budget(self, prompt_text: str, selected_files: object) -> tuple[int, int]:
            return (1234, 8000)

        def estimate_file_tokens(self, rel_paths: object) -> dict[str, int]:
            return {}

        def clear_screenshots(self) -> None:
            return None

    applied_decisions: list[tuple[object, object]] = []

    class _StubLoopWorkflow:
        def backup_count(self) -> int:
            return 0

        def apply_turn_review_decisions(self, answers, idea_decisions):
            applied_decisions.append((answers, idea_decisions))
            return Result.ok(WipEngineState())

    load_config_calls = 0

    class _StubProjectWorkflow:
        def load_config(self) -> Result[StoredProjectConfig]:
            nonlocal load_config_calls
            load_config_calls += 1
            return Result.ok(
                StoredProjectConfig(
                    profile=ProjectProfile(name="Demo", root_path=".", show_tooltips=False),
                    show_tooltips=False,
                )
            )

    class _StubView(QWidget):
        def __init__(self) -> None:
            super().__init__()
            self.prompt_edit = MagicMock()
            self.prompt_edit.toPlainText.return_value = "test prompt"
            self.file_tree = MagicMock()
            self.file_tree.checked_files.return_value = ["a.py"]
            self.auto_mode_btn = MagicMock()
            self.copy_as_text_check = MagicMock()
            self.test_output_edit = MagicMock()
            self.set_status_text = MagicMock()
            self.set_undo_count = MagicMock()
            self.set_wip_badge = MagicMock()
            self.set_test_output = MagicMock()
            self.set_token_badge = MagicMock()
            self.set_busy = MagicMock()
            self.set_retry_paste_enabled = MagicMock()
            self.hide_auto_continue_banner = MagicMock()
            self.show_auto_continue_banner = MagicMock()

    view = _StubView()
    clipboard_scanner = MagicMock()
    browser_paster = MagicMock()
    container = SimpleNamespace(
        task_runner=_SyncTaskRunner(),
        pack_workflow=_StubPackWorkflow(),
        loop_workflow=_StubLoopWorkflow(),
        project_workflow=_StubProjectWorkflow(),
    )

    controller = MainWindowController(
        view=view,
        signals=signals,
        container=container,
        browser_paster=browser_paster,
        clipboard_scanner=clipboard_scanner,
    )
    timer_before = controller._budget_debounce_timer
    timer_before.start(5000)
    assert timer_before.isActive()

    controller._reset_session_state()
    assert controller._budget_debounce_timer is timer_before
    assert not timer_before.isActive()

    timer_before.start(5000)
    controller.shutdown()
    assert not timer_before.isActive()

    controller._update_budget_meter()
    assert len(budget_events) == 1
    budget_res = budget_events[0]
    assert isinstance(budget_res, Result) and budget_res.is_ok
    _gen, used_tokens, summary, level = budget_res.unwrap()
    assert used_tokens == 1234
    assert "1234 / 8000" in summary
    assert level == "normal"

    captured_tooltips: list[bool] = []

    class _FakeTurnReviewDialog:
        def __init__(self, data, show_tooltips: bool = True, parent=None) -> None:
            captured_tooltips.append(show_tooltips)

        def exec(self) -> int:
            return 1

        def decision_payload(self) -> TurnReviewDecision:
            return TurnReviewDecision(
                outcome="stop",
                new_prompt="",
                answers=(ReviewQuestionAnswer("q1", ("Áno",), "komentár"),),
                idea_decisions=(ReviewIdeaDecision("i1", "approve", "dobrý nápad"),),
            )

    monkeypatch.setattr(events_mod, "TurnReviewDialog", _FakeTurnReviewDialog)
    monkeypatch.setattr(controller, "handle_refresh_map", lambda: None)
    loop_res = SimpleNamespace(
        parsed=None,
        next_round=2,
        error_code="",
        error_output="",
        wip_state=WipEngineState(),
        tests_passed=True,
        test_file_warnings=(),
        repeated_error_detected=False,
        repeated_error_hash="",
        planned=None,
        auto_repair_needed=False,
        pending_repair=None,
    )
    controller._apply_loop_result(loop_res)
    assert captured_tooltips == [False]
    assert load_config_calls == 1
    assert applied_decisions == [
        ((("q1", ("Áno",), "komentár"),), (("i1", "approve", "dobrý nápad"),))
    ]


def test_protocols_and_cleaned_services_import_cleanly() -> None:
    import src.services.command_runner as command_runner
    import src.services.project_mapper as project_mapper
    import src.services.wip_state_engine as wip_state_engine
    import src.workflows.protocols as protocols

    assert protocols.CommandRunnerProtocol is not None
    assert command_runner is not None
    assert project_mapper is not None
    assert wip_state_engine is not None
