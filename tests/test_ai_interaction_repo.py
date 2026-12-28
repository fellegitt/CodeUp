from __future__ import annotations
#FP: [V3|test:C] | Deterministické unit testy štruktúrovaného JSON logovania interakcie AI a programu.

import json
import logging
from pathlib import Path

import pytest

from src.domain.models_project import CommandConfig, ProjectProfile
from src.domain.models_wip import WipEngineState
from src.domain.result import Result
from src.repositories.ai_interaction_repo import (
    AiInteractionPhase,
    AiInteractionRecord,
    AiInteractionRepository,
    AiInteractionStatus,
    AttachedFileMeta,
    build_interaction_record,
    log_ai_interaction,
    utc_now_iso,
)
from src.bootstrap import build_app_container
from src.domain.models_patch import TestResult
from src.gui.main_window.events import MainWindowController
from src.gui.main_window.signals import MainWindowSignals
from src.gui.main_window.view import MainWindowView
from src.repositories.config_repo import StoredProjectConfig
from src.repositories.history_repo import HistoryRepository
from src.repositories.wip_repo import WipStateRepository
from src.services.context_budgeter import BudgetedPromptResult
from src.services.prompt_splitter import PromptPart
from src.workflows.loop_workflow import LoopWorkflow
from src.workflows.pack_workflow import PackResult, PackWorkflow
from src.workflows.verify_workflow import VerifyWorkflow


class _ConfigRepoStub:
    def _profile(self) -> ProjectProfile:
        return ProjectProfile(
            name="Demo",
            root_path=".",
            commands=CommandConfig(test_command=("pytest",)),
        )

    def load_config(self) -> Result[StoredProjectConfig]:
        return Result.ok(StoredProjectConfig(profile=self._profile()))

    def save_config(self, config: StoredProjectConfig) -> Result[Path]:
        return Result.ok(Path(".codeup/project.json"))

    def load_profile(self) -> Result[ProjectProfile]:
        return Result.ok(self._profile())

    def save_profile(self, profile: ProjectProfile, show_tooltips: bool = True) -> Result[Path]:
        return Result.ok(Path(".codeup/project.json"))


class _MapRepoStub:
    def load_map(self) -> Result[str]:
        return Result.ok("root/\n src/\n  app.py|Demo\n")

    def save_map(self, content: str) -> Result[Path]:
        return Result.ok(Path(".codeup/map.txt"))

    def load_cache(self) -> Result[dict[str, object]]:
        return Result.ok({})

    def save_cache(self, cache: dict[str, object]) -> Result[Path]:
        return Result.ok(Path(".codeup/map_cache.json"))


class _RulesRepoStub:
    def load_rules(self) -> Result[str]:
        return Result.ok("Rule 1")

    def save_rules(self, content: str) -> Result[Path]:
        return Result.ok(Path(".codeup/coding_rules.md"))

    def reset_to_default(self) -> Result[str]:
        return Result.ok("Rule 1")


class _ProjectFsRepoStub:
    def __init__(self, root: Path) -> None:
        self.root = root

    def read_file(self, rel_path: str) -> Result[str]:
        target = self.root / rel_path
        if not target.is_file():
            return Result.fail("Nenájdený", "NOT_FOUND")
        return Result.ok(target.read_text(encoding="utf-8"))

    def write_file(self, rel_path: str, content: str) -> Result[Path]:
        target = self.root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return Result.ok(target)

    def delete_file(self, rel_path: str) -> Result[bool]:
        return Result.ok(True)

    def create_undo_snapshot(self, rel_paths: list[str]) -> Result[object]:
        return Result.fail("Nepoužité", "UNUSED")

    def count_undo_snapshots(self) -> int:
        return 0

    def load_undo_snapshot(self) -> Result[object]:
        return Result.fail("Nepoužité", "UNUSED")

    def restore_undo_snapshot(self, snapshot: object = None) -> Result[tuple[str, ...]]:
        return Result.ok(())

    def save_screenshot(self, filename: str, data: bytes) -> Result[Path]:
        return Result.ok(self.root / filename)

    def list_screenshots(self) -> Result[tuple[Path, ...]]:
        return Result.ok(())

    def delete_screenshot(self, filename: str) -> Result[bool]:
        return Result.ok(True)

    def write_prompt_text(self, content: str) -> Result[Path]:
        return self.write_file(".codeup/prompt.txt", content)

    def write_prompt_pack(self, parts: list[str]) -> Result[tuple[Path, ...]]:
        out_dir = self.root / ".codeup/out"
        out_dir.mkdir(parents=True, exist_ok=True)
        paths: list[Path] = []
        for idx, body in enumerate(parts, start=1):
            p = out_dir / f"prompt_{idx:02d}.txt"
            p.write_text(body, encoding="utf-8")
            paths.append(p)
        return Result.ok(tuple(paths))


