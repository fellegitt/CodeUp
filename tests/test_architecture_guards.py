from __future__ import annotations

#FP: [V3|test:C] | AST architektonické guardy pre závislosti vrstiev, SLOC limity a čistotu kódu.
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "src"

MAX_FILE_SLOC = 200
MAX_FUNC_SLOC = 25
MAX_NESTING_LEVEL = 3
MAX_FP_LEN = 140
_NESTING_NODES = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.With,
    ast.AsyncWith,
    ast.Try,
    ast.TryStar,
    ast.Match,
)
FP_RE = re.compile(r"^#FP:\s+\[V3\|[a-z]+:[CMWL]\]\s+\|\s+.+$")

FORBIDDEN_IO_MODULES = frozenset({
    "aiohttp",
    "http",
    "httpx",
    "os",
    "requests",
    "shutil",
    "socket",
    "sqlite3",
    "subprocess",
    "tempfile",
    "urllib",
})
FORBIDDEN_IO_CALLS = frozenset({"input", "open"})
FORBIDDEN_PATH_METHODS = frozenset({
    "exists",
    "glob",
    "is_dir",
    "is_file",
    "iterdir",
    "mkdir",
    "open",
    "read_bytes",
    "read_text",
    "rename",
    "replace",
    "rglob",
    "rmdir",
    "stat",
    "unlink",
    "write_bytes",
    "write_text",
})
FORBIDDEN_LAYER_IMPORTS: dict[str, frozenset[str]] = {
    "domain": frozenset({
        "services",
        "repositories",
        "background",
        "workflows",
        "gui",
        "ui",
    }),
    "utils": frozenset({
        "services",
        "repositories",
        "background",
        "workflows",
        "gui",
        "ui",
    }),
    "services": frozenset({"repositories"}),
    "background": frozenset({"workflows", "gui", "ui"}),
    "repositories": frozenset({"workflows", "gui", "ui", "background"}),
    "gui": frozenset({"services", "repositories"}),
}


def _iter_src_files() -> list[Path]:
    return sorted(
        path for path in SRC_DIR.rglob("*.py")
        if "__pycache__" not in path.parts and path.stat().st_size > 0
    )


def _layer_of(path: Path) -> str | None:
    parts = path.relative_to(SRC_DIR).parts
    if len(parts) < 2:
        return None
    return parts[0]


def _is_sloc_exempt(path: Path) -> bool:
    name = path.name
    if name == "view.py" or name in {"enums.py", "constants.py"}:
        return True
    return name.startswith("models_")


def _imported_roots(tree: ast.AST) -> list[str]:
    roots: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.append(node.module)
    return roots


def _docstring_lines(tree: ast.AST) -> set[int]:
    lines: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(
            node,
            (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef),
        ):
            continue
        if not node.body or not isinstance(node.body[0], ast.Expr):
            continue
        expr = node.body[0].value
        if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
            start = node.body[0].lineno
            end = node.body[0].end_lineno or start
            lines.update(range(start, end + 1))
    return lines


def _import_lines(tree: ast.AST) -> set[int]:
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            start = node.lineno
            end = node.end_lineno or start
            lines.update(range(start, end + 1))
    return lines


def _count_sloc(source: str, tree: ast.AST, start: int = 1, end: int | None = None) -> int:
    raw_lines = source.splitlines()
    last = end if end is not None else len(raw_lines)
    ignored = _docstring_lines(tree) | _import_lines(tree)
    count = 0
    for lineno in range(start, last + 1):
        if lineno in ignored:
            continue
        stripped = raw_lines[lineno - 1].strip()
        if not stripped or stripped.startswith("#"):
            continue
        count += 1
    return count


def test_fp_headers_are_valid() -> None:
    errors: list[str] = []
    for path in _iter_src_files():
        rel = path.relative_to(ROOT).as_posix()
        head = [
            line.strip()
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ][:5]
        fp_lines = [line for line in head if line.startswith("#FP:")]
        if not fp_lines:
            errors.append(f"{rel}: chýba #FP: hlavička")
            continue
        fp_line = fp_lines[0]
        if len(fp_line) > MAX_FP_LEN:
            errors.append(f"{rel}: #FP: presahuje {MAX_FP_LEN} znakov")
        if FP_RE.match(fp_line) is None:
            errors.append(f"{rel}: neplatný formát #FP: -> {fp_line}")
    assert not errors, "\n".join(errors)


