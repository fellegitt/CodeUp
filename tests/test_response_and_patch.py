from __future__ import annotations
#FP: [V3|test:C] | Unit testy pre parser AI odpovedí a atomický in-memory plánovač patch operácií.

import hashlib
import json

from src.domain.enums import ImprovementCategory, PatchAction, QuestionType, WipStatus
from src.domain.models_patch import PatchOperation
from src.services.patch_planner import plan_patch, plan_patch_bytes
from src.services.response_parser import parse_ai_response


def _sample_payload() -> dict[str, object]:
    return {
        "edits": [
            {"action": "write", "rel_path": "src/a.py", "content": "x = 1\r\n"},
            {"action": "replace", "rel_path": "src/b.py", "search": "a = 1", "replace": "a = 2"},
            {"action": "delete", "rel_path": "src/old.py"},
        ],
        "wip_updates": [
            {
                "task_id": "t1",
                "title": "Úloha 1",
                "status": "in_progress",
                "files": ["src/a.py"],
                "priority": 2,
            }
        ],
        "test_targets": ["tests/test_a.py"],
        "need_files": ["src/c.py"],
        "improvements": [
            {
                "proposal_id": "p1",
                "title": "Zjednodušenie",
                "description": "Odstrániť duplicitu.",
                "category": "simplicity",
                "files": ["src/a.py"],
            }
        ],
        "questionnaire": {
            "questionnaire_id": "q1",
            "title": "Upresnenie",
            "questions": [
                {
                    "question_id": "q_single",
                    "prompt": "Vyber režim",
                    "question_type": "single_choice",
                    "options": [{"option_id": "o1", "label": "Režim A"}],
                },
                {
                    "question_id": "q_multi",
                    "prompt": "Vyber ciele",
                    "question_type": "multiple_choice",
                    "options": [
                        {"option_id": "m1", "label": "Cieľ 1"},
                        {"option_id": "m2", "label": "Cieľ 2"},
                    ],
                },
                {
                    "question_id": "q_yn",
                    "prompt": "Pokračovať?",
                    "question_type": "yes_no",
                },
            ],
        },
        "overview_tldr": "Krátky súhrn.",
    }


def test_parse_valid_full_response() -> None:
    raw = json.dumps(_sample_payload(), ensure_ascii=False)
    res = parse_ai_response(raw)
    assert res.is_ok
    parsed = res.unwrap()
    assert len(parsed.edits) == 3
    assert parsed.edits[0].content == "x = 1\n"
    assert parsed.edits[1].action == PatchAction.REPLACE
    assert parsed.edits[2].action == PatchAction.DELETE
    assert parsed.wip_updates[0].status == WipStatus.IN_PROGRESS
    assert parsed.test_targets == ("tests/test_a.py",)
    assert parsed.need_files == ("src/c.py",)
    assert parsed.improvements[0].category == ImprovementCategory.SIMPLICITY
    assert parsed.questionnaire is not None
    assert len(parsed.questionnaire.questions) == 3
    assert parsed.questionnaire.questions[2].question_type == QuestionType.YES_NO
    assert parsed.overview_tldr == "Krátky súhrn."


def test_parse_fenced_three_and_four_backticks() -> None:
    payload = _sample_payload()
    payload["overview_tldr"] = "Ukážka:\n```python\nprint(1)\n```"
    body = json.dumps(payload, ensure_ascii=False)

    res_three = parse_ai_response(f"Úvod\n```json\n{json.dumps({'edits': []})}\n```\nKoniec")
    assert res_three.is_ok
    assert res_three.unwrap().edits == ()

    res_four = parse_ai_response(f"Úvod\n````json\n{body}\n````\nZáver")
    assert res_four.is_ok
    assert "```python" in (res_four.unwrap().overview_tldr or "")


def test_parse_corrupted_or_missing_json() -> None:
    assert parse_ai_response("").error_code == "EMPTY_RESPONSE"
    assert parse_ai_response("toto nie je json").error_code == "INVALID_JSON"
    assert parse_ai_response("{broken json").error_code == "INVALID_JSON"
    assert parse_ai_response('{"overview_tldr": "chýbajú edits"}').error_code == "MISSING_FIELD"