def test_ai_interaction_repo_atomic_json_and_validation(tmp_path: Path) -> None:
    repo = AiInteractionRepository(project_root=tmp_path, max_records=2)
    with pytest.raises(ValueError):
        AttachedFileMeta(rel_path="", size_bytes=10)
    with pytest.raises(ValueError):
        AiInteractionRecord(phase=AiInteractionPhase.PROMPT_BUILD, timestamp="", round_number=1)

    for idx in range(1, 4):
        rec = AiInteractionRecord(
            phase=AiInteractionPhase.PROMPT_BUILD,
            timestamp=utc_now_iso(),
            run_id="run-1",
            round_number=idx,
            status=AiInteractionStatus.OK,
            duration_ms=12.5,
            prompt_text=f"Prompt {idx}",
            attached_files=(AttachedFileMeta(rel_path="src/a.py", size_bytes=42, estimated_tokens=12),),
            result_summary=f"OK {idx}",
        )
        assert repo.append_record(rec).is_ok

    assert repo.log_path.suffix == ".json"
    raw = json.loads(repo.log_path.read_text(encoding="utf-8"))
    assert raw["schema_version"] == 1
    assert len(raw["records"]) == 2
    assert [r["round"] for r in raw["records"]] == [2, 3]

    read_res = repo.read_records()
    assert read_res.is_ok
    assert [r.round_number for r in read_res.unwrap()] == [2, 3]
    assert repo.clear().is_ok
    assert repo.read_records().unwrap() == ()


def test_pack_workflow_logs_metadata_without_file_contents(tmp_path: Path) -> None:
    secret_body = "SECRET_SOURCE_CONTENT_DO_NOT_LOG = 123456\n"
    src_file = tmp_path / "src" / "app.py"
    src_file.parent.mkdir(parents=True, exist_ok=True)
    src_file.write_text(secret_body, encoding="utf-8", newline="\n")

    interaction_repo = AiInteractionRepository(project_root=tmp_path)
    wf = PackWorkflow(
        config_repo=_ConfigRepoStub(),
        map_repo=_MapRepoStub(),
        rules_repo=_RulesRepoStub(),
        fs_repo=_ProjectFsRepoStub(tmp_path),
        project_root=tmp_path,
        wip_state_repo=WipStateRepository(tmp_path),
        interaction_repo=interaction_repo,
    )

    res = wf.pack_prompt("Uprav modul app.py", selected_files=["src/app.py"])
    assert res.is_ok

    raw_log = interaction_repo.log_path.read_text(encoding="utf-8")
    assert secret_body.strip() not in raw_log
    records = interaction_repo.read_records().unwrap()
    assert len(records) == 1
    rec = records[0]
    assert rec.phase == AiInteractionPhase.PROMPT_BUILD
    assert rec.status == AiInteractionStatus.OK
    assert rec.prompt_text == "Uprav modul app.py"
    assert len(rec.attached_files) == 1
    assert rec.attached_files[0].rel_path == "src/app.py"
    assert rec.attached_files[0].size_bytes == len(secret_body.encode("utf-8"))
    assert rec.attached_files[0].estimated_tokens > 0


