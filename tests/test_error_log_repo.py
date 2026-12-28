from __future__ import annotations
#FP: [V3|test:C] | Unit testy pre ErrorLogRepository, ingest faulthandler logu a GlobalConfig.paste_delay_ms.

from pathlib import Path
from types import SimpleNamespace

import pytest

from src.domain.constants import DEFAULT_PASTE_DELAY_MS
from src.domain.models_project import GlobalConfig
from src.domain.result import Result
from src.repositories.error_log_repo import ErrorLogRepository
from src.workflows.pack_workflow import PackWorkflow


def test_global_config_paste_delay_default_and_validation() -> None:
    cfg = GlobalConfig()
    assert cfg.paste_delay_ms == DEFAULT_PASTE_DELAY_MS == 4000
    custom = GlobalConfig(paste_delay_ms=2500)
    assert custom.paste_delay_ms == 2500
    with pytest.raises(ValueError, match="paste_delay_ms"):
        GlobalConfig(paste_delay_ms=-1)


def test_error_log_repo_record_dedup_and_remove(tmp_path: Path) -> None:
    repo = ErrorLogRepository(tmp_path)
    assert repo.load_entries().unwrap() == ()

    first = repo.record_error("sys.excepthook", "AttributeError", "chýba show_tooltips", "tb line 1")
    assert first.is_ok
    entry1 = first.unwrap()
    assert entry1.count == 1
    assert len(entry1.error_hash) == 16

    second = repo.record_error("sys.excepthook", "AttributeError", "chýba show_tooltips", "tb line 2")
    assert second.is_ok
    assert second.unwrap().count == 2
    assert second.unwrap().error_hash == entry1.error_hash

    other = repo.record_error("qt", "QtCriticalMsg", "neplatný pointer").unwrap()
    loaded = repo.load_entries().unwrap()
    assert len(loaded) == 2

    removed = repo.remove_by_hashes({entry1.error_hash})
    assert removed.is_ok and removed.unwrap() == 1
    remaining = repo.load_entries().unwrap()
    assert [item.error_hash for item in remaining] == [other.error_hash]

    assert repo.clear().unwrap() is True
    assert repo.load_entries().unwrap() == ()


def test_error_log_repo_ingest_faulthandler_dump(tmp_path: Path) -> None:
    repo = ErrorLogRepository(tmp_path)
    repo.crash_dump_path.parent.mkdir(parents=True, exist_ok=True)
    repo.crash_dump_path.write_text("Windows fatal exception: access violation\nline 2\n", encoding="utf-8")

    ingested = repo.ingest_faulthandler_dump()
    assert ingested.is_ok
    entry = ingested.unwrap()
    assert entry is not None
    assert entry.source == "faulthandler"
    assert entry.error_type == "FatalCrash"
    assert not repo.crash_dump_path.exists()
    assert len(repo.load_entries().unwrap()) == 1

    # Benígny Win32 COM SEH výpis 0x8001010d sa ignoruje a nezamoruje errors.json
    repo.crash_dump_path.write_text("Windows fatal exception: code 0x8001010d\nline 2\n", encoding="utf-8")
    ignored = repo.ingest_faulthandler_dump()
    assert ignored.is_ok and ignored.unwrap() is None
    assert not repo.crash_dump_path.exists()
    assert len(repo.load_entries().unwrap()) == 1


def test_error_log_repo_snapshot_and_clear_resolved_hashes(tmp_path: Path) -> None:
    repo = ErrorLogRepository(tmp_path)
    assert repo.snapshot_hashes() == ()
    assert repo.clear_resolved_hashes(("neexistuje",)) == ()

    e1 = repo.record_error("sys.excepthook", "ValueError", "prva chyba").unwrap()
    e2 = repo.record_error("qt_message_handler", "QtCriticalMsg", "druha chyba").unwrap()
    snap = repo.snapshot_hashes()
    assert snap == (e1.error_hash, e2.error_hash)

    e3 = repo.record_error("threading.excepthook", "RuntimeError", "nova chyba po snimke").unwrap()
    cleared = repo.clear_resolved_hashes(snap)
    assert cleared == (e1.error_hash, e2.error_hash)
    assert repo.clear_resolved_hashes(snap) == ()

    remaining = repo.load_entries().unwrap()
    assert [entry.error_hash for entry in remaining] == [e3.error_hash]


def test_pack_workflow_prioritizes_runtime_errors(tmp_path: Path) -> None:
    error_repo = ErrorLogRepository(tmp_path)
    err = error_repo.record_error("sys.excepthook", "AttributeError", "StoredProjectConfig nemá profile").unwrap()

    from src.domain.models_project import ProjectProfile

    written_texts: list[str] = []
    fake_profile = ProjectProfile(name="Demo", root_path=str(tmp_path))
    wf = PackWorkflow(
        config_repo=SimpleNamespace(load_config=lambda: Result.ok(SimpleNamespace(profile=fake_profile))),
        map_repo=SimpleNamespace(load_map=lambda: Result.ok("root/\n src/\n")),
        rules_repo=SimpleNamespace(),
        fs_repo=SimpleNamespace(
            list_screenshots=lambda: Result.ok(()),
            read_file=lambda _p: Result.fail("nenájdené", "NOT_FOUND"),
            write_prompt_pack=lambda parts: (written_texts.extend(parts) or Result.ok((tmp_path / "p1.txt",))),
            write_file=lambda _rel, content: (written_texts.append(content) or Result.ok(tmp_path / "prompt.txt")),
        ),
        project_root=tmp_path,
        error_log_repo=error_repo,
    )

    res = wf.pack_prompt("Bežná úloha", selected_files=())
    assert res.is_ok, res.error
    pack_res = res.unwrap()
    assert pack_res.is_repair is True
    combined = "\n".join(written_texts)
    assert "PRIORITNÁ OPRAVA RUNTIME CHÝB" in combined
    assert err.error_hash in combined
    assert "Bežná úloha" in combined
