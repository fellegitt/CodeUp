from __future__ import annotations
#FP: [V3|test:C] | Unit testy pre bez-JSON blokový parser, JSON deltu a rozšírený patch_planner (Krok 4).

import os
from pathlib import Path

import pytest

from src.domain.enums import DeltaQuestionType, IdeaCategory, PatchAction
from src.domain.models_patch import PatchOperation
from src.repositories.fs_atomic import (
    atomic_write_manifest,
    check_rollback_conflicts,
    read_manifest_safe,
    sha256_bytes,
)
from src.gui.components.clipboard_io import clean_clipboard_response_text
from src.services.block_parser import parse_block_response
from src.services.patch_planner import decode_utf8_strict, encode_with_single_bom, plan_patch, plan_patch_bytes


def _make_response(body: str, delta_json: str, *, fenced: bool = True) -> str:
    core = f"{body.rstrip()}\n\n#!!#\n{delta_json.strip()}\n"
    if not fenced:
        return core
    return f"~~~~text\n{core}~~~~\n"


def test_parse_replace_write_delete_and_delta_defaults() -> None:
    body = (
        "#@@ HEADER session=abc123 round=3 mode=WORK\n\n"
        "#@@ REPLACE src/a.py\n"
        "#@@ SEARCH\nold_call()\n#@@ WITH\nnew_call()\n#@@ END\n\n"
        "#@@ WRITE src/new.py\nVALUE = 42\n#@@ END\n\n"
        "#@@ DELETE src/old.py\n"
    )
    delta = '{"session": "abc123", "round": 3, "summary": "Testovacie zmeny."}'
    res = parse_block_response(_make_response(body, delta), expected_session="abc123", expected_round=3)
    assert res.is_ok, res.error
    parsed = res.unwrap()
    assert parsed.header.session == "abc123"
    assert parsed.header.round == 3
    assert len(parsed.operations) == 3
    assert [op.action for op in parsed.operations] == [PatchAction.REPLACE, PatchAction.WRITE, PatchAction.DELETE]
    assert parsed.delta.tasks == ()
    assert parsed.delta.ideas == ()
    assert parsed.delta.tests == ()


def test_delimiter_token_in_write_and_replace() -> None:
    body = (
        "#@@ HEADER session=s1 round=1 mode=WORK\n\n"
        "#@@ WRITE tests/sample.py ::X1\n"
        'SAMPLE = "#@@ END\\n#!!#"\n'
        "#@@ END ::X1\n\n"
        "#@@ REPLACE src/b.py ::X1\n"
        "#@@ SEARCH ::X1\n"
        'MARKER = "#@@ WITH"\n'
        "#@@ WITH ::X1\n"
        'MARKER = "#@@ END"\n'
        "#@@ END ::X1\n"
    )
    delta = '{"session": "s1", "round": 1, "summary": "Delimiter test."}'
    res = parse_block_response(_make_response(body, delta))
    assert res.is_ok, res.error
    ops = res.unwrap().operations
    assert len(ops) == 2
    assert "#!!#" in ops[0].content
    assert "#@@ WITH" in ops[1].search
    assert "#@@ END" in ops[1].replace


def test_outer_fence_strips_only_first_and_last_lines() -> None:
    body = (
        "#@@ HEADER session=s1 round=2 mode=WORK\n"
        "#@@ WRITE docs/note.md\n"
        "~~~~\nvnútorný riadok\n~~~~\n"
        "#@@ END\n"
    )
    delta = '{"session": "s1", "round": 2, "summary": "Vnútorný ~~~~ zachovaný."}'
    res = parse_block_response(_make_response(body, delta, fenced=True))
    assert res.is_ok, res.error
    assert "~~~~\nvnútorný riadok\n~~~~" in res.unwrap().operations[0].content


