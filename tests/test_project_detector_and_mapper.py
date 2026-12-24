from __future__ import annotations
#FP: [V3|test:C] | Deterministické unit testy pre project_detector, project_mapper a overview_generator.

import os
from pathlib import Path

from src.domain.enums import PlatformType
from src.domain.models_project import BlacklistConfig, CommandConfig
from src.services.overview_generator import extract_existing_tldr, generate_overview_markdown
from src.services.project_detector import detect_project, has_codeup_workspace
import subprocess
from types import SimpleNamespace
import pytest
from src.services.project_mapper import deserialize_cache, list_git_modified_files, scan_project_map, serialize_cache


def _create_python_project(root: Path) -> None:
    (root / "src").mkdir(parents=True)
    (root / "pyproject.toml").write_text(
        '[project]\nname = "demo"\ndependencies = ["pydantic>=2.0", "httpx"]\n',
        encoding="utf-8",
    )
    (root / "requirements.txt").write_text(
        "# komentár\nrequests==2.32.0\n-e .\npytest>=8.0\n",
        encoding="utf-8",
    )
    (root / "src" / "zeta.py").write_text(
        "from __future__ import annotations\n"
        "#FP: [V3|svc:C] | Druhý testovací modul.\n\n"
        "def run_zeta() -> int:\n"
        "    return 1\n",
        encoding="utf-8",
    )
    (root / "src" / "alpha.py").write_text(
        "from __future__ import annotations\n"
        "#FP: [V3|dom:C] | Prvý testovací modul.\n\n"
        "class AlphaModel:\n"
        "    pass\n\n"
        "def helper() -> str:\n"
        '    return "ok"\n',
        encoding="utf-8",
    )


def _create_android_project(root: Path) -> None:
    (root / "app" / "src" / "main" / "java" / "com" / "demo").mkdir(parents=True)
    (root / "build.gradle.kts").write_text(
        'dependencies {\n    implementation("org.jetbrains.kotlin:kotlin-stdlib:2.0.0")\n}\n',
        encoding="utf-8",
    )
    (root / "app" / "build.gradle").write_text(
        "dependencies {\n    implementation 'androidx.core:core-ktx:1.13.1'\n}\n",
        encoding="utf-8",
    )
    (root / "app" / "src" / "main" / "java" / "com" / "demo" / "MainActivity.kt").write_text(
        "// FP: [V3|ui:C] | Hlavná aktivita.\n"
        "class MainActivity {\n"
        "    fun onCreate() {}\n"
        "}\n",
        encoding="utf-8",
    )
    (root / "app" / "src" / "main" / "java" / "com" / "demo" / "activity_main.xml").write_text(
        '<LinearLayout android:id="@+id/rootLayout"></LinearLayout>\n',
        encoding="utf-8",
    )


def test_detect_python_project(tmp_path: Path) -> None:
    _create_python_project(tmp_path)
    result = detect_project(tmp_path)
    assert result.is_ok
    detected = result.unwrap()
    assert detected.platform == PlatformType.PYTHON
    assert detected.commands.test_command == ("pytest", "-q")
    assert detected.commands.lint_command == ("ruff", "check", ".")
    assert "pydantic" in detected.dependencies
    assert "httpx" in detected.dependencies
    assert "requests" in detected.dependencies
    assert "pytest" in detected.dependencies


def test_detect_android_gradle_project(tmp_path: Path) -> None:
    _create_android_project(tmp_path)
    result = detect_project(tmp_path)
    assert result.is_ok
    detected = result.unwrap()
    assert detected.platform == PlatformType.ANDROID_GRADLE
    assert detected.commands.test_command == ("./gradlew", "testDebugUnitTest")
    assert detected.commands.lint_command == ("./gradlew", "lintDebug")
    assert "org.jetbrains.kotlin:kotlin-stdlib:2.0.0" in detected.dependencies
    assert "androidx.core:core-ktx:1.13.1" in detected.dependencies


