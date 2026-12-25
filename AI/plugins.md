# Plugins

Paths without a leading folder are under `src/biome_fm/`. Index: [README.md](README.md). Author guide:
[docs/plugins.md](../docs/plugins.md). Its drop-in example lacks `@hookimpl`, so it is ignored, and its plugin folder is
wrong. Use the example below.

## Loading

`plugins/manager.py` `PluginManager` loads, in this order:

1. entry points of the group `biome_fm.plugins` (`load_entry_points`);
2. every `.py` file or package with a top-level `Plugin` class in `plugins/` under the config folder
   (`load_local_plugins`). This is code that runs at start.

A plugin whose `BIOME_FM_API_VERSION` has another major number is skipped with a warning. The current version is
`(1, 0)`.

**Each hook method needs the `@hookimpl` marker** from `plugins/hookspecs.py`. A method without it is ignored silently.

```python
from biome_fm.plugins.hookspecs import hookimpl
from biome_fm.plugins.types import ActionSpec


class Plugin:
    BIOME_FM_API_VERSION = (1, 0)

    @hookimpl
    def context_menu_actions(self, items, pane_id):
        return [ActionSpec(label="Hello", callback=lambda: print(pane_id))]
```

## Hooks

`plugins/hookspecs.py` defines them; `plugins/types.py` defines `ActionSpec`, `ColumnDef` and `ThemeTokens`.

| Hook | Called by |
|---|---|
| `register_commands` | startup; adds `CommandEntry` objects to the palette |
| `on_navigate` | every pane path change |
| `before_file_operation` | copy, move, delete (first path only), rename, extract; only `False` vetoes |
| `on_file_operation` | after copy, move, delete, mkdir, rename, compress, extract |
| `context_menu_actions` | opening the pane context menu |
| `provide_theme` | theme loading; first result wins |
| `provide_vfs` | every path resolution; first result wins |
| `provide_preview_providers` | startup; `render` runs on a worker thread and must not touch Qt |
| `extra_archive_extensions` | `VFSRouter` only |
| `extra_columns`, `column_value` | **never**: `DirectoryModel.set_plugin_manager` has no caller |

New folder, compress, the trash key, batch rename, the duplicate finder, sync and Temp Files skip the veto.

## Plastic SCM

`plastic/` is registered as the `plastic` entry point in `pyproject.toml`. It needs the `cm` program on `PATH`: without it
the `plastic.open` command is not registered and the Tools menu entry does nothing. `on_navigate` finds a `.plastic`
folder above the current path.

- `plastic/_plugin.py`: hooks, window creation, wiring of window signals to the presenter.
- `plastic/_presenter.py` `PlasticPresenter`: runs `cm` on one worker thread; `poll` is the timer target, `drain` blocks
  and is for tests.
- `plastic/_window.py` `PlasticWindow` with `plastic/_components.py`: pages for pending changes, changesets, branches,
  labels, shelves, reviews, xlinks, administration, branch graph, workspaces and repositories, triggers, Git sync.
- `plastic/_cm.py` `run_cm`: 10 s timeout by default. Most changes use `timeout=None`, but merge is killed after 60 s.
  Status uses 120 s, find 30 s, replication and Git sync 300 s.
- `plastic/_models.py`: frozen dataclasses shared by the parsers.

Backend modules, one `cm` topic each, without Qt: `plastic/_status.py`, `plastic/_changesets.py`,
`plastic/_changelist.py`, `plastic/_branches.py`, `plastic/_labels.py`, `plastic/_shelve.py`, `plastic/_merge.py`,
`plastic/_diff.py`, `plastic/_dag.py`, `plastic/_history.py`, `plastic/_annotate.py`, `plastic/_reviews.py`,
`plastic/_lock.py`, `plastic/_fileops.py`, `plastic/_find.py`, `plastic/_workspace.py`, `plastic/_workspace_mgmt.py`,
`plastic/_partial.py`, `plastic/_xlinks.py`, `plastic/_replication.py`, `plastic/_attributes.py`, `plastic/_acl.py`,
`plastic/_users.py`, `plastic/_config.py`, `plastic/_conf_files.py`, `plastic/_triggers.py`, `plastic/_git_sync.py`.

Some tests run `cm` when it is on `PATH`; see [testing.md](testing.md#isolation).