@pytest.mark.parametrize(
    "raw",
    [
        "~~~~text\n#@@ HEADER session=s1 round=1 mode=WORK\n#!!#\n{}",
        "#@@ HEADER session=s1 round=1 mode=WORK\n#@@ WRITE a.py\nx=1\n",
        "#@@ HEADER session=s1 round=1 mode=WORK\n#@@ WRITE a.py\nx=1\n#@@ END\n",
        "#@@ HEADER session=s1 round=1 mode=WORK\n#@@ REPLACE a.py\n#@@ SEARCH\nx=1\n#@@ WITH\nx=2\n#!!#\n{}",
        "#@@ HEADER session=s1 round=1 mode=WORK\n#!!#\n{\"session\": \"s1\"",
    ],
)
def test_truncated_response_detected(raw: str) -> None:
    res = parse_block_response(raw)
    assert res.is_fail
    assert res.error_code == "TRUNCATED_RESPONSE"


def test_session_round_mismatch_and_duplicate_round() -> None:
    body = "#@@ HEADER session=s1 round=4 mode=WORK\n"
    delta = '{"session": "s1", "round": 4, "summary": "Kontrola."}'
    text = _make_response(body, delta)
    assert parse_block_response(text, expected_session="other").error_code == "SESSION_MISMATCH"
    assert parse_block_response(text, expected_round=5).error_code == "ROUND_MISMATCH"
    assert parse_block_response(text, applied_rounds=(4,)).error_code == "DUPLICATE_ROUND"


def test_delta_questions_and_ideas_validation() -> None:
    body = "#@@ HEADER session=s1 round=1 mode=WORK\n"
    valid_delta = (
        '{"session":"s1","round":1,"summary":"OK",'
        '"questions":[{"id":"q1","question":"Vyber?","type":"single","options":["A","B"]},'
        '{"id":"q2","question":"Viac?","type":"multiple","options":["X","Y"]},'
        '{"id":"q3","question":"Pokračovať?","type":"yes_no"}],'
        '"ideas":[{"category":"ZJEDNODUSENIE","title":"Idea 1"},'
        '{"category":"STABILITA","title":"Idea 2"}]}'
    )
    res = parse_block_response(_make_response(body, valid_delta))
    assert res.is_ok, res.error
    parsed = res.unwrap().delta
    assert [q.question_type for q in parsed.questions] == [
        DeltaQuestionType.SINGLE,
        DeltaQuestionType.MULTIPLE,
        DeltaQuestionType.YES_NO,
    ]
    assert [i.category for i in parsed.ideas] == [IdeaCategory.ZJEDNODUSENIE, IdeaCategory.STABILITA]

    too_many = (
        '{"session":"s1","round":1,"summary":"OK","ideas":['
        '{"category":"UX","title":"1"},{"category":"INE","title":"2"},{"category":"STABILITA","title":"3"}]}'
    )
    assert parse_block_response(_make_response(body, too_many)).error_code == "TOO_MANY_IDEAS"


def test_patch_planner_write_new_overwrite_delete_and_conflicts() -> None:
    snap = {"src/a.py": "x = 1\n", "src/del.py": "pass\n"}
    ops = [
        PatchOperation(action=PatchAction.WRITE, rel_path="src/new.py", content="y = 2\n"),
        PatchOperation(action=PatchAction.WRITE, rel_path="src/a.py", content="x = 10\n"),
        PatchOperation(action=PatchAction.DELETE, rel_path="src/del.py"),
    ]
    res = plan_patch(ops, snap)
    assert res.is_ok, res.error
    planned = res.unwrap()
    assert planned.created_files == ("src/new.py",)
    assert planned.modified_files == ("src/a.py",)
    assert planned.deleted_files == ("src/del.py",)
    assert planned.expected_post_hashes["src/del.py"] is None
    assert planned.expected_post_hashes["src/new.py"] == sha256_bytes(b"y = 2\n")

    missing_del = plan_patch([PatchOperation(action=PatchAction.DELETE, rel_path="src/missing.py")], snap)
    assert missing_del.is_fail and missing_del.error_code == "DELETE_MISSING_FILE"

    conflict = plan_patch([
        PatchOperation(action=PatchAction.WRITE, rel_path="src/a.py", content="x = 2\n"),
        PatchOperation(action=PatchAction.REPLACE, rel_path="src/a.py", search="x = 1\n", replace="x = 3\n"),
    ], snap)
    assert conflict.is_fail and conflict.error_code == "CONFLICTING_OPERATIONS"


