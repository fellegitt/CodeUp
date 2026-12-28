from __future__ import annotations
#FP: [V3|test:C] | Deterministické jednotkové testy perzistenčnej vrstvy src/repositories s tmp_path.

from pathlib import Path

from src.domain.enums import ImprovementCategory, PlatformType, QuestionType, WipStatus
from src.domain.models_patch import TestResult
from src.domain.enums import InstructionScope
from src.domain.models_project import BlacklistConfig, CommandConfig, ContextLimits, ProjectProfile
from src.domain.models_wip import (
    ImprovementProposal,
    Questionnaire,
    QuestionItem,
    QuestionOption,
    RoundStats,
    StoredQuestionAnswer,
    WipTask,
)
from src.repositories.app_state_repo import (
    AppState,
    AppStateRepository,
    deserialize_app_state,
    serialize_app_state,
)
from src.repositories.config_repo import ConfigRepository, StoredProjectConfig
from src.repositories.fs_atomic import atomic_write_text, delete_file_safe, read_json_object, read_text_safe
from src.repositories.map_repo import MapRepository, deserialize_map_cache, serialize_map_cache
from src.repositories.project_fs_repo import (
    ProjectFsRepository,
    UndoEntry,
    UndoSnapshot,
    deserialize_undo_snapshot,
    serialize_undo_snapshot,
)
from src.repositories.rules_repo import RulesRepository
from src.domain.enums import WipTaskStatus
from src.domain.models_wip import WipEngineState, WipEngineTask
from src.repositories.wip_repo import WipRepository, WipState, WipStateRepository


def test_fs_atomic_creates_dirs_and_handles_corrupted_json(tmp_path: Path) -> None:
    nested = tmp_path / "a" / "b" / "c" / "data.json"
    write_res = atomic_write_text(nested, "{neplatny json")
    assert write_res.is_ok
    assert read_text_safe(nested).unwrap() == "{neplatny json"
    json_res = read_json_object(nested)
    assert json_res.is_fail
    assert json_res.error_code == "JSON_ERROR"
    assert read_text_safe(tmp_path / "missing.txt").is_fail
    assert delete_file_safe(nested).unwrap() is True
    assert delete_file_safe(nested).unwrap() is False


def test_config_repo_roundtrip_and_corrupted_json(tmp_path: Path) -> None:
    repo = ConfigRepository(project_root=tmp_path)
    profile = ProjectProfile(
        name="Demo",
        root_path=str(tmp_path),
        platform=PlatformType.PYTHON,
        limits=ContextLimits(max_tokens_per_file=12000, max_files=8, command_timeout_sec=45),
        commands=CommandConfig(test_command=("pytest", "-q"), lint_command=("ruff", "check"), timeout_sec=45),
        show_tooltips=False,
    )
    cfg = StoredProjectConfig(profile=profile, show_tooltips=False)
    assert repo.save_config(cfg).is_ok
    loaded = repo.load_config()
    assert loaded.is_ok
    assert loaded.unwrap().profile == profile
    assert loaded.unwrap().show_tooltips is False

    atomic_write_text(repo.config_path, "{broken")
    bad_res = repo.load_config()
    assert bad_res.is_fail
    assert bad_res.error_code == "JSON_ERROR"

    atomic_write_text(repo.config_path, '{"name": "Demo", "root_path": "x", "show_tooltips": "nie"}')
    invalid_type = repo.load_config()
    assert invalid_type.is_fail
    assert invalid_type.error_code == "CONFIG_ERROR"


def test_rules_repo_default_fallback_and_save(tmp_path: Path) -> None:
    app_root = tmp_path / "app"
    project_root = tmp_path / "proj"
    default_file = app_root / "rules" / "default_coding_rules.md"
    atomic_write_text(default_file, "# Pravidla\n1. Cisty kod.\n")
    repo = RulesRepository(project_root=project_root, app_root=app_root)

    assert repo.load_rules().unwrap() == "# Pravidla\n1. Cisty kod.\n"
    assert repo.save_rules("# Vlastne\n1. Testy.\n").is_ok
    assert repo.load_rules().unwrap() == "# Vlastne\n1. Testy.\n"
    assert repo.reset_to_default().unwrap() == "# Pravidla\n1. Cisty kod.\n"
    assert repo.save_rules("   ").is_fail