def test_loop_workflow_logs_full_lifecycle_and_failures(tmp_path: Path) -> None:
    target = tmp_path / "src" / "mod.py"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("VALUE = 1\n", encoding="utf-8")

    wip_repo = WipStateRepository(tmp_path)
    wip_repo.save_state(WipEngineState(active_session="sess-1", current_round=1))
    interaction_repo = AiInteractionRepository(project_root=tmp_path)

    def _run_commands(commands: object, cwd: object = None, timeout_sec: int = 120, env: object = None) -> Result[tuple[object, ...]]:
        from src.domain.models_patch import TestResult
        return Result.ok((TestResult(command="pytest tests/test_mod.py", passed=True, exit_code=0),))

    wf = LoopWorkflow(
        project_root=tmp_path,
        wip_state_repo=wip_repo,
        history_repo=HistoryRepository(tmp_path),
        run_commands=_run_commands,
        test_command_builder=lambda targets, level: (("pytest", *targets),),
        interaction_repo=interaction_repo,
    )

    valid_response = (
        "~~~~\n"
        "#@@ HEADER\n"
        "#@@ WRITE src/mod.py\n"
        "VALUE = 2\n"
        "#@@ END\n"
        "#!!#\n"
        '{"session": "sess-1", "round": 1, "summary": "Zmena VALUE", "tests": ["tests/test_mod.py"]}\n'
        "~~~~"
    )
    res = wf.execute_round(valid_response)
    assert res.is_ok

    phases = [rec.phase for rec in interaction_repo.read_records().unwrap()]
    assert phases == [
        AiInteractionPhase.RESPONSE_RECEIVE,
        AiInteractionPhase.BLOCK_PARSE,
        AiInteractionPhase.PATCH_PLAN,
        AiInteractionPhase.PATCH_APPLY,
        AiInteractionPhase.VERIFICATION,
    ]
    raw_log = interaction_repo.log_path.read_text(encoding="utf-8")
    assert "VALUE = 1" not in raw_log

    bad_res = wf.execute_round("neplatna odpoved bez bloku")
    assert bad_res.is_ok
    all_records = interaction_repo.read_records().unwrap()
    assert all_records[-1].phase == AiInteractionPhase.BLOCK_PARSE
    assert all_records[-1].status == AiInteractionStatus.FAILED


def test_bootstrap_wires_ai_interaction_repo(tmp_path: Path) -> None:
    container = build_app_container(project_root=tmp_path, app_state_path=tmp_path / ".codeup/app_state.json")
    assert isinstance(container.ai_interaction_repo, AiInteractionRepository)
    assert container.ai_interaction_repo.log_path == tmp_path / ".codeup/ai_interaction.json"
    assert container.pack_workflow.interaction_repo is container.ai_interaction_repo
    assert container.loop_workflow.interaction_repo is container.ai_interaction_repo
    assert container.verify_workflow.interaction_repo is container.ai_interaction_repo


def test_verify_workflow_logs_verification_phase(tmp_path: Path) -> None:
    interaction_repo = AiInteractionRepository(project_root=tmp_path)

    def _pass_runner(commands: object, cwd: object = None, timeout_sec: int = 120, env: object = None) -> Result[tuple[TestResult, ...]]:
        return Result.ok((TestResult(command="pytest -q", passed=True, exit_code=0),))

    wf_ok = VerifyWorkflow(
        project_root=tmp_path,
        config_repo=_ConfigRepoStub(),
        map_repo=_MapRepoStub(),
        run_commands=_pass_runner,
        wip_state_repo=WipStateRepository(tmp_path),
        interaction_repo=interaction_repo,
    )
    res_ok = wf_ok.verify(["tests/test_a.py"])
    assert res_ok.is_ok

    def _fail_runner(commands: object, cwd: object = None, timeout_sec: int = 120, env: object = None) -> Result[tuple[TestResult, ...]]:
        return Result.ok((TestResult(command="pytest -q", passed=False, exit_code=1, stderr="assertion failed"),))

    wf_fail = VerifyWorkflow(
        project_root=tmp_path,
        config_repo=_ConfigRepoStub(),
        map_repo=_MapRepoStub(),
        run_commands=_fail_runner,
        wip_state_repo=WipStateRepository(tmp_path),
        interaction_repo=interaction_repo,
    )
    res_fail = wf_fail.verify(["tests/test_a.py"])
    assert res_fail.is_ok

    records = interaction_repo.read_records().unwrap()
    assert len(records) == 2
    assert records[0].phase == AiInteractionPhase.VERIFICATION
    assert records[0].status == AiInteractionStatus.OK
    assert records[1].phase == AiInteractionPhase.VERIFICATION
    assert records[1].status == AiInteractionStatus.FAILED
    assert records[1].error_code == "VERIFY_FAILED"


