# Notes for maintainers and coding agents

Biome FM is a keyboard-driven dual-pane file manager in Python and Qt (PySide6). The package is named `biome-fm`; it is
not on PyPI, so install it from Git or run it from a checkout.
AI is optional: a text chat, a one-sentence file operation, rename suggestions, suggested action labels, and a file
summary that sends the file's contents.
A Plastic SCM (Unity Version Control) plugin ships in the same package.

Paths without a leading folder are under `src/biome_fm/`.

## Files

| File | Read it for |
|---|---|
| [architecture.md](architecture.md) | Threads, startup, request paths, module map, unused modules, invariants, failures, extension points, state on disk |
| [file-operations.md](file-operations.md) | Backends, commands, confirmation and conflict rules, delete paths, sync, search |
| [ai.md](ai.md) | Providers, what each AI feature sends and can change, CLI backends, client configuration |
| [ui.md](ui.md) | Panes, tabs, panels, preview, themes, shortcuts, settings, Git |
| [plugins.md](plugins.md) | Plugin loading, hooks, the Plastic SCM window |
| [testing.md](testing.md) | Setup, gates, test isolation, CI, release |

## Where things live

| Path | Holds |
|---|---|
| `app.py` | Construction and signal wiring. A feature that is not wired here or in a view does not exist for the user |
| `presenters/` | Logic behind the views |
| `views/` | Widgets and dialogs |
| `models/` | File systems, stores, credentials, `DirectoryModel` |
| `commands/`, `operations/` | File mutations and the queue that runs copy and move |
| `preview/` | Preview registry and providers |
| `ai/`, `plugins/`, `plastic/`, `git/`, `cli/` | AI providers, plugin API, Plastic SCM, Git, command-line subcommands |
| `themes/`, `utils/` | Theme tokens and style template, small helpers |
| `tests/`, `scripts/`, `.github/`, `docs/` | Tests, version and release scripts, CI, user guides |

## Who owns a fact

| Fact | Owner |
|---|---|
| Version | `pyproject.toml`; `scripts/sync_versions.py` copies it into `__init__.py` |
| Dependencies and extras | `pyproject.toml`, locked in `uv.lock` |
| Settings and defaults | `config.py` `Config` |
| Keyboard shortcuts | `app.py`, `views/main_window.py`, `views/pane_view.py`. `views/shortcut_help_dialog.py` and [docs/keyboard-shortcuts.md](../docs/keyboard-shortcuts.md) are hand-written copies |
| Plugin hooks | `plugins/hookspecs.py` |
| Theme tokens | `themes/*.toml` |

The guides in `docs/` describe some things the app does not do. Where a guide and the source disagree, the source wins.

Do not edit by hand: `uv.lock` (run `uv lock`) and `__version__` (run `scripts/sync_versions.py`).

## Set up and run

```sh
uv sync --extra dev
uv run biome-fm
```

Python 3.12 or newer. `uv run biome-fm` uses your real settings folder ([State on disk](architecture.md#state-on-disk)).
The gates and their exact commands are in [testing.md](testing.md).

## Known limits

Data safety:

- There is no undo.
- Moving a file or folder into its own folder and choosing Overwrite (preselected) deletes it
  ([file-operations.md](file-operations.md#confirm-conflict-cancel-verify)).
- New File with a taken name empties that file; Compress and Extract Here overwrite without asking
  ([file-operations.md](file-operations.md#commands)).
- Saving in the built-in editor (F4) can damage a file ([file-operations.md](file-operations.md#built-in-editor-f4)).
- Overwriting a folder during a move deletes the destination folder first ([file-operations.md](file-operations.md#confirm-conflict-cancel-verify)).
- Moving to a remote pane moves the file into a **local** path named like the remote one ([file-operations.md](file-operations.md#backends)).
- The duplicate finder, sync with mirror and "Delete >7 days" in Temp Files delete without asking. The duplicate finder
  can keep a symlink and delete the real file ([file-operations.md](file-operations.md#delete-paths)).
- A project's `.biome-fm/actions.json` adds shell commands to the context menu ([architecture.md](architecture.md#state-on-disk)).

Does not work:

- SFTP rejects every host; no remote backend is known to work end to end.
- Sync browsing and tab lock do not apply to folders opened inside a pane ([ui.md](ui.md#tabs)).
- `biome-fm configure` registers an MCP server that does not exist ([ai.md](ai.md#client-configuration)).
- `biome-fm install-service` writes a shell script, not an Automator workflow, and the app ignores the folder it passes.

AI:

- A base install has no API provider: the client libraries are not dependencies ([ai.md](ai.md#providers)).
- The sentence dialog sends no file list, so only names typed exactly work ([ai.md](ai.md#sentence-dialog)).
- A CLI backend runs with its own permissions, outside Biome FM's confirmation dialogs.

Much code has tests but is never imported by the app ([architecture.md](architecture.md#modules-the-app-never-imports)).
