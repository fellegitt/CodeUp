from __future__ import annotations
#FP: [V3|svc:C] | Auto-detekcia platformy projektu, predvolených príkazov a extrakcia závislostí bez repozitárov.
#FD: id=svc.project_detector | layer=svc | role=detektor platformy a tech stacku projektu
#FD: triggers=detect_project,detect_platform,extract_dependencies,build_project_profile
#FD: inputs=root_path,custom_commands | outputs=Result[DetectedProject],Result[ProjectProfile]

import json
import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from src.domain.constants import CODEUP_DIR
from src.domain.enums import PlatformType
from src.domain.models_project import CommandConfig, ProjectProfile
from src.domain.result import Result

_PLATFORM_COMMANDS: Final[dict[PlatformType, CommandConfig]] = {
    PlatformType.PYTHON: CommandConfig(
        test_command=("pytest", "-q"),
        lint_command=("ruff", "check", "."),
    ),
    PlatformType.ANDROID_GRADLE: CommandConfig(
        test_command=("./gradlew", "testDebugUnitTest"),
        lint_command=("./gradlew", "lintDebug"),
    ),
    PlatformType.FLUTTER: CommandConfig(
        test_command=("flutter", "test"),
        lint_command=("dart", "analyze"),
    ),
    PlatformType.GENERIC: CommandConfig(),
}

_PLATFORM_TECH_LABELS: Final[dict[PlatformType, tuple[str, ...]]] = {
    PlatformType.PYTHON: ("Python",),
    PlatformType.ANDROID_GRADLE: ("Android", "Gradle"),
    PlatformType.FLUTTER: ("Flutter", "Dart"),
    PlatformType.GENERIC: ("Generic",),
}

_MANIFEST_TECH_LABELS: Final[dict[str, str]] = {
    "pyproject.toml": "TOML/PyProject",
    "requirements.txt": "Pip",
    "build.gradle": "Gradle (Groovy)",
    "build.gradle.kts": "Gradle (Kotlin DSL)",
    "pubspec.yaml": "Pub",
    "package.json": "Node.js",
}

_CANDIDATE_MANIFESTS: Final[tuple[str, ...]] = (
    "pyproject.toml",
    "requirements.txt",
    "build.gradle",
    "build.gradle.kts",
    "app/build.gradle",
    "app/build.gradle.kts",
    "pubspec.yaml",
    "package.json",
)

_ANDROID_MARKERS: Final[tuple[str, ...]] = (
    "build.gradle",
    "build.gradle.kts",
    "settings.gradle",
    "settings.gradle.kts",
    "app/build.gradle",
    "app/build.gradle.kts",
)

_PYTHON_MARKERS: Final[tuple[str, ...]] = (
    "pyproject.toml",
    "requirements.txt",
    "setup.py",
    "setup.cfg",
)

_PKG_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*")
_GRADLE_DEP_RE = re.compile(
    r"\b(?:implementation|api|compileOnly|runtimeOnly|testImplementation|"
    r"androidTestImplementation|ksp|kapt)\s*\(?\s*['\"]([^'\"]+)['\"]\s*\)?"
)
_PUBSPEC_SECTION_RE = re.compile(r"^(dependencies|dev_dependencies)\s*:\s*$")
_PUBSPEC_ITEM_RE = re.compile(r"^\s{2}([A-Za-z_][A-Za-z0-9_]*)\s*:")


@dataclass(frozen=True, slots=True)
class DetectedProject:
    """Výsledok automatickej detekcie platformy, príkazov a závislostí projektu."""

    platform: PlatformType
    commands: CommandConfig
    tech_stack: tuple[str, ...]
    dependencies: tuple[str, ...]
    manifest_files: tuple[str, ...]
    is_codeup_project: bool = False


def has_codeup_workspace(root_path: Path) -> bool:
    """Overí, či koreňový priečinok obsahuje spravovaný podpriečinok .codeup."""
    return root_path.is_dir() and (root_path / CODEUP_DIR).is_dir()


def _extract_package_name(spec: str) -> str:
    cleaned = spec.strip()
    if not cleaned:
        return ""
    match = _PKG_NAME_RE.match(cleaned)
    return match.group(0) if match else ""


def _parse_pyproject_toml(content: str) -> tuple[str, ...]:
    try:
        data = tomllib.loads(content)
    except tomllib.TOMLDecodeError:
        return ()
    found: set[str] = set()
    project_tbl = data.get("project")
    if isinstance(project_tbl, dict):
        _collect_pep_deps(project_tbl.get("dependencies"), found)
        optional = project_tbl.get("optional-dependencies")
        if isinstance(optional, dict):
            for group in optional.values():
                _collect_pep_deps(group, found)
    poetry_deps = data.get("tool", {}).get("poetry", {}).get("dependencies")
    if isinstance(poetry_deps, dict):
        for name in poetry_deps:
            if name.lower() != "python":
                found.add(str(name).strip())
    return tuple(sorted(found))


def _collect_pep_deps(raw_items: object, target: set[str]) -> None:
    if not isinstance(raw_items, list):
        return
    for item in raw_items:
        if not isinstance(item, str):
            continue
        pkg = _extract_package_name(item)
        if pkg:
            target.add(pkg)


def _parse_requirements_txt(content: str) -> tuple[str, ...]:
    found: set[str] = set()
    for line in content.splitlines():
        stripped = line.split("#", 1)[0].strip()
        if not stripped or stripped.startswith("-"):
            continue
        pkg = _extract_package_name(stripped)
        if pkg:
            found.add(pkg)
    return tuple(sorted(found))


