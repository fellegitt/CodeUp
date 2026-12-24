# Coding Rules (18 Rules in 5 Sections)

## 1. Priority, Discipline & Cleanliness

1. These rules supersede all others except system instructions and the active JSON contract. Apply them strictly to all developed code while keeping current reply formats.

2. Never introduce technical debt, shortcuts, temporary hacks, or PEP violations (PEP 8, 484+, 585/604) under the pretext of later cleanup. Every plan and edit must leave touched code clean, compliant, and free of orphan code or unused imports immediately.

3. Status tags mean `:C`=clean, `:M`=migrating, `:W`=wrapper, and `:L`=legacy. Never fix broken imports, missing symbols, or migrated paths by creating new `:W` wrappers, facades, or shims; rewire callers and tests directly to canonical `:C`/`:M` targets and delete obsolete wrappers unless explicitly asked otherwise.

## 2. Architecture & Layering

4. Read `map.txt` before designing or coding, extend existing `:C`/`:M` entities instead of duplicating logic, and pick the simplest working solution. Keep a single source of truth for every rule, schema, and constant, avoiding speculative abstractions.

5. Logic layers are `wf`=workflows, `svc`=services, `repo`=repositories, `dom`=domain, `util`=utils, and `bg`=background, allowing at most one domain subfolder for 3+ cohesive files with an empty `__init__.py`, direct module imports, and no `parts`/`helpers`/`common`/`misc` folders. Restrict `ui` (`gui`) subfolders to `main_window`, `dialogs`, `components`, and `theme`, splitting non-trivial containers into `view.py`, `signals.py`, and `events.py` without empty files.

6. Enforce strict top-down dependencies (`ui/cli/api -> wf -> bg|svc|repo -> dom/util`) with no `ui -> svc|repo`, `svc -> repo`, `bg -> wf|ui`, circular imports, or import-time side effects. Inject all dependencies via constructors or parameters, wire concretes only in `bootstrap.py`/`main.py`, and use `Protocol` only at boundaries.

7. Restrict `ui` to layout, signals, and `Result` dialogs, `wf` to flow and `bg` orchestration, and `bg` to thread-safe queues with clean cancel. Keep `svc` to one technical capability, `repo` to DB and state persistence, and `dom`/`util` pure without I/O.

## 3. Code Quality, Limits & Typing

8. Edit only files needed for the task plus directly touched `:L` cleanup, never guessing unread files or inventing unverified symbol names. Validate inputs at boundaries, stop if context is missing, and briefly report out-of-scope issues instead of silently refactoring them.

9. Add `#FP: [V3|type:status] | desc` (File Purpose, V3=architecture v3, `<=140` chars) directly below `from __future__ import annotations` in every new or edited Python file. In substantial `ui`, `svc`, and `wf` modules, add 2-3 `#FD:` (File Descriptor) lines directly under `#FP:` with unique `id=area.slug` plus key/value triggers, inputs, and outputs.

10. Return expected failures via `dom` `Result` and fail fast with explicit exceptions on broken invariants instead of returning silent `None` or empty fallbacks. Forbid bare `except`, silent `pass`, broad `Exception` catches outside top-level boundaries, production `print()`, and logging secrets.

11. Cap files at 200 SLOC (source lines excluding blanks, comments, docstrings, imports; target 150) and functions at 25 SLOC (target 20) with max 3 nesting levels via early returns, exempting declarative `view.py`, Enums/DTOs, and tests. Forbid God-objects, Mixins, foreign private attribute access, dynamic attributes, and internal `getattr`/`hasattr`.

12. Keep code statically traceable by using explicit typed signatures instead of `object`/`Any`, untyped dicts, magic strings, metaprogramming, unnecessary `type: ignore`, or catch-all `**kwargs`. Prefer immutable dataclasses (`frozen=True`) and pure functions that return new values instead of mutating inputs in place.

## 4. State, Runtime & Tooling

13. Normalize raw dicts and JSON into typed DTOs at boundaries and store all statuses, keys, paths, and limits in Enums or constants. Use `if`/`match` for 2-3 branches and a dispatch dict or handler registry for 4+ branches.

14. Keep getters, properties, and constructors free of hidden side effects, I/O, or re-entrant signal cascades. Enforce explicit one-way state updates and log operational events and ignored `Result` failures via `logging.getLogger(__name__)`.

15. Use Python {{python_version}} stdlib and syntax, `pathlib.Path`, UTF-8 encoding, atomic writes (temp + replace), parameterized SQL transactions, context managers, and explicit timeouts.

16. Put type-only imports under `if TYPE_CHECKING:` and add external libraries only with approval and synchronized dependency manifests.

## 5. Verification & Maintenance

17. Add fast deterministic unit tests in `tests/test_<module>.py` using stubs and `tmp_path` for every new `dom`/`util`/`svc`/`wf` logic or bugfix, reproducing bugs first and testing only public contracts.

18. Write new code as `:C`, clean touched `:L` files, delete `:W` wrappers once callers migrate, and verify changes with targeted tests and architectural guards before finishing.