def test_detect_flutter_and_package_json_and_generic(tmp_path: Path) -> None:
    flutter_dir = tmp_path / "flutter_app"
    flutter_dir.mkdir()
    (flutter_dir / "pubspec.yaml").write_text(
        "name: demo\ndependencies:\n  http: ^1.2.0\ndev_dependencies:\n  flutter_test:\n    sdk: flutter\n",
        encoding="utf-8",
    )
    (flutter_dir / "package.json").write_text(
        '{"dependencies": {"lodash": "^4.17.21"}, "devDependencies": {"typescript": "^5.0.0"}}',
        encoding="utf-8",
    )
    fl_res = detect_project(flutter_dir)
    assert fl_res.is_ok
    fl = fl_res.unwrap()
    assert fl.platform == PlatformType.FLUTTER
    assert fl.commands.test_command == ("flutter", "test")
    assert fl.commands.lint_command == ("dart", "analyze")
    assert {"http", "flutter_test", "lodash", "typescript"}.issubset(set(fl.dependencies))

    generic_dir = tmp_path / "generic_app"
    generic_dir.mkdir()
    custom = CommandConfig(test_command=("make", "test"))
    gen_res = detect_project(generic_dir, custom_commands=custom)
    assert gen_res.is_ok
    gen = gen_res.unwrap()
    assert gen.platform == PlatformType.GENERIC
    assert gen.commands.test_command == ("make", "test")


def test_mapper_ast_regex_sorting_and_mtime_cache(tmp_path: Path) -> None:
    _create_python_project(tmp_path)
    (tmp_path / "web.ts").write_text(
        "export interface User { id: string }\nexport function loadUser() {}\n",
        encoding="utf-8",
    )
    first = scan_project_map(tmp_path)
    assert first.is_ok
    snap1 = first.unwrap()
    assert snap1.scanned_count == 3
    assert snap1.reused_count == 0
    paths = [entry.rel_path for entry in snap1.entries]
    assert paths == ["src/alpha.py", "src/zeta.py", "web.ts"]
    assert "class AlphaModel" in snap1.entries[0].symbols
    assert "def helper" in snap1.entries[0].symbols
    assert "def run_zeta" in snap1.entries[1].symbols
    assert "type User" in snap1.entries[2].symbols
    assert "fn loadUser" in snap1.entries[2].symbols

    restored_cache = deserialize_cache(serialize_cache(snap1.cache))
    second = scan_project_map(tmp_path, cache=restored_cache)
    assert second.is_ok
    snap2 = second.unwrap()
    assert snap2.reused_count == 3
    assert snap2.scanned_count == 0
    assert snap2.map_text == snap1.map_text

    zeta_path = tmp_path / "src" / "zeta.py"
    zeta_path.write_text(
        "from __future__ import annotations\n#FP: [V3|svc:C] | Upravený modul.\ndef run_zeta_v2() -> int:\n    return 2\n",
        encoding="utf-8",
    )
    stat_info = zeta_path.stat()
    os.utime(zeta_path, ns=(stat_info.st_atime_ns, stat_info.st_mtime_ns + 1_000_000))
    third = scan_project_map(tmp_path, cache=snap2.cache)
    assert third.is_ok
    snap3 = third.unwrap()
    assert snap3.scanned_count == 1
    assert snap3.reused_count == 2
    assert "def run_zeta_v2" in snap3.entries[1].symbols


def test_mapper_scans_android_files(tmp_path: Path) -> None:
    _create_android_project(tmp_path)
    res = scan_project_map(tmp_path)
    assert res.is_ok
    snap = res.unwrap()
    by_path = {entry.rel_path: entry for entry in snap.entries}
    kt_entry = by_path["app/src/main/java/com/demo/MainActivity.kt"]
    xml_entry = by_path["app/src/main/java/com/demo/activity_main.xml"]
    assert "class MainActivity" in kt_entry.symbols
    assert "fun onCreate" in kt_entry.symbols
    assert "tag LinearLayout" in xml_entry.symbols
    assert "id rootLayout" in xml_entry.symbols