def test_wip_repo_full_roundtrip_and_corrupted_json(tmp_path: Path) -> None:
    repo = WipRepository(project_root=tmp_path)
    state = WipState(
        tasks=(WipTask(task_id="t1", title="Uloha 1", status=WipStatus.IN_PROGRESS, files=("src/a.py",)),),
        round_stats=(
            RoundStats(
                round_number=1,
                prompt_tokens=100,
                response_tokens=50,
                wasted_files=("src/w.py",),
                done_count=2,
                failed_count=1,
                added_count=3,
                auto_tech_count=1,
                active_count=4,
            ),
        ),
        improvements=(ImprovementProposal(proposal_id="p1", title="Opt", description="Zrýchliť", category=ImprovementCategory.TECHNICAL),),
        questionnaire=Questionnaire(
            questionnaire_id="q1",
            title="Dotazník",
            questions=(
                QuestionItem(
                    question_id="item1",
                    prompt="Vybrať?",
                    question_type=QuestionType.SINGLE_CHOICE,
                    options=(QuestionOption(option_id="o1", label="Áno"),),
                ),
            ),
        ),
        answers=(StoredQuestionAnswer(question_id="item1", values=("o1",)),),
        last_verify=TestResult(command="pytest -q", passed=True, exit_code=0, duration_sec=1.2, stdout="ok"),
    )
    assert repo.save(state).is_ok
    loaded = repo.load()
    assert loaded.is_ok
    assert loaded.unwrap() == state

    atomic_write_text(repo.wip_path, "[1, 2, 3]")
    assert repo.load().is_fail
    atomic_write_text(repo.wip_path, '{"tasks": [{"task_id": "x", "title": "y", "status": "neznamy"}]}')
    bad_enum = repo.load()
    assert bad_enum.is_fail
    assert bad_enum.error_code == "WIP_ERROR"


def test_map_repo_operations(tmp_path: Path) -> None:
    repo = MapRepository(project_root=tmp_path)
    assert repo.save_map("root/\n src/\n").is_ok
    assert repo.load_map().unwrap() == "root/\n src/\n"
    assert repo.save_cache({"src/a.py": 123.5}).is_ok
    assert repo.load_cache().unwrap() == {"src/a.py": 123.5}

    atomic_write_text(tmp_path / ".codeup" / "map_cache.json", '{"src/a.py": "zle"}')
    assert repo.load_cache().is_fail


def test_project_fs_repo_prompt_cleanup_and_undo_cycle(tmp_path: Path) -> None:
    repo = ProjectFsRepository(project_root=tmp_path)
    assert repo.write_file("src/existing.py", "povodny = 1\n").is_ok
    assert repo.write_file("../escape.py", "nope").is_fail

    out_dir = tmp_path / ".codeup" / "out"
    atomic_write_text(out_dir / "prompt_01.txt", "stary 1")
    atomic_write_text(out_dir / "prompt_99.txt", "stary 99")
    pack_res = repo.write_prompt_pack(["cast 1", "cast 2", "cast 3"])
    assert pack_res.is_ok
    names = sorted(p.name for p in out_dir.glob("prompt_*.txt"))
    assert names == ["prompt_01.txt", "prompt_02.txt", "prompt_03.txt"]
    assert (out_dir / "prompt_02.txt").read_text(encoding="utf-8") == "cast 2"

    snap_res = repo.create_undo_snapshot(["src/existing.py", "src/created.py"])
    assert snap_res.is_ok
    assert repo.write_file("src/existing.py", "novy = 2\n").is_ok
    assert repo.write_file("src/created.py", "docasny = True\n").is_ok

    restore_res = repo.restore_undo_snapshot()
    assert restore_res.is_ok
    assert set(restore_res.unwrap()) == {"src/existing.py", "src/created.py"}
    assert (tmp_path / "src" / "existing.py").read_text(encoding="utf-8") == "povodny = 1\n"
    assert not (tmp_path / "src" / "created.py").exists()


def test_project_fs_repo_rotating_undo_history_and_symlink_containment(tmp_path: Path) -> None:
    repo = ProjectFsRepository(project_root=tmp_path)
    for idx in range(12):
        repo.write_file("src/counter.py", f"v = {idx}\n")
        assert repo.create_undo_snapshot(["src/counter.py"]).is_ok
    history_files = sorted((tmp_path / ".codeup" / "history").glob("undo_*.json"))
    assert len(history_files) == 10
    assert repo.write_file("src/counter.py", "v = 999\n").is_ok
    assert repo.restore_undo_snapshot().is_ok
    assert (tmp_path / "src" / "counter.py").read_text(encoding="utf-8") == "v = 11\n"
    assert repo.restore_undo_snapshot().is_ok
    assert (tmp_path / "src" / "counter.py").read_text(encoding="utf-8") == "v = 10\n"

    outside = tmp_path.parent / "outside_secret.txt"
    outside.write_text("tajne", encoding="utf-8")
    link_path = tmp_path / "src" / "escape_link.txt"
    try:
        link_path.symlink_to(outside)
    except OSError:
        return
    assert repo.read_file("src/escape_link.txt").error_code in {"INVALID_PATH", "SYMLINK_FORBIDDEN"}


