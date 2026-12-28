from __future__ import annotations
#FP: [V3|test:C] | Regresné testy normalizácie ciest pre repair_planner, verify_workflow a context_budgeter.

from pathlib import Path
import pytest

from src.domain.enums import WipStatus
from src.domain.models_wip import WipTask
from src.services.context_budgeter import collect_file_candidates
from src.services.repair_planner import extract_affected_files, select_repair_files
from src.workflows.verify_workflow import VerifyWorkflow


def test_repair_planner_ignores_windows_and_posix_absolute_paths() -> None:
    msg = (
        r"Operácia zlyhala: D:\Dev\CodeUp\.codeup\out\prompt_01.txt "
        "a tiež /Dev/CodeUp/.codeup/out/prompt_01.txt v src/services/repair_planner.py"
    )
    extracted = extract_affected_files(msg, explicit_files=(r"D:\Dev\CodeUp\.codeup\out\prompt_01.txt",))
    assert extracted == ("src/services/repair_planner.py",)
    assert all(not p.startswith("/") and ":" not in p for p in extracted)


def test_repair_planner_select_repair_files_filters_absolute_paths() -> None:
    from src.domain.models_wip import PendingRepair

    repair = PendingRepair(
        error_code="PATCH_ERROR",
        error_message="Chyba",
        affected_files=("/Dev/CodeUp/.codeup/out/prompt_01.txt", "src/utils/path_utils.py"),
        error_hash="abc123",
    )
    selected = select_repair_files(repair, extra_files=(r"C:\temp\bad.py", "tests/test_utils.py"))
    assert selected == ("src/utils/path_utils.py", "tests/test_utils.py")


def test_verify_workflow_collect_failed_files_converts_project_abs_paths(tmp_path: Path) -> None:
    wf = VerifyWorkflow(
        project_root=tmp_path,
        config_repo=None,  # type: ignore[arg-type]
        map_repo=None,  # type: ignore[arg-type]
        wip_repo=None,  # type: ignore[arg-type]
        run_commands=None,  # type: ignore[arg-type]
    )
    inside = tmp_path / "tests" / "test_sample.py"
    inside.parent.mkdir(parents=True, exist_ok=True)
    inside.write_text("", encoding="utf-8")
    outside = "/etc/passwd"
    wip = (WipTask(task_id="1", title="T", status=WipStatus.TEST_FAILED, files=("src/a.py",)),)
    collected = wf.collect_failed_files(
        test_targets=(str(inside),),
        wip_tasks=wip,
        failed_tests=(f"{outside}::test_x", "tests/test_other.py::test_y"),
    )
    assert collected == ("tests/test_sample.py", "src/a.py", "tests/test_other.py")


def test_context_budgeter_collect_file_candidates_rejects_absolute_path(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Absolútna cesta nie je povolená"):
        collect_file_candidates(tmp_path, ("/Dev/CodeUp/.codeup/out/prompt_01.txt",))