def test_patch_planner_encoding_bom_and_mixed_newlines() -> None:
    cp1250 = "žščťžýáíé".encode("cp1250")
    assert decode_utf8_strict(cp1250, "src/bad.py").error_code == "INVALID_ENCODING"
    assert plan_patch_bytes([], {"src/bad.py": cp1250}).error_code == "INVALID_ENCODING"

    raw_bom_mixed = b"\xef\xbb\xbfa = 1\r\nb = 2\r\nc = 3\n"
    res = plan_patch_bytes(
        [PatchOperation(action=PatchAction.REPLACE, rel_path="src/m.py", search="b = 2\n", replace="b = 20\n")],
        {"src/m.py": raw_bom_mixed},
    )
    assert res.is_ok, res.error
    out = res.unwrap().files["src/m.py"]
    assert out.startswith("\ufeff")
    assert not out.startswith("\ufeff\ufeff")
    assert out == "\ufeffa = 1\r\nb = 20\r\nc = 3\n"
    encoded = encode_with_single_bom(out, "utf-8-bom")
    assert encoded.startswith(b"\xef\xbb\xbf") and not encoded.startswith(b"\xef\xbb\xbf\xef\xbb\xbf")


def test_exact_search_rstrip_fallback_ambiguous_and_difflib() -> None:
    content = "a = 1  \nb = 2\n"
    fallback = plan_patch(
        [PatchOperation(action=PatchAction.REPLACE, rel_path="src/x.py", search="a = 1\n", replace="a = 9\n")],
        {"src/x.py": content},
    )
    assert fallback.is_ok, fallback.error
    assert fallback.unwrap().files["src/x.py"] == "a = 9\nb = 2\n"

    exact_distinguish = plan_patch(
        [PatchOperation(action=PatchAction.REPLACE, rel_path="src/x.py", search="val = 1  \n", replace="val = 9\n")],
        {"src/x.py": "val = 1\nval = 1  \n"},
    )
    assert exact_distinguish.is_ok, exact_distinguish.error
    assert exact_distinguish.unwrap().files["src/x.py"] == "val = 1\nval = 9\n"

    ambig = plan_patch(
        [PatchOperation(action=PatchAction.REPLACE, rel_path="src/x.py", search="x = 1\n", replace="x = 2\n")],
        {"src/x.py": "x = 1\nx = 1\n"},
    )
    assert ambig.error_code == "AMBIGUOUS_SEARCH"

    miss = plan_patch(
        [PatchOperation(action=PatchAction.REPLACE, rel_path="src/x.py", search="alpha_beta_gamma = 1\n", replace="z = 1\n")],
        {"src/x.py": "alpha_beta_gammo = 1\nother = 2\n"},
    )
    assert miss.is_fail and miss.error_code == "SEARCH_NOT_FOUND"
    err = miss.error or ""
    assert "src/x.py" in err and "riadky 1-1" in err and "%" in err


def test_ast_check_all_or_nothing_and_protected_paths() -> None:
    bad_ast = plan_patch(
        [
            PatchOperation(action=PatchAction.WRITE, rel_path="src/ok.py", content="ok = 1\n"),
            PatchOperation(action=PatchAction.WRITE, rel_path="src/broken.py", content="def broken(:\n"),
        ],
        {},
    )
    assert bad_ast.is_fail and bad_ast.error_code == "SYNTAX_ERROR"

    for bad_path in (".git/config", ".codeup/wip.json", ".venv/lib.py", "../outside.py", "/abs/path.py"):
        res = plan_patch([PatchOperation(action=PatchAction.WRITE, rel_path=bad_path, content="x = 1\n")], {})
        assert res.is_fail and res.error_code == "INVALID_PATH", bad_path


