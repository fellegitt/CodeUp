from __future__ import annotations
#FP: [V3|test:C] | Cielené unit testy pre global_config_repo vo VerifyWorkflow, normalizáciu attached_binary_files a jednotný WIP kontrakt.

from pathlib import Path
from types import SimpleNamespace

import pytest

from src.domain.enums import WipTaskStatus
from src.domain.models_project import CommandConfig, GlobalConfig, ProjectProfile
from src.domain.models_wip import VerifyReport, WipEngineState, WipEngineTask
from src.domain.result import Result
from src.gui.main_window.events import MainWindowController, _resolve_existing_binary_paths
from src.services.wip_state_engine import apply_verify_report_to_engine
from src.workflows import verify_workflow as verify_mod
from src.workflows.verify_workflow import VerifyWorkflow


def test_verify_workflow_passes_global_config_repo_to_regenerate_map(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict[str, object] = {}

    def _fake_regenerate_map(
        project_root: Path, config_repo: object, map_repo: object,
        profile: ProjectProfile | None = None, global_config_repo: object | None = None,
    ) -> Result[None]:
        captured.update(project_root=project_root, config_repo=config_repo, map_repo=map_repo, profile=profile, global_config_repo=global_config_repo)
        return Result.ok(None)

    monkeypatch.setattr(verify_mod, "regenerate_map", _fake_regenerate_map)

    class _FakeGlobalConfigRepo:
        def load(self) -> Result[GlobalConfig]:
            return Result.ok(GlobalConfig())

        def save(self, config: GlobalConfig) -> Result[Path]:
            return Result.ok(tmp_path / "global_config.json")

    profile = ProjectProfile(name="Demo", root_path=str(tmp_path), commands=CommandConfig(test_command=("pytest",)))
    fake_global = _FakeGlobalConfigRepo()
    wf = VerifyWorkflow(
        project_root=tmp_path,
        config_repo=SimpleNamespace(load_profile=lambda: Result.ok(profile)),  # type: ignore[arg-type]
        map_repo=SimpleNamespace(),  # type: ignore[arg-type]
        run_commands=lambda cmds, cwd=None, timeout_sec=120, env=None: Result.ok(()),
        global_config_repo=fake_global,
    )
    assert wf.verify().is_ok
    assert captured["global_config_repo"] is fake_global
    assert captured["profile"] == profile


def test_resolve_existing_binary_paths_handles_relative_absolute_str_and_path(tmp_path: Path) -> None:
    rel_file = tmp_path / "assets" / "report.xlsx"
    rel_file.parent.mkdir(parents=True, exist_ok=True)
    rel_file.write_bytes(b"binary-rel")
    abs_file = tmp_path / "outside.bin"
    abs_file.write_bytes(b"binary-abs")
    folder = tmp_path / "assets"

    result = _resolve_existing_binary_paths(
        ("assets/report.xlsx", str(abs_file), Path("assets/report.xlsx"), abs_file, "missing.bin", "", str(folder)),
        tmp_path,
    )
    assert result == (rel_file, abs_file, rel_file, abs_file)


def test_apply_pack_result_normalizes_attached_binary_files_before_paste(tmp_path: Path) -> None:
    written = tmp_path / "prompt_01.txt"
    written.write_text("prompt", encoding="utf-8")
    shot = tmp_path / "shot.webp"
    shot.write_bytes(b"webp")
    bin_rel = tmp_path / "assets" / "data.pdf"
    bin_rel.parent.mkdir(parents=True, exist_ok=True)
    bin_rel.write_bytes(b"pdf")

    captured: dict[str, object] = {}

    class _FakePaster:
        def start_paste(self, profile: object, text: str = "", file_paths: tuple[Path, ...] = ()) -> Result[None]:
            captured["file_paths"] = file_paths
            return Result.ok(None)

    fake_self = SimpleNamespace(
        container=SimpleNamespace(project_root=tmp_path),
        view=SimpleNamespace(copy_as_text_check=SimpleNamespace(isChecked=lambda: False), set_retry_paste_enabled=lambda _v: None),
        resolve_target_profile=lambda: SimpleNamespace(name="Gemini"),
        _browser_paster=_FakePaster(),
        _show_error=lambda _t, _m: None,
        _to_attached_meta=lambda _paths: (),
        _log_interaction=lambda **_kw: None,
    )
    fake_res = SimpleNamespace(
        bundle=SimpleNamespace(parts=()), written_paths=(written,), screenshot_paths=(shot,),
        attached_binary_files=("assets/data.pdf", "assets/missing.pdf"), wip_state=None,
    )
    MainWindowController._apply_pack_result(fake_self, fake_res)  # type: ignore[arg-type]
    assert captured["file_paths"] == (written, shot, bin_rel)


def test_apply_verify_report_matches_unified_transition_contract() -> None:
    state = WipEngineState(
        tasks=(
            WipEngineTask(id="t1", title="Čaká na test", status=WipTaskStatus.AWAITING_TEST),
            WipEngineTask(id="t2", title="Rozpracovaná", status=WipTaskStatus.IN_PROGRESS),
        )
    )
    failed = apply_verify_report_to_engine(state, VerifyReport(exit_code=1, command="pytest", error_output="boom"))
    assert failed.tasks[0].status == WipTaskStatus.TEST_FAILED
    assert failed.tasks[1].status == WipTaskStatus.IN_PROGRESS

    passed = apply_verify_report_to_engine(failed, VerifyReport(exit_code=0, command="pytest"))
    assert passed.tasks[0].status == WipTaskStatus.DONE
    assert passed.last_verify_error == ""
