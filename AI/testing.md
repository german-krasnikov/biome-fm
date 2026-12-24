# Tests, gates, release

Index: [README.md](README.md).

## Gates

```sh
uv sync --extra dev
uv run ruff check src/
uv run mypy src/
QT_QPA_PLATFORM=offscreen uv run pytest tests/unit tests/property -m "not slow" --timeout=30 -n 3 --dist loadfile
QT_QPA_PLATFORM=offscreen uv run pytest tests/integration tests/snapshot -m "not slow" --timeout=60 -n 3 --dist loadfile
uv run python scripts/check_version.py
uv run python scripts/sync_versions.py --check
```

- `ruff check` and both test runs block CI. `mypy` is strict, reports errors on the current tree and does not block.
- `ruff format` is not a CI gate, and most files do not match it. The pre-commit hook reformats every file you commit.
- `tests/property` and `tests/snapshot` hold no tests yet.
- `tests/unit/test_space_reclaimer.py` `test_presenter_cancel` and `tests/unit/test_watcher.py`
  `test_debounce_collapses_rapid_events` depend on timing and sometimes fail.
- `tests/integration/test_preview_panel.py` `test_set_visible_hides` sometimes fails in a full run and passes alone.
- The pull request template is stale where it asks for `undo()` and for files under 300 lines.
- `pyproject.toml` sets `fail_under = 80`. CI turns it off per job (`--cov-fail-under=0`), and the command in the pull
  request template, with `--cov-fail-under=80`, fails on the current tree.
- No test reads `README.md`, `docs/` or `AI/`.

Pre-commit: `uv run pre-commit install` adds the commit hooks (ruff, ruff-format, whitespace, end of file, YAML, TOML).
The version check runs before a push only after `uv run pre-commit install --hook-type pre-push`.

## Isolation

The suite runs real programs and writes real files unless you stop it:

- some tests call `cm` and `mdfind` when they are on `PATH`;
- importing the CLI AI provider creates `~/.biome-fm/`;
- set `PYTHON_KEYRING_BACKEND=keyring.backends.null.Keyring` to keep your keyring out of it.

On macOS, Qt takes the config folder from your real home even when `HOME` is changed. A script that calls `create_app`
must first redirect Qt, where `SCRATCH` is the path of a temporary folder as a string:

```python
import biome_fm.qt
biome_fm.qt.QStandardPaths.writableLocation = staticmethod(lambda *a: SCRATCH)
```

Patching `app._config_dir` alone still loads plugins and themes from your real folder.

## Reachability check

Run from the repository root. It prints the modules that neither `__main__` nor the Plastic entry point imports, for
the [list in architecture.md](architecture.md#modules-the-app-never-imports). It reads import statements only.

```python
import ast
import pathlib

root = pathlib.Path("src")
mods = {".".join(p.relative_to(root).with_suffix("").parts).removesuffix(".__init__"): p
        for p in root.rglob("*.py")}


def imports(name):
    for node in ast.walk(ast.parse(mods[name].read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                package = name.split(".")
                if mods[name].name != "__init__.py":
                    package = package[:-1]
                package = package[: len(package) - node.level + 1]
                base = ".".join(package + ([node.module] if node.module else []))
            yield base
            yield from (f"{base}.{alias.name}" for alias in node.names)


seen, todo = set(), ["biome_fm.__main__", "biome_fm.plastic"]
while todo:
    name = todo.pop()
    if name in seen:
        continue
    seen.add(name)
    for target in imports(name):
        parts = target.split(".")
        todo += [m for i in range(1, len(parts) + 1) if (m := ".".join(parts[:i])) in mods]
print(*sorted(m for m in set(mods) - seen if mods[m].name != "__init__.py"), sep="\n")
```

## CI workflows

| File in `.github/workflows/` | When | Does |
|---|---|---|
| `ci.yml` | push to `main`, `feat/**`, `fix/**`, `chore/**`, `release/**` that touches code, tests, `pyproject.toml`, the lock or the workflow; pull request to `main`; manual | lint, unit, integration on Ubuntu; `CI Pass` gate; Codecov upload |
| `nightly.yml` | daily and manual | both test runs on Ubuntu, Windows and macOS after `uv sync --all-extras` |
| `version-check.yml` | pull request to `main` that touches version files | `scripts/check_version.py` |
| `codeql.yml` | changes under `src/` on `main` and in pull requests; Mondays | CodeQL |
| `release.yml` | tag `v*` | see below |
| `auto-label.yml` | pull request | labels from `.github/labeler.yml` |

`uv sync --all-extras` fails on Linux and Windows, because the `glass` extra depends on PyObjC, which builds on macOS
only. Use `--extra dev`, plus the extras you need.

`codecov.yml`: the project status allows a 2% drop, the patch target is 80%.

## Release

1. `uv run python scripts/sync_versions.py X.Y.Z` writes `pyproject.toml` and `__init__.py`. Then `uv lock`.
2. Add a `## [vX.Y.Z]` heading to `CHANGELOG.md`; the release notes are that section.
3. Commit and wait for a successful `ci.yml` run **on that commit**. A commit that touches only documents starts none, so
   start the workflow by hand.
4. `bash scripts/release.sh --preflight X.Y.Z` after `uv sync --extra dev`. It only checks: installed version, changelog
   heading, `ruff check src/`, clean tree.
5. Push the tag `vX.Y.Z`. `release.yml` repeats the checks and creates the GitHub release. Nothing publishes to PyPI.