def _parse_gradle(content: str) -> tuple[str, ...]:
    found = {match.group(1).strip() for match in _GRADLE_DEP_RE.finditer(content)}
    return tuple(sorted(item for item in found if item))


def _parse_pubspec_yaml(content: str) -> tuple[str, ...]:
    found: set[str] = set()
    in_section = False
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not line.startswith((" ", "\t")):
            in_section = bool(_PUBSPEC_SECTION_RE.match(stripped))
            continue
        if not in_section:
            continue
        match = _PUBSPEC_ITEM_RE.match(line)
        if match:
            found.add(match.group(1))
    return tuple(sorted(found))


def _parse_package_json(content: str) -> tuple[str, ...]:
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        return ()
    if not isinstance(data, dict):
        return ()
    found: set[str] = set()
    for key in ("dependencies", "devDependencies", "peerDependencies"):
        section = data.get(key)
        if isinstance(section, dict):
            found.update(str(name).strip() for name in section if str(name).strip())
    return tuple(sorted(found))


_MANIFEST_PARSERS: Final[dict[str, Callable[[str], tuple[str, ...]]]] = {
    "pyproject.toml": _parse_pyproject_toml,
    "requirements.txt": _parse_requirements_txt,
    "build.gradle": _parse_gradle,
    "build.gradle.kts": _parse_gradle,
    "pubspec.yaml": _parse_pubspec_yaml,
    "package.json": _parse_package_json,
}


def detect_platform(root_path: Path) -> PlatformType:
    """Rozpozná platformu projektu podľa prítomných konfiguračných súborov."""
    if (root_path / "pubspec.yaml").is_file():
        return PlatformType.FLUTTER
    if any((root_path / marker).is_file() for marker in _ANDROID_MARKERS):
        return PlatformType.ANDROID_GRADLE
    if any((root_path / marker).is_file() for marker in _PYTHON_MARKERS):
        return PlatformType.PYTHON
    return PlatformType.GENERIC


def default_commands_for_platform(
    platform: PlatformType,
    custom_commands: CommandConfig | None = None,
) -> CommandConfig:
    """Vráti predvolené test/lint príkazy pre platformu alebo používateľské pre generic."""
    if platform == PlatformType.GENERIC:
        return custom_commands if custom_commands is not None else CommandConfig()
    if custom_commands is not None:
        return custom_commands
    return _PLATFORM_COMMANDS.get(platform, CommandConfig())


def extract_dependencies(root_path: Path) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Načíta unikátne závislosti a zoznam nájdených manifestov cez dispatch slovník."""
    dependencies: set[str] = set()
    manifests: list[str] = []
    for rel_manifest in _CANDIDATE_MANIFESTS:
        file_path = root_path / rel_manifest
        if not file_path.is_file():
            continue
        parser = _MANIFEST_PARSERS.get(file_path.name)
        if parser is None:
            continue
        content = file_path.read_text(encoding="utf-8", errors="replace")
        dependencies.update(parser(content))
        manifests.append(rel_manifest)
    return tuple(sorted(dependencies)), tuple(sorted(manifests))


def _build_tech_stack(platform: PlatformType, manifests: tuple[str, ...]) -> tuple[str, ...]:
    labels: set[str] = set(_PLATFORM_TECH_LABELS.get(platform, ()))
    for rel_manifest in manifests:
        label = _MANIFEST_TECH_LABELS.get(Path(rel_manifest).name)
        if label:
            labels.add(label)
    return tuple(sorted(labels))


def detect_project(
    root_path: Path,
    custom_commands: CommandConfig | None = None,
) -> Result[DetectedProject]:
    """Vykoná kompletnú detekciu platformy, príkazov, tech stacku a závislostí projektu."""
    if not root_path.exists() or not root_path.is_dir():
        return Result.fail(
            error=f"Koreňový priečinok projektu neexistuje: {root_path}",
            error_code="INVALID_PROJECT_ROOT",
        )
    platform = detect_platform(root_path)
    commands = default_commands_for_platform(platform, custom_commands=custom_commands)
    dependencies, manifests = extract_dependencies(root_path)
    tech_stack = _build_tech_stack(platform, manifests)
    return Result.ok(
        DetectedProject(
            platform=platform,
            commands=commands,
            tech_stack=tech_stack,
            dependencies=dependencies,
            manifest_files=manifests,
            is_codeup_project=has_codeup_workspace(root_path),
        )
    )


def build_project_profile(
    name: str,
    root_path: Path,
    custom_commands: CommandConfig | None = None,
) -> Result[ProjectProfile]:
    """Vytvorí typovaný ProjectProfile na základe výsledkov auto-detekcie."""
    clean_name = name.strip()
    if not clean_name:
        return Result.fail(
            error="Názov projektu nesmie byť prázdny.",
            error_code="INVALID_PROJECT_NAME",
        )
    detected_res = detect_project(root_path, custom_commands=custom_commands)
    if detected_res.is_fail:
        return Result.fail(
            error=detected_res.error or "Detekcia projektu zlyhala.",
            error_code=detected_res.error_code or "DETECTION_FAILED",
        )
    detected = detected_res.unwrap()
    return Result.ok(
        ProjectProfile(
            name=clean_name,
            root_path=str(root_path.resolve()),
            platform=detected.platform,
            commands=detected.commands,
        )
    )
