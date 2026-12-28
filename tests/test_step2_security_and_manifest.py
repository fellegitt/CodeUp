from __future__ import annotations
#FP: [V3|test:C] | Deterministické testy Kroku 2: bezpečnosť ciest, symlinkov, príkazov, CRLF/LF/BOM, CancelToken a manifest.

import os
import sys
from pathlib import Path

import pytest

from src.background.task_runner import CancelToken
from src.domain.enums import PatchAction, ProjectPlatform
from src.domain.models_patch import PatchOperation
from src.domain.models_project import CommandConfig, ProjectProfile
from src.repositories.fs_atomic import (
    atomic_write_manifest,
    check_rollback_conflicts,
    read_manifest_safe,
    sha256_bytes,
)
from src.services.command_runner import run_command
from src.services.patch_planner import decode_utf8_strict, encode_with_single_bom, plan_patch
from src.utils.path_utils import (
    is_protected_relative_path,
    validate_no_symlinks,
    validate_patch_relative_path,
    validate_test_target,
)
from src.workflows.verify_workflow import build_verify_commands


def test_protected_paths_and_windows_normalization() -> None:
    for bad in (".git/config", ".GIT/HEAD", ".codeup./wip.json", ".venv /bin/python", "VENV/Lib/a.py", "../secret.py"):
        assert is_protected_relative_path(bad) or ".." in bad
        with pytest.raises(ValueError):
            validate_patch_relative_path(bad)
    assert validate_patch_relative_path("src/app.py") == "src/app.py"


def test_validate_no_symlinks_rejects_file_and_parent(tmp_path: Path) -> None:
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    real_file = real_dir / "a.py"
    real_file.write_text("x = 1\n", encoding="utf-8")
    link_dir = tmp_path / "link_dir"
    link_file = tmp_path / "link_file.py"
    try:
        os.symlink(real_dir, link_dir)
        os.symlink(real_file, link_file)
    except OSError:
        pytest.skip("Platforma neumožňuje vytváranie symlinkov bez oprávnení.")
    with pytest.raises(ValueError):
        validate_no_symlinks(tmp_path, "link_file.py")
    with pytest.raises(ValueError):
        validate_no_symlinks(tmp_path, "link_dir/a.py")
    assert validate_no_symlinks(tmp_path, "real/a.py") == real_file.resolve()


def test_validate_test_target_multiplatform() -> None:
    assert validate_test_target("tests/test_a.py::test_ok", "python") == "tests/test_a.py::test_ok"
    assert validate_test_target("test/widget_test.dart", "flutter") == "test/widget_test.dart"
    for bad in ("-k foo", "tests/a.py; rm -rf /", "src/main.py", "tests/../a.py", "tests/a b.py"):
        with pytest.raises(ValueError):
            validate_test_target(bad, "python")
    with pytest.raises(ValueError):
        validate_test_target("test/widget_test.dart::case", "flutter")


def test_build_verify_commands_never_adds_arbitrary_ai_commands() -> None:
    profile = ProjectProfile(
        name="demo",
        root_path=".",
        platform=ProjectPlatform.PYTHON,
        commands=CommandConfig(test_command=("pytest", "-q"), lint_command=("ruff", "check", "src")),
    )
    cmds = build_verify_commands(profile, ["tests/test_ok.py", "echo hacked", "-q", "tests/../bad.py"])
    assert cmds == (
        ("pytest", "-q", "tests/test_ok.py"),
        ("pytest", "-q"),
        ("ruff", "check", "src"),
    )


def test_decode_utf8_strict_rejects_non_utf8_and_preserves_bom() -> None:
    bad = b"\x8a\x9a\x9e"  # CP1250
    assert decode_utf8_strict(bad, "a.py").is_fail
    ok_res = decode_utf8_strict(b"\xef\xbb\xbfprint('ok')\r\n", "a.py")
    assert ok_res.is_ok
    text, enc = ok_res.unwrap()
    assert enc == "utf-8-bom"
    assert not text.startswith("\ufeff")
    encoded = encode_with_single_bom("\ufeff" + text, enc)
    assert encoded.startswith(b"\xef\xbb\xbf")
    assert not encoded.startswith(b"\xef\xbb\xbf\xef\xbb\xbf")


def test_patch_planner_preserves_mixed_newlines_and_single_bom() -> None:
    original = "\ufeffa = 1\r\nb = 2\nc = 3\r\nd = 4\r\n"
    op = PatchOperation(
        action=PatchAction.REPLACE,
        rel_path="src/mod.py",
        search="b = 2\nc = 3",
        replace="b = 20\nc = 30",
    )
    res = plan_patch([op], {"src/mod.py": original})
    assert res.is_ok
    out = res.unwrap().files["src/mod.py"]
    assert out.startswith("\ufeff")
    assert out.count("\ufeff") == 1
    assert out == "\ufeffa = 1\r\nb = 20\r\nc = 30\r\nd = 4\r\n"


def test_patch_planner_rejects_conflicting_operations() -> None:
    ops = [
        PatchOperation(action=PatchAction.WRITE, rel_path="src/a.py", content="x = 1\n"),
        PatchOperation(action=PatchAction.REPLACE, rel_path="src/a.py", search="x = 1", replace="x = 2"),
    ]
    res = plan_patch(ops, {"src/a.py": "x = 0\n"})
    assert res.is_fail
    assert res.error_code == "CONFLICTING_OPERATIONS"


def test_cancel_token_stops_running_subprocess() -> None:
    token = CancelToken()
    token.cancel()
    res = run_command([sys.executable, "-c", "import time; time.sleep(5)"], timeout_sec=5, cancel_token=token)
    assert res.is_fail
    assert res.error_code == "COMMAND_CANCELLED"


def test_manifest_atomic_validation_and_rollback_conflict(tmp_path: Path) -> None:
    target = tmp_path / "a.py"
    old_bytes = b"x = 1\n"
    new_bytes = b"x = 2\n"
    target.write_bytes(new_bytes)
    manifest_path = tmp_path / "manifest.json"
    manifest = {
        "transaction_status": "in_progress",
        "files": {
            "a.py": {
                "existed_before": True,
                "operation": "replace",
                "pre_hash": sha256_bytes(old_bytes),
                "expected_post_hash": sha256_bytes(new_bytes),
                "encoding": "utf-8",
                "written": False,
                "deleted": False,
                "post_hash": None,
            }
        },
    }
    assert atomic_write_manifest(manifest_path, manifest).is_ok
    loaded = read_manifest_safe(manifest_path)
    assert loaded.is_ok
    # Pád medzi zápisom a aktualizáciou manifestu: súbor má expected_post_hash -> bezpečná obnova
    rb_res = check_rollback_conflicts(tmp_path, loaded.unwrap())
    assert rb_res.is_ok
    assert rb_res.unwrap() == ("a.py",)
    # Cudzia úprava -> ROLLBACK_CONFLICT
    target.write_bytes(b"x = 999\n")
    conflict_res = check_rollback_conflicts(tmp_path, loaded.unwrap())
    assert conflict_res.is_fail
    assert conflict_res.error_code == "ROLLBACK_CONFLICT"