def test_map_repo_full_entry_cache_and_wip_rejected_proposals(tmp_path: Path) -> None:
    map_repo = MapRepository(project_root=tmp_path)
    full_cache = {
        "src/a.py": {
            "rel_path": "src/a.py",
            "mtime_ns": 1000,
            "size_bytes": 42,
            "fp_header": "[V3|dom:C] | Popis",
            "symbols": ["class A"],
        }
    }
    assert map_repo.save_cache(full_cache).is_ok
    assert map_repo.load_cache().unwrap() == full_cache

    wip_repo = WipRepository(project_root=tmp_path)
    rejected = ImprovementProposal(
        proposal_id="rej-1",
        title="Zamietnutý",
        description="Neaplikovať",
        category=ImprovementCategory.UI_UX,
    )
    state = WipState(rejected_proposals=(rejected,))
    assert wip_repo.save(state).is_ok
    assert wip_repo.load().unwrap().rejected_proposals == (rejected,)


def test_app_state_repo_roundtrip_and_recent_projects(tmp_path: Path) -> None:
    state_file = tmp_path / "state" / "app_state.json"
    repo = AppStateRepository(state_path=state_file)
    initial = repo.load()
    assert initial.is_ok
    assert initial.unwrap().last_project_path == ""
    assert initial.unwrap().recent_projects == ()

    proj_a = tmp_path / "proj_a"
    proj_b = tmp_path / "proj_b"
    proj_a.mkdir()
    proj_b.mkdir()
    assert repo.record_project(proj_a).is_ok
    res_b = repo.record_project(proj_b)
    assert res_b.is_ok
    loaded = repo.load().unwrap()
    assert loaded.last_project_path == str(proj_b.resolve())
    assert loaded.recent_projects == (str(proj_b.resolve()), str(proj_a.resolve()))
    assert repo.list_recent_projects().unwrap() == (str(proj_b.resolve()), str(proj_a.resolve()))
    removed = repo.remove_recent_project(proj_b).unwrap()
    assert removed.recent_projects == (str(proj_a.resolve()),)
    assert removed.last_project_path == str(proj_a.resolve())


def test_config_blacklist_and_rules_instruction_scopes(tmp_path: Path) -> None:
    cfg_repo = ConfigRepository(project_root=tmp_path)
    profile = ProjectProfile(
        name="BlacklistDemo",
        root_path=str(tmp_path),
        blacklist=BlacklistConfig(files=("secret.py",), dirs=("vendor",), extensions=(".log", "ts")),
    )
    assert cfg_repo.save_profile(profile).is_ok
    loaded_profile = cfg_repo.load_profile().unwrap()
    assert loaded_profile.blacklist == profile.blacklist
    assert loaded_profile.blacklist.normalized_extensions() == (".log", ".ts")

    app_root = tmp_path / "app"
    global_dir = tmp_path / "global_rules"
    proj_root = tmp_path / "proj"
    atomic_write_text(app_root / "rules" / "default_coding_rules.md", "# Predvolené\n")
    rules_repo = RulesRepository(project_root=proj_root, app_root=app_root, global_dir=global_dir)

    assert rules_repo.save_global_coding_rules("# Globálne coding\n").is_ok
    assert rules_repo.save_global_design_rules("# Globálny dizajn\n").is_ok
    assert rules_repo.save_project_rules("# Projektové pravidlá\n").is_ok
    assert rules_repo.save_project_design_rules("# Projektový dizajn\n").is_ok

    bundle = rules_repo.load_instructions_bundle().unwrap()
    assert bundle.global_coding_rules == "# Globálne coding\n"
    assert bundle.global_design_rules == "# Globálny dizajn\n"
    assert bundle.project_rules == "# Projektové pravidlá\n"
    assert bundle.project_design_rules == "# Projektový dizajn\n"
    assert all(item.scope == InstructionScope.SYSTEM and item.read_only for item in bundle.system_instructions)
    assert any("VS Code ikonky" in item.content and "sivá" in item.content for item in bundle.system_instructions)


def test_explicit_repository_json_mappers() -> None:
    app_state = AppState(last_project_path="/tmp/p1", recent_projects=("/tmp/p1", "/tmp/p2"))
    assert deserialize_app_state(serialize_app_state(app_state)) == app_state

    cache_payload = {"src/a.py": 12.5}
    assert deserialize_map_cache(serialize_map_cache(cache_payload)) == cache_payload

    snap = UndoSnapshot(entries=(UndoEntry(rel_path="src/a.py", existed=True, original_content="x = 1\n"),))
    assert deserialize_undo_snapshot(serialize_undo_snapshot(snap)) == snap


def test_wip_state_repo_roundtrip_and_txt(tmp_path: Path) -> None:
    repo = WipStateRepository(project_root=tmp_path)
    state = WipEngineState(
        active_session="sess-1",
        current_round=2,
        tasks=(WipEngineTask(id="T1", title="Krok 1", status=WipTaskStatus.AWAITING_TEST),),
    )
    assert repo.save_state(state).is_ok
    assert repo.load_state().unwrap() == state
    assert repo.save_wip_txt("## SESSION\n- current_round: 2\n").is_ok
    assert "current_round: 2" in repo.load_wip_txt().unwrap()