def test_symlink_file_and_parent_rejected(tmp_path: Path) -> None:
    real_dir = tmp_path / "real_dir"
    real_dir.mkdir()
    real_file = real_dir / "target.py"
    real_file.write_text("x = 1\n", encoding="utf-8")
    link_file = tmp_path / "link.py"
    link_dir = tmp_path / "link_dir"
    try:
        os.symlink(real_file, link_file)
        os.symlink(real_dir, link_dir)
    except OSError:
        pytest.skip("OS nepovoľuje vytváranie symlinkov bez oprávnení.")

    r_file = plan_patch(
        [PatchOperation(action=PatchAction.WRITE, rel_path="link.py", content="x = 2\n")],
        {"link.py": "x = 1\n"},
        project_root=tmp_path,
    )
    assert r_file.error_code == "INVALID_PATH"

    r_dir = plan_patch(
        [PatchOperation(action=PatchAction.WRITE, rel_path="link_dir/target.py", content="x = 2\n")],
        {"link_dir/target.py": "x = 1\n"},
        project_root=tmp_path,
    )
    assert r_dir.error_code == "INVALID_PATH"


def test_crash_recovery_written_false_and_corrupted_manifest(tmp_path: Path) -> None:
    target = tmp_path / "src" / "a.py"
    target.parent.mkdir(parents=True)
    pre_bytes = b"old = 1\n"
    post_bytes = b"new = 2\n"
    target.write_bytes(post_bytes)

    manifest = {
        "transaction_status": "in_progress",
        "files": {
            "src/a.py": {
                "existed_before": True,
                "operation": "replace",
                "pre_hash": sha256_bytes(pre_bytes),
                "expected_post_hash": sha256_bytes(post_bytes),
                "encoding": "utf-8",
                "written": False,
                "deleted": False,
                "post_hash": None,
            }
        },
    }
    manifest_path = tmp_path / "manifest.json"
    assert atomic_write_manifest(manifest_path, manifest).is_ok
    restore_res = check_rollback_conflicts(tmp_path, manifest)
    assert restore_res.is_ok and restore_res.unwrap() == ("src/a.py",)

    target.write_bytes(b"external = 999\n")
    conflict_res = check_rollback_conflicts(tmp_path, manifest)
    assert conflict_res.is_fail and conflict_res.error_code == "ROLLBACK_CONFLICT"

    manifest_path.write_text("{broken json", encoding="utf-8")
    assert read_manifest_safe(manifest_path).is_fail


def test_outer_fence_with_surrounding_prose_and_inner_fence() -> None:
    raw = (
        "Sprievodný text pred blokom.\n\n"
        "~~~~text\n"
        "#@@ HEADER session=s1 round=2 mode=WORK\n"
        "#@@ WRITE docs/note.md\n"
        "~~~~\n"
        "vnútorný riadok\n"
        "~~~~\n"
        "#@@ END\n\n"
        "#!!#\n"
        '{"session": "s1", "round": 2, "summary": "OK"}\n'
        "~~~~\n\n"
        "Záverečná poznámka za blokom.\n"
    )
    res = parse_block_response(raw)
    assert res.is_ok, res.error
    assert "~~~~\nvnútorný riadok\n~~~~" in res.unwrap().operations[0].content


def test_outer_fence_with_prose_and_missing_closing_fence_is_truncated() -> None:
    raw = (
        "Úvodný text pred blokom.\n"
        "~~~~text\n"
        "#@@ HEADER session=s1 round=1 mode=WORK\n"
        "#!!#\n"
        '{"session": "s1", "round": 1, "summary": "Neuzavretý blok"}\n'
    )
    res = parse_block_response(raw)
    assert res.is_fail
    assert res.error_code == "TRUNCATED_RESPONSE"


def test_rejects_operation_before_header_and_duplicate_header() -> None:
    delta = '{"session": "s1", "round": 1, "summary": "Test."}'
    before_header = (
        "#@@ DELETE src/old.py\n"
        "#@@ HEADER session=s1 round=1 mode=WORK\n"
    )
    res_before = parse_block_response(_make_response(before_header, delta))
    assert res_before.is_fail
    assert res_before.error_code == "INVALID_HEADER"

    duplicate_header = (
        "#@@ HEADER session=s1 round=1 mode=WORK\n"
        "#@@ HEADER session=s1 round=1 mode=WORK\n"
    )
    res_dup = parse_block_response(_make_response(duplicate_header, delta))
    assert res_dup.is_fail
    assert res_dup.error_code == "INVALID_HEADER"