class _BrowserPasterStub:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Path, ...]]] = []
        self.status_changed = _SignalStub()
        self.paste_completed = _SignalStub()
        self.manual_paste_required = _SignalStub()

    def start_paste(self, profile: object, text: str = "", file_paths: tuple[Path, ...] = ()) -> Result[None]:
        self.calls.append((text, tuple(file_paths)))
        return Result.ok(None)

    def cancel(self) -> None:
        return None


class _SignalStub:
    def __init__(self) -> None:
        self.callbacks: list[object] = []

    def connect(self, callback: object) -> None:
        self.callbacks.append(callback)

    def disconnect(self, callback: object = None) -> None:
        return None


class _ClipboardScannerStub:
    def __init__(self) -> None:
        self.processed: list[str] = []
        self.contract_detected = _SignalStub()

    def register_outgoing_hash(self, text: str) -> None:
        return None

    def register_outgoing_text(self, text: str) -> None:
        return None

    def mark_processed(self, text: str) -> None:
        self.processed.append(text)

    def start(self) -> None:
        return None

    def stop(self) -> None:
        return None


def test_events_controller_logs_send_and_receive_phases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from PySide6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
    container = build_app_container(project_root=tmp_path, app_state_path=tmp_path / ".codeup/app_state.json")
    signals = MainWindowSignals()
    view = MainWindowView(signals)
    paster = _BrowserPasterStub()
    scanner = _ClipboardScannerStub()
    controller = MainWindowController(
        container=container,
        view=view,
        signals=signals,
        browser_paster=paster,  # type: ignore[arg-type]
        clipboard_scanner=scanner,  # type: ignore[arg-type]
    )
    try:
        out_file = tmp_path / ".codeup" / "out" / "prompt_01.txt"
        out_file.parent.mkdir(parents=True, exist_ok=True)
        secret_payload = "SECRET_PROMPT_CONTENT_NEVER_IN_LOG"
        out_file.write_text(secret_payload, encoding="utf-8")
        pack_res = PackResult(
            bundle=BudgetedPromptResult(
                parts=(
                    PromptPart(
                        filename="prompt_01.txt",
                        index=1,
                        content=secret_payload,
                        token_count=10,
                        included_files=("src/app.py",),
                    ),
                ),
                total_tokens=10,
                included_files=("src/app.py",),
                dropped_files=(),
                attached_binary_files=(),
                screenshot_paths=(),
                maintenance_files=(),
                total_attachments=1,
            ),
            written_paths=(out_file,),
            selected_files=("src/app.py",),
            screenshot_paths=(),
        )

        view.copy_as_text_check.setChecked(True)
        controller._apply_pack_result(pack_res)

        view.copy_as_text_check.setChecked(False)
        controller._apply_pack_result(pack_res)
        controller._on_paste_completed("Vložené do prehliadača.")
        controller._on_manual_paste_required("Vyžaduje sa manuálne Ctrl+V.")

        monkeypatch.setattr(
            "src.gui.main_window.events.read_ai_response_from_clipboard",
            lambda: Result.fail("Schránka je prázdna", "CLIPBOARD_EMPTY"),
        )
        controller.handle_apply_from_clipboard()

        monkeypatch.setattr(
            "src.gui.main_window.events.read_ai_response_from_clipboard",
            lambda: Result.ok("AI odpoveď zo schránky"),
        )
        monkeypatch.setattr(controller, "_submit_bg", lambda *args, **kwargs: None)
        controller.handle_apply_from_clipboard()
        controller._on_contract_detected("AI odpoveď zo skenera")

        repo = container.ai_interaction_repo
        assert repo is not None
        raw_log = repo.log_path.read_text(encoding="utf-8")
        assert secret_payload not in raw_log

        records = repo.read_records().unwrap()
        phases = [(r.phase, r.status) for r in records]
        assert phases == [
            (AiInteractionPhase.PROMPT_SEND_CLIPBOARD, AiInteractionStatus.OK),
            (AiInteractionPhase.PROMPT_SEND_BROWSER, AiInteractionStatus.OK),
            (AiInteractionPhase.PROMPT_SEND_BROWSER, AiInteractionStatus.OK),
            (AiInteractionPhase.PROMPT_SEND_BROWSER, AiInteractionStatus.FAILED),
            (AiInteractionPhase.RESPONSE_RECEIVE, AiInteractionStatus.FAILED),
            (AiInteractionPhase.RESPONSE_RECEIVE, AiInteractionStatus.OK),
            (AiInteractionPhase.RESPONSE_RECEIVE, AiInteractionStatus.OK),
        ]
    finally:
        controller.shutdown()
        view.close()


