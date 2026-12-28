from __future__ import annotations
#FP: [V3|test:C] | Deterministické unit testy pre Krok 2 (manifest, ROLLBACK_CONFLICT, prázdne testy, token cache).

import hashlib
import json
from pathlib import Path

import pytest

from src.domain.enums import WipStatus
from src.domain.models_wip import WipState, WipTask
from src.domain.result import Result
from src.repositories.project_fs_repo import (
    ProjectFsRepository,
    detect_rollback_conflicts,
    validate_manifest_payload,
)
from src.services.wip_state_engine import apply_verify_report, build_verify_report
from src.workflows.pack_workflow import PackWorkflow


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_empty_verify_report_is_never_success() -> None:
    report = build_verify_report(())
    assert report.exit_code == 1
    assert not report.passed
    assert report.error_output

    task = WipTask("t1", "Úloha", "Popis", WipStatus.AWAITING_TEST, ("src/a.py",))
    state = WipState(tasks=(task,))
    updated = apply_verify_report(state, report)
    assert updated.tasks[0].status == WipStatus.TEST_FAILED


def test_manifest_atomic_write_and_validation(tmp_path: Path) -> None:
    repo = ProjectFsRepository(project_root=tmp_path)
    backup_dir = tmp_path / ".codeup" / "backups" / "iter_1"
    manifest = {
        "transaction_status": "in_progress",
        "files": {
            "src/a.py": {
                "existed_before": True,
                "operation": "replace",
                "pre_hash": _sha256("old"),
                "expected_post_hash": _sha256("new"),
                "encoding": "utf-8",
                "written": False,
                "deleted": False,
                "post_hash": None,
            }
        },
    }
    write_res = repo.write_transaction_manifest(backup_dir, manifest)
    assert write_res.is_ok
    read_res = repo.read_transaction_manifest(backup_dir)
    assert read_res.is_ok
    assert read_res.unwrap()["transaction_status"] == "in_progress"

    corrupt = backup_dir / "manifest.json"
    corrupt.write_text(json.dumps({"transaction_status": "broken"}), encoding="utf-8")
    assert repo.read_transaction_manifest(backup_dir).is_fail
    assert validate_manifest_payload({"transaction_status": "invalid", "files": {}}).is_fail


def test_rollback_conflict_detection_written_and_crash_states(tmp_path: Path) -> None:
    target = tmp_path / "a.txt"
    target.write_text("new", encoding="utf-8")
    old_h = _sha256("old")
    new_h = _sha256("new")
    other_h = _sha256("other")

    # Pád medzi zápisom a aktualizáciou manifestu: hash sa zhoduje s expected_post_hash -> bez konfliktu
    crash_manifest = {
        "transaction_status": "in_progress",
        "files": {
            "a.txt": {
                "existed_before": True,
                "operation": "replace",
                "pre_hash": old_h,
                "expected_post_hash": new_h,
                "encoding": "utf-8",
                "written": False,
                "deleted": False,
                "post_hash": None,
            }
        },
    }
    assert detect_rollback_conflicts(tmp_path, crash_manifest) == ()

    # Externá zmena -> ROLLBACK_CONFLICT
    target.write_text("external", encoding="utf-8")
    conflicts = detect_rollback_conflicts(tmp_path, crash_manifest)
    assert len(conflicts) == 1
    assert "ROLLBACK_CONFLICT" in conflicts[0]

    # written=True, deleted=True, ale súbor znovu existuje -> ROLLBACK_CONFLICT
    del_manifest = {
        "transaction_status": "in_progress",
        "files": {
            "a.txt": {
                "existed_before": True,
                "operation": "delete",
                "pre_hash": old_h,
                "expected_post_hash": None,
                "encoding": "utf-8",
                "written": True,
                "deleted": True,
                "post_hash": None,
            }
        },
    }
    assert any("ROLLBACK_CONFLICT" in c for c in detect_rollback_conflicts(tmp_path, del_manifest))

    # written=True, deleted=False, nezhoda post_hash -> ROLLBACK_CONFLICT
    post_manifest = {
        "transaction_status": "in_progress",
        "files": {
            "a.txt": {
                "existed_before": True,
                "operation": "replace",
                "pre_hash": old_h,
                "expected_post_hash": other_h,
                "encoding": "utf-8",
                "written": True,
                "deleted": False,
                "post_hash": other_h,
            }
        },
    }
    assert any("ROLLBACK_CONFLICT" in c for c in detect_rollback_conflicts(tmp_path, post_manifest))


def test_project_fs_repo_rejects_symlinks(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside_target.txt"
    outside.write_text("secret", encoding="utf-8")
    link = tmp_path / "sym.txt"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("OS neumožňuje vytvárať symlinky bez oprávnení.")
    repo = ProjectFsRepository(project_root=tmp_path)
    res = repo.read_file("sym.txt")
    assert res.is_fail
    assert res.error_code == "SYMLINK_FORBIDDEN"


class _StubFsRepo:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.read_calls = 0

    def read_file(self, rel_path: str) -> Result[str]:
        self.read_calls += 1
        return Result.ok((self.root / rel_path).read_text(encoding="utf-8"))


class _DummyRepo:
    pass


def test_pack_workflow_token_cache_uses_mtime_and_size(tmp_path: Path) -> None:
    sample = tmp_path / "sample.py"
    sample.write_text("x = 1\n" * 10, encoding="utf-8")
    fs_stub = _StubFsRepo(tmp_path)
    wf = PackWorkflow(
        config_repo=_DummyRepo(),  # type: ignore[arg-type]
        map_repo=_DummyRepo(),  # type: ignore[arg-type]
        rules_repo=_DummyRepo(),  # type: ignore[arg-type]
        wip_repo=_DummyRepo(),  # type: ignore[arg-type]
        fs_repo=fs_stub,  # type: ignore[arg-type]
        project_root=tmp_path,
    )
    first = wf.estimate_file_tokens(("sample.py",))
    second = wf.estimate_file_tokens(("sample.py",))
    assert first == second
    assert fs_stub.read_calls == 1

    sample.write_text("x = 1\n" * 30, encoding="utf-8")
    third = wf.estimate_file_tokens(("sample.py",))
    assert third["sample.py"] > first["sample.py"]
    assert fs_stub.read_calls == 2
