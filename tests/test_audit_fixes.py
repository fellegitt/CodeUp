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
    assert '"plus"' not in src_text
    assert '"add"' in src_text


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
    from src.workflows.pack_workflow import BudgetEstimate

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
        def estimate_budget(self, prompt_text: str, selected_files: object) -> BudgetEstimate:
            return BudgetEstimate(used_tokens=1234, max_tokens=8000)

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
            self.prompt_target_combo = MagicMock()
            self.right_sidebar = MagicMock()
            self.nav_group = MagicMock()
            self.splitter = MagicMock()
            self.center_splitter = MagicMock()
            self.test_output_edit = MagicMock()
            self.wip_panel = MagicMock()
            self.tests_panel = MagicMock()
            self.switch_to_tests_tab = MagicMock()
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
        test_results=(),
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
        (
            (ReviewQuestionAnswer("q1", ("Áno",), "komentár"),),
            (ReviewIdeaDecision("i1", "approve", "dobrý nápad"),),
        )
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


def test_pack_workflow_prepare_wip_state_initializes_session_without_double_increment(
    tmp_path: Path,
) -> None:
    from src.repositories.wip_repo import WipStateRepository
    from src.workflows.pack_workflow import PackWorkflow

    wip_repo = WipStateRepository(project_root=tmp_path)
    assert wip_repo.save_state(WipEngineState(active_session="", current_round=2)).is_ok

    wf = PackWorkflow(
        config_repo=SimpleNamespace(),
        map_repo=SimpleNamespace(),
        rules_repo=SimpleNamespace(),
        fs_repo=SimpleNamespace(),
        project_root=tmp_path,
        wip_state_repo=wip_repo,
    )
    first = wf._prepare_wip_state()
    assert first.is_ok
    state1, wip_txt1, _ = first.unwrap()
    assert state1.active_session.strip() != ""
    assert state1.current_round == 2
    assert state1.active_session in wip_txt1

    second = wf._prepare_wip_state()
    assert second.is_ok
    state2, _, _ = second.unwrap()
    assert state2.active_session == state1.active_session
    assert state2.current_round == 2


def test_pack_workflow_collect_candidates_validates_paths_and_os_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.workflows.pack_workflow import PackWorkflow

    target = tmp_path / "src" / "ok.py"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("x = 1\n", encoding="utf-8")

    wf = PackWorkflow(
        config_repo=SimpleNamespace(),
        map_repo=SimpleNamespace(),
        rules_repo=SimpleNamespace(),
        fs_repo=SimpleNamespace(),
        project_root=tmp_path,
    )
    res_ok = wf._collect_candidates(["src/ok.py"])
    assert res_ok.is_ok
    assert len(res_ok.unwrap()) == 1

    res_trav = wf._collect_candidates(["../secret.py"])
    assert res_trav.is_fail
    assert res_trav.error_code == "PATH_TRAVERSAL"

    res_abs = wf._collect_candidates(["/etc/passwd"])
    assert res_abs.is_fail
    assert res_abs.error_code == "INVALID_PATH"

    orig_is_symlink = Path.is_symlink

    def _fake_symlink(self: Path) -> bool:
        if self.name == "link.py":
            return True
        return orig_is_symlink(self)

    monkeypatch.setattr(Path, "is_symlink", _fake_symlink)
    res_sym = wf._collect_candidates(["src/link.py"])
    assert res_sym.is_fail
    assert res_sym.error_code == "SYMLINK_ERROR"

    def _boom_read(self: Path) -> bytes:
        raise OSError("disk read failed")

    monkeypatch.setattr(Path, "read_bytes", _boom_read)
    res_os = wf._collect_candidates(["src/ok.py"])
    assert res_os.is_fail
    assert res_os.error_code == "IO_ERROR"


def test_pack_workflow_filters_existing_attached_binary_files(tmp_path: Path) -> None:
    from src.workflows.pack_workflow import PackWorkflow

    bin_file = tmp_path / "assets" / "logo.bin"
    bin_file.parent.mkdir(parents=True, exist_ok=True)
    bin_file.write_bytes(b"\x00\x01\x02")

    wf = PackWorkflow(
        config_repo=SimpleNamespace(),
        map_repo=SimpleNamespace(),
        rules_repo=SimpleNamespace(),
        fs_repo=SimpleNamespace(),
        project_root=tmp_path,
    )
    filtered = wf._filter_existing_binaries(
        ["assets/logo.bin", "assets/missing.bin", "../evil.bin"]
    )
    assert filtered == ("assets/logo.bin",)


def test_project_workflow_regenerate_map_applies_effective_blacklist(
    tmp_path: Path,
) -> None:
    from src.domain.models_project import BlacklistConfig
    from src.repositories.global_config_repo import GlobalConfigRepository
    from src.workflows.project_workflow import regenerate_map

    (tmp_path / "src").mkdir(parents=True)
    (tmp_path / "src" / "keep.py").write_text("a = 1\n", encoding="utf-8")
    (tmp_path / "src" / "glob_skip.gen.py").write_text("b = 2\n", encoding="utf-8")
    (tmp_path / "src" / "proj_skip.py").write_text("c = 3\n", encoding="utf-8")
    (tmp_path / "src" / "ext_skip.log").write_text("d = 4\n", encoding="utf-8")

    global_cfg_path = tmp_path / "global_config.json"
    g_repo = GlobalConfigRepository(config_path=global_cfg_path)
    assert g_repo.save(GlobalConfig(blacklist_patterns=("*.gen.py",))).is_ok

    profile = ProjectProfile(
        name="Demo",
        root_path=str(tmp_path),
        blacklist=BlacklistConfig(files=("src/proj_skip.py",), extensions=(".log",)),
    )

    class _CfgRepo:
        def load_profile(self) -> Result[ProjectProfile]:
            return Result.ok(profile)

    saved_maps: list[str] = []

    class _MapRepo:
        def load_cache(self) -> Result[dict[str, object]]:
            return Result.ok({})

        def save_map(self, content: str) -> Result[Path]:
            saved_maps.append(content)
            p = tmp_path / ".codeup" / "map.txt"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
            return Result.ok(p)

        def save_cache(self, data: dict[str, object]) -> Result[Path]:
            return Result.ok(tmp_path / ".codeup" / "map_cache.json")

    res_global = regenerate_map(tmp_path, _CfgRepo(), _MapRepo(), profile=profile, global_config_repo=g_repo)
    assert res_global.is_ok
    map_text = res_global.unwrap().map_text
    assert "keep.py" in map_text
    assert "glob_skip.gen.py" not in map_text
    assert "proj_skip.py" not in map_text
    assert "ext_skip.log" not in map_text

    override_profile = ProjectProfile(
        name="Demo",
        root_path=str(tmp_path),
        overrides=ProjectOverrides(blacklist_patterns=("*.log",)),
        blacklist=BlacklistConfig(files=("src/proj_skip.py",)),
    )
    res_override = regenerate_map(
        tmp_path, _CfgRepo(), _MapRepo(), profile=override_profile, global_config_repo=g_repo
    )
    assert res_override.is_ok
    map_override = res_override.unwrap().map_text
    assert "keep.py" in map_override
    assert "glob_skip.gen.py" in map_override
    assert "ext_skip.log" not in map_override
    assert "proj_skip.py" not in map_override