def test_build_interaction_record_defaults_rounding_and_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.repositories.ai_interaction_repo.utc_now_iso", lambda: "2026-01-02T03:04:05+00:00")
    rec_default = build_interaction_record(
        phase=AiInteractionPhase.VERIFICATION,
        run_id="verify",
        round_number=2,
        status=AiInteractionStatus.OK,
        duration_ms=12.3456,
        metadata={"mode": "standard", "commands": 3},
    )
    assert rec_default.timestamp == "2026-01-02T03:04:05+00:00"
    assert rec_default.duration_ms == 12.35
    assert rec_default.metadata == (("mode", "standard"), ("commands", 3))

    rec_explicit = build_interaction_record(
        phase=AiInteractionPhase.PROMPT_BUILD,
        timestamp="2026-05-06T00:00:00+00:00",
        attached_files=[AttachedFileMeta(rel_path="src/a.py", size_bytes=10)],
        metadata=(("source", "manual"),),
    )
    assert rec_explicit.timestamp == "2026-05-06T00:00:00+00:00"
    assert rec_explicit.attached_files == (AttachedFileMeta(rel_path="src/a.py", size_bytes=10),)
    assert rec_explicit.metadata == (("source", "manual"),)


def test_log_ai_interaction_handles_none_success_and_failure_logging(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    assert log_ai_interaction(None, phase=AiInteractionPhase.PROMPT_BUILD, run_id="r0") is None

    repo = AiInteractionRepository(project_root=tmp_path)
    ok_res = log_ai_interaction(
        repo,
        phase=AiInteractionPhase.VERIFICATION,
        timestamp="2026-01-01T00:00:00+00:00",
        run_id="verify",
        round_number=1,
        status=AiInteractionStatus.OK,
        duration_ms=4.567,
        result_summary="Prešlo",
        metadata={"mode": "standard"},
    )
    assert ok_res is not None and ok_res.is_ok
    saved = repo.read_records().unwrap()
    assert len(saved) == 1
    assert saved[0].duration_ms == 4.57
    assert saved[0].metadata == (("mode", "standard"),)

    class _FailingRepoStub:
        def append_record(self, record: AiInteractionRecord) -> Result[AiInteractionRecord]:
            return Result.fail("Disk je plný", "IO_ERROR")

    test_logger = logging.getLogger("test.ai_interaction")
    with caplog.at_level(logging.WARNING, logger="test.ai_interaction"):
        fail_res = log_ai_interaction(
            _FailingRepoStub(),
            phase=AiInteractionPhase.VERIFICATION,
            timestamp="2026-01-01T00:00:01+00:00",
            status=AiInteractionStatus.FAILED,
            logger=test_logger,
        )
    assert fail_res is not None and fail_res.is_fail
    assert "verification" in caplog.text
    assert "Disk je plný" in caplog.text