@pytest.mark.parametrize("qtype", ["single", "multiple"])
@pytest.mark.parametrize("options_json", ["[]", '["   "]'])
def test_rejects_empty_options_for_choice_questions(qtype: str, options_json: str) -> None:
    body = "#@@ HEADER session=s1 round=1 mode=WORK\n"
    delta = (
        '{"session":"s1","round":1,"summary":"OK",'
        f'"questions":[{{"id":"q1","question":"Vyber?","type":"{qtype}","options":{options_json}}}]}}'
    )
    res = parse_block_response(_make_response(body, delta))
    assert res.is_fail
    assert res.error_code == "INVALID_DELTA"


def test_parse_ignores_stray_backtick_fences_outside_blocks() -> None:
    raw = (
        "~~~~text\n"
        "```python\n"
        "#@@ HEADER session=s1 round=1 mode=WORK\n"
        "```\n"
        "#@@ WRITE docs/snippet.md\n"
        "```python\n"
        "print('vnútri')\n"
        "```\n"
        "#@@ END\n"
        "```\n"
        "#!!#\n"
        "```json\n"
        '{"session": "s1", "round": 1, "summary": "OK"}\n'
        "```\n"
        "~~~~\n"
    )
    res = parse_block_response(raw)
    assert res.is_ok, res.error
    content = res.unwrap().operations[0].content
    assert "```python\nprint('vnútri')\n```" in content


def test_clean_clipboard_response_text_preserves_inner_fences() -> None:
    raw = (
        "```text\n"
        "#@@ HEADER session=s1 round=1 mode=WORK\n"
        "#@@ WRITE docs/a.md\n"
        "```python\n"
        "x = 1\n"
        "```\n"
        "#@@ END\n"
        "```\n"
        "#!!#\n"
        '{"session": "s1", "round": 1, "summary": "OK"}\n'
        "```\n"
    )
    cleaned = clean_clipboard_response_text(raw)
    assert not cleaned.startswith("```")
    assert "```python\nx = 1\n```" in cleaned
    parsed = parse_block_response(cleaned)
    assert parsed.is_ok, parsed.error


@pytest.mark.parametrize(
    "header_line,expected_mode",
    [
        ("#@@ HEADER", "WORK"),
        ("#@@ HEADER mode=REPAIR", "REPAIR"),
        ("#@@ HEADER session=s1", "WORK"),
        ("#@@ HEADER round=2", "WORK"),
        ('#@@ HEADER session="s1" round=\'2\' mode="WORK"', "WORK"),
        ("#@@ HEADER session = s1, round = 2, mode = WORK", "WORK"),
        ("#@@ HEADER session: s1 round: 2", "WORK"),
    ],
)
def test_parse_header_tolerant_missing_or_formatted_attributes(header_line: str, expected_mode: str) -> None:
    body = f"{header_line}\n#@@ WRITE src/a.py\nx = 1\n#@@ END\n"
    delta = '{"session": "s1", "round": 2, "summary": "Tolerantná hlavička."}'
    res = parse_block_response(_make_response(body, delta), expected_session="s1", expected_round=2)
    assert res.is_ok, res.error
    parsed = res.unwrap()
    assert parsed.header.session == "s1"
    assert parsed.header.round == 2
    assert parsed.header.mode == expected_mode


@pytest.mark.parametrize("bad_round", ["-1", "abc"])
def test_parse_header_rejects_invalid_round(bad_round: str) -> None:
    body = f"#@@ HEADER session=s1 round={bad_round} mode=WORK\n"
    delta = '{"session": "s1", "round": 1, "summary": "Neplatný round."}'
    res = parse_block_response(_make_response(body, delta))
    assert res.is_fail
    assert res.error_code == "INVALID_HEADER"