def test_parse_invalid_improvement_category() -> None:
    payload = _sample_payload()
    payload["improvements"] = [
        {
            "proposal_id": "p1",
            "title": "Návrh",
            "description": "Popis",
            "category": "performance",
        }
    ]
    res = parse_ai_response(json.dumps(payload))
    assert res.is_fail
    assert res.error_code == "INVALID_CATEGORY"


def test_parse_invalid_questionnaire_type_and_empty_options() -> None:
    payload = _sample_payload()
    payload["questionnaire"] = {
        "questionnaire_id": "q1",
        "title": "Dotazník",
        "questions": [
            {
                "question_id": "q1",
                "prompt": "Otázka",
                "question_type": "free_text",
            }
        ],
    }
    res_type = parse_ai_response(json.dumps(payload))
    assert res_type.is_fail
    assert res_type.error_code == "INVALID_QUESTION_TYPE"

    payload["questionnaire"] = {
        "questionnaire_id": "q1",
        "title": "Dotazník",
        "questions": [
            {
                "question_id": "q1",
                "prompt": "Otázka",
                "question_type": "single_choice",
                "options": [],
            }
        ],
    }
    res_opts = parse_ai_response(json.dumps(payload))
    assert res_opts.is_fail
    assert res_opts.error_code == "EMPTY_QUESTION_OPTIONS"


def test_parse_rejects_path_traversal() -> None:
    for bad_path in ("../secret.py", "/etc/passwd", "C:\\Windows\\a.py", "src/a\x00.py"):
        payload = {"edits": [{"action": "delete", "rel_path": bad_path}]}
        res = parse_ai_response(json.dumps(payload))
        assert res.is_fail
        assert res.error_code == "INVALID_PATH"

    need_res = parse_ai_response(json.dumps({"edits": [], "need_files": ["../outside.py"]}))
    assert need_res.is_fail
    assert need_res.error_code == "INVALID_PATH"


def test_patch_planner_applies_operations_with_crlf_normalization() -> None:
    snapshot = {
        "src/keep.py": "line1\r\nline2\r\n",
        "src/remove.py": "old",
    }
    ops = (
        PatchOperation(action=PatchAction.REPLACE, rel_path="src/keep.py", search="line1\r\nline2", replace="a\nb"),
        PatchOperation(action=PatchAction.WRITE, rel_path="src/new.py", content="hello\r\nworld\r"),
        PatchOperation(action=PatchAction.DELETE, rel_path="src/remove.py"),
    )
    res = plan_patch(ops, snapshot)
    assert res.is_ok
    plan = res.unwrap()
    assert plan.files["src/keep.py"] == "a\r\nb\r\n"
    assert plan.files["src/new.py"] == "hello\nworld\n"
    assert "src/remove.py" not in plan.files
    assert plan.created_files == ("src/new.py",)
    assert plan.modified_files == ("src/keep.py",)
    assert plan.deleted_files == ("src/remove.py",)
    assert snapshot["src/keep.py"] == "line1\r\nline2\r\n"


def test_patch_planner_atomicity_on_errors() -> None:
    snapshot = {"src/app.py": "x = 1\nx = 1\n"}

    missing = plan_patch(
        (
            PatchOperation(action=PatchAction.WRITE, rel_path="src/new.py", content="ok"),
            PatchOperation(action=PatchAction.REPLACE, rel_path="src/app.py", search="missing", replace="y"),
        ),
        snapshot,
    )
    assert missing.is_fail
    assert missing.error_code == "SEARCH_NOT_FOUND"

    duplicate = plan_patch(
        (PatchOperation(action=PatchAction.REPLACE, rel_path="src/app.py", search="x = 1", replace="x = 2"),),
        snapshot,
    )
    assert duplicate.is_fail
    assert duplicate.error_code == "AMBIGUOUS_SEARCH"

    delete_missing = plan_patch(
        (
            PatchOperation(action=PatchAction.WRITE, rel_path="src/tmp.py", content="1"),
            PatchOperation(action=PatchAction.DELETE, rel_path="src/nonexistent.py"),
        ),
        snapshot,
    )
    assert delete_missing.is_fail
    assert delete_missing.error_code == "DELETE_MISSING_FILE"
    assert set(snapshot.keys()) == {"src/app.py"}