def test_layer_dependency_direction() -> None:
    errors: list[str] = []
    for path in _iter_src_files():
        layer = _layer_of(path)
        forbidden = FORBIDDEN_LAYER_IMPORTS.get(layer or "", frozenset())
        if not forbidden:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        rel = path.relative_to(ROOT).as_posix()
        for module in _imported_roots(tree):
            parts = module.split(".")
            if len(parts) >= 2 and parts[0] == "src" and parts[1] in forbidden:
                errors.append(f"{rel}: zakázaná závislosť {layer} -> {parts[1]}")
    assert not errors, "\n".join(errors)


def test_domain_and_utils_have_no_io() -> None:
    errors: list[str] = []
    for path in _iter_src_files():
        if _layer_of(path) not in {"domain", "utils"}:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        rel = path.relative_to(ROOT).as_posix()
        for module in _imported_roots(tree):
            top = module.split(".")[0]
            if top in FORBIDDEN_IO_MODULES:
                errors.append(f"{rel}: zakázaný I/O import '{module}'")
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_IO_CALLS:
                errors.append(f"{rel}:{node.lineno}: zakázané I/O volanie '{node.func.id}()'")
            if isinstance(node.func, ast.Attribute) and node.func.attr in FORBIDDEN_PATH_METHODS:
                errors.append(f"{rel}:{node.lineno}: zakázaná I/O metóda '.{node.func.attr}()'")
    assert not errors, "\n".join(errors)


def _max_nesting_depth(stmts: list[ast.stmt], depth: int = 0) -> int:
    peak = depth
    for stmt in stmts:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(stmt, _NESTING_NODES):
            peak = max(peak, _nesting_of_node(stmt, depth + 1))
    return peak


def _nesting_of_node(node: ast.stmt, child_depth: int) -> int:
    peak = child_depth
    if isinstance(node, ast.If):
        peak = max(peak, _max_nesting_depth(node.body, child_depth))
        if len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If):
            return max(peak, _nesting_of_node(node.orelse[0], child_depth))
        return max(peak, _max_nesting_depth(node.orelse, child_depth))
    if isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
        peak = max(peak, _max_nesting_depth(node.body, child_depth))
        return max(peak, _max_nesting_depth(node.orelse, child_depth))
    if isinstance(node, (ast.With, ast.AsyncWith)):
        return max(peak, _max_nesting_depth(node.body, child_depth))
    if isinstance(node, (ast.Try, ast.TryStar)):
        peak = max(peak, _max_nesting_depth(node.body, child_depth))
        for handler in node.handlers:
            peak = max(peak, _max_nesting_depth(handler.body, child_depth))
        return max(
            peak,
            _max_nesting_depth(node.orelse, child_depth),
            _max_nesting_depth(node.finalbody, child_depth),
        )
    if isinstance(node, ast.Match):
        for case in node.cases:
            peak = max(peak, _max_nesting_depth(case.body, child_depth))
    return peak


def test_sloc_limits() -> None:
    errors: list[str] = []
    for path in _iter_src_files():
        if _is_sloc_exempt(path):
            continue
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        rel = path.relative_to(ROOT).as_posix()
        file_sloc = _count_sloc(source, tree)
        if file_sloc > MAX_FILE_SLOC:
            errors.append(f"{rel}: {file_sloc} SLOC > {MAX_FILE_SLOC}")
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            end_line = node.end_lineno or node.lineno
            fn_sloc = _count_sloc(source, tree, start=node.lineno, end=end_line)
            if fn_sloc > MAX_FUNC_SLOC:
                errors.append(f"{rel}:{node.name}: {fn_sloc} SLOC > {MAX_FUNC_SLOC}")
    assert not errors, "\n".join(errors)


def test_max_nesting_level() -> None:
    errors: list[str] = []
    for path in _iter_src_files():
        if _is_sloc_exempt(path):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        rel = path.relative_to(ROOT).as_posix()
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            depth = _max_nesting_depth(node.body)
            if depth > MAX_NESTING_LEVEL:
                errors.append(f"{rel}:{node.name}: hĺbka vnorenia {depth} > {MAX_NESTING_LEVEL}")
    assert not errors, "\n".join(errors)


def test_forbidden_code_patterns() -> None:
    errors: list[str] = []
    for path in _iter_src_files():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        rel = path.relative_to(ROOT).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                if node.type is None:
                    errors.append(f"{rel}:{node.lineno}: zakázaný bare except")
                if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                    errors.append(f"{rel}:{node.lineno}: zakázaný silent pass v except")
            if isinstance(node, ast.ClassDef) and "Mixin" in node.name:
                errors.append(f"{rel}:{node.lineno}: zakázaná Mixin trieda '{node.name}'")
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in {"print", "getattr", "hasattr"}
            ):
                errors.append(f"{rel}:{node.lineno}: zakázané volanie '{node.func.id}()'")
    assert not errors, "\n".join(errors)
