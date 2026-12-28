from __future__ import annotations
#FP: [V3|test:C] | Unit testy pre project_runner (statická a headless kontrola importov, detekcia crashov a fix prompt).

from pathlib import Path

from src.services.project_runner import (
    build_project_error_fix_prompt,
    detect_runtime_error,
    run_dynamic_import_check,
    run_static_import_check,
)


def test_static_import_check_detects_missing_and_syntax_errors(tmp_path: Path) -> None:
    missing_main = run_static_import_check(tmp_path)
    assert missing_main.passed is False
    assert "src/main.py" in missing_main.affected_files

    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "__init__.py").write_text("", encoding="utf-8")
    (src_dir / "main.py").write_text("from src.missing_mod import x\n", encoding="utf-8")
    broken = run_static_import_check(tmp_path)
    assert broken.passed is False
    assert "MISSING_IMPORT" in broken.error_output

    (src_dir / "helper.py").write_text("def ok() -> int:\n    return 1\n", encoding="utf-8")
    (src_dir / "main.py").write_text("from src.helper import ok\n", encoding="utf-8")
    assert run_static_import_check(tmp_path).passed is True

    (src_dir / "bad.py").write_text("def broken(:\n", encoding="utf-8")
    syntax = run_static_import_check(tmp_path)
    assert syntax.passed is False
    assert "SYNTAX" in syntax.error_output


def test_dynamic_import_check_and_error_detection(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "__init__.py").write_text("", encoding="utf-8")
    (src_dir / "main.py").write_text("VALUE = 42\n", encoding="utf-8")
    ok_res = run_dynamic_import_check(tmp_path)
    assert ok_res.passed is True

    (src_dir / "main.py").write_text("raise RuntimeError('boom_import')\n", encoding="utf-8")
    fail_res = run_dynamic_import_check(tmp_path)
    assert fail_res.passed is False
    assert "boom_import" in fail_res.error_output

    assert detect_runtime_error("Windows fatal exception: code 0x8001010d", 0) == (False, "")
    assert detect_runtime_error("Windows fatal exception: access violation", 0)[0] is True
    assert detect_runtime_error("ASSERT failure in QWidget", 0) == (True, "QtAssertFailure")
    assert detect_runtime_error("clean output", 1) == (True, "ExitCode(1)")

    prompt = build_project_error_fix_prompt("dynamic_import", "RuntimeError: boom", ("src/main.py",))
    assert "dynamic_import" in prompt
    assert "src/main.py" in prompt
    assert "RuntimeError: boom" in prompt
