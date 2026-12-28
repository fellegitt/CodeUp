from __future__ import annotations
#FP: [V3|test:C] | Deterministické unit testy štruktúrovaného JSON logovania interakcie AI a programu.

import json
from pathlib import Path

import pytest

from src.domain.models_project import ProjectProfile, StoredProjectConfig
from src.domain.models_wip import WipEngineState, WipState
from src.domain.result import Result
from src.repositories.ai_interaction_repo import (
    AiInteractionPhase,
    AiInteractionRecord,
    AiInteractionRepository,
    AiInteractionStatus,
    AttachedFileMeta,
    utc_now_iso,
)
from src.repositories.history_repo import HistoryRepository
from src.repositories.wip_repo import WipStateRepository
from src.workflows.loop_workflow import LoopWorkflow
from src.workflows.pack_workflow import PackWorkflow


class _ConfigRepoStub:
    def load_config(self) -> Result[StoredProjectConfig]:
        return Result.ok(StoredProjectConfig(profile=ProjectProfile(name="Demo", root_path=".")))

    def save_config(self, config: StoredProjectConfig) -> Result[Path]:
        return Result.ok(Path(".codeup/project.json"))

    def load_profile(self) -> Result[ProjectProfile]:
        return Result.ok(ProjectProfile(name="Demo", root_path="."))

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


class _WipRepoStub:
    def load(self) -> Result[WipState]:
        return Result.ok(WipState())

    def save(self, state: WipState) -> Result[Path]:
        return Result.ok(Path(".codeup/wip.json"))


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
    src_file.write_text(secret_body, encoding="utf-8")

    interaction_repo = AiInteractionRepository(project_root=tmp_path)
    wf = PackWorkflow(
        config_repo=_ConfigRepoStub(),
        map_repo=_MapRepoStub(),
        rules_repo=_RulesRepoStub(),
        wip_repo=_WipRepoStub(),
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