def test_overview_generator_deterministic_and_tldr(tmp_path: Path) -> None:
    _create_python_project(tmp_path)
    detected = detect_project(tmp_path).unwrap()
    snapshot = scan_project_map(tmp_path).unwrap()

    out1 = generate_overview_markdown("DemoApp", detected, snapshot.entries).unwrap()
    out2 = generate_overview_markdown("DemoApp", detected, snapshot.entries).unwrap()
    assert out1 == out2
    for heading in ("## TL;DR", "## Tech Stack a knižnice", "## Architektúra vrstiev", "## Prehľad modulov"):
        assert heading in out1

    ai_tldr = "Toto je AI zhrnutie. Má tri vety. Popisuje architektúru projektu."
    updated = generate_overview_markdown(
        "DemoApp",
        detected,
        snapshot.entries,
        overview_tldr=ai_tldr,
    ).unwrap()
    assert extract_existing_tldr(updated) == ai_tldr

    preserved = generate_overview_markdown(
        "DemoApp",
        detected,
        snapshot.entries,
        existing_markdown=updated,
    ).unwrap()
    assert extract_existing_tldr(preserved) == ai_tldr


def test_error_results_for_invalid_inputs(tmp_path: Path) -> None:
    missing = tmp_path / "neexistuje"
    assert detect_project(missing).is_fail
    assert scan_project_map(missing).is_fail
    _create_python_project(tmp_path)
    detected = detect_project(tmp_path).unwrap()
    assert generate_overview_markdown("   ", detected, ()).is_fail


def test_mapper_pyw_gitignore_ignore_patterns_and_git_modified(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / ".gitignore").write_text("ignored_dir/\n*.secret.py\n", encoding="utf-8")
    (tmp_path / "ignored_dir").mkdir()
    (tmp_path / "ignored_dir" / "skip.py").write_text("def x(): pass\n", encoding="utf-8")
    (tmp_path / "src" / "a.secret.py").write_text("def s(): pass\n", encoding="utf-8")
    (tmp_path / "src" / "custom_skip.py").write_text("def c(): pass\n", encoding="utf-8")
    (tmp_path / "run_app.pyw").write_text("def launch() -> None:\n    pass\n", encoding="utf-8")

    snap = scan_project_map(tmp_path, ignore_patterns=("custom_skip.py",)).unwrap()
    paths = [e.rel_path for e in snap.entries]
    assert paths == ["run_app.pyw"]
    assert "def launch" in snap.entries[0].symbols

    def _fake_git(*_args: object, **_kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(returncode=0, stdout=" M run_app.pyw\n?? missing.py\n", stderr="")

    monkeypatch.setattr(subprocess, "run", _fake_git)
    git_res = list_git_modified_files(tmp_path)
    assert git_res.is_ok
    assert git_res.unwrap() == ("run_app.pyw",)

    def _fake_timeout(*_args: object, **_kwargs: object) -> SimpleNamespace:
        raise subprocess.TimeoutExpired(cmd="git", timeout=5)

    monkeypatch.setattr(subprocess, "run", _fake_timeout)
    assert list_git_modified_files(tmp_path).error_code == "GIT_TIMEOUT"


def test_detect_codeup_workspace_and_mapper_blacklist(tmp_path: Path) -> None:
    _create_python_project(tmp_path)
    assert has_codeup_workspace(tmp_path) is False
    assert detect_project(tmp_path).unwrap().is_codeup_project is False

    (tmp_path / ".codeup").mkdir()
    assert has_codeup_workspace(tmp_path) is True
    assert detect_project(tmp_path).unwrap().is_codeup_project is True

    (tmp_path / "blocked_dir").mkdir()
    (tmp_path / "blocked_dir" / "inside.py").write_text("def b(): pass\n", encoding="utf-8")
    (tmp_path / "src" / "skip_me.py").write_text("def s(): pass\n", encoding="utf-8")
    (tmp_path / "widget.ts").write_text("export function w() {}\n", encoding="utf-8")

    bl = BlacklistConfig(files=("skip_me.py",), dirs=("blocked_dir",), extensions=("ts",))
    snap = scan_project_map(tmp_path, blacklist=bl).unwrap()
    paths = [e.rel_path for e in snap.entries]
    assert paths == ["src/alpha.py", "src/zeta.py"]