def test_patch_planner_difflib_search_not_found_diagnostic() -> None:
    snapshot = {
        "src/service.py": "alpha = 1\nbeta_value = 2\ngamma = 3\n",
        "src/empty.py": "",
    }
    res = plan_patch(
        (
            PatchOperation(
                action=PatchAction.REPLACE,
                rel_path="src/service.py",
                search="beta_valu = 2",
                replace="beta_value = 20",
            ),
        ),
        snapshot,
    )
    assert res.is_fail
    assert res.error_code == "SEARCH_NOT_FOUND"
    error_msg = res.error or ""
    assert "src/service.py" in error_msg
    assert "riadky 2-2" in error_msg
    assert "%" in error_msg
    assert "beta_value = 2" in error_msg

    empty_res = plan_patch(
        (
            PatchOperation(
                action=PatchAction.REPLACE,
                rel_path="src/empty.py",
                search="missing",
                replace="new",
            ),
        ),
        snapshot,
    )
    assert empty_res.is_fail
    assert empty_res.error_code == "SEARCH_NOT_FOUND"
    assert "src/empty.py" in (empty_res.error or "")


def test_patch_planner_expected_post_hashes() -> None:
    snapshot = {
        "src/mod.py": "val = 1\n",
        "src/bom.py": "\ufeffa = 1\r\n",
        "src/old.py": "obsolete\n",
    }
    ops = (
        PatchOperation(action=PatchAction.REPLACE, rel_path="src/mod.py", search="val = 1", replace="val = 2"),
        PatchOperation(action=PatchAction.REPLACE, rel_path="src/bom.py", search="a = 1", replace="a = 2"),
        PatchOperation(action=PatchAction.WRITE, rel_path="src/new.py", content="ok = True\n"),
        PatchOperation(action=PatchAction.DELETE, rel_path="src/old.py"),
    )
    res = plan_patch(ops, snapshot)
    assert res.is_ok
    plan = res.unwrap()

    expected_mod = hashlib.sha256("val = 2\n".encode("utf-8")).hexdigest()
    expected_bom = hashlib.sha256(b"\xef\xbb\xbfa = 2\r\n").hexdigest()
    expected_new = hashlib.sha256("ok = True\n".encode("utf-8")).hexdigest()

    assert plan.expected_post_hashes["src/mod.py"] == expected_mod
    assert plan.expected_post_hashes["src/bom.py"] == expected_bom
    assert plan.expected_post_hashes["src/new.py"] == expected_new
    assert plan.expected_post_hashes["src/old.py"] is None
    assert plan.files["src/bom.py"].startswith("\ufeff")
    assert not plan.files["src/bom.py"].startswith("\ufeff\ufeff")


def test_plan_patch_bytes_utf8_bom_and_invalid_encoding() -> None:
    raw_snapshot = {
        "src/utf8.py": "x = 1\r\n".encode("utf-8"),
        "src/bom.py": b"\xef\xbb\xbfname = 'a'\r\n",
    }
    ops = (
        PatchOperation(action=PatchAction.REPLACE, rel_path="src/utf8.py", search="x = 1", replace="x = 2"),
        PatchOperation(action=PatchAction.REPLACE, rel_path="src/bom.py", search="name = 'a'", replace="name = 'b'"),
    )
    res = plan_patch_bytes(ops, raw_snapshot)
    assert res.is_ok
    plan = res.unwrap()
    assert plan.files["src/utf8.py"] == "x = 2\r\n"
    assert plan.files["src/bom.py"] == "\ufeffname = 'b'\r\n"
    assert plan.expected_post_hashes["src/utf8.py"] == hashlib.sha256(b"x = 2\r\n").hexdigest()
    assert plan.expected_post_hashes["src/bom.py"] == hashlib.sha256(b"\xef\xbb\xbfname = 'b'\r\n").hexdigest()

    invalid_res = plan_patch_bytes(
        (PatchOperation(action=PatchAction.REPLACE, rel_path="src/bad.py", search="a", replace="b"),),
        {"src/bad.py": b"\xff\xfe\x00invalid"},
    )
    assert invalid_res.is_fail
    assert invalid_res.error_code == "INVALID_ENCODING"
