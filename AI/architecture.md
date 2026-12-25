# Architecture

Paths without a leading folder are under `src/biome_fm/`. Index: [README.md](README.md).

## Process and threads

One GUI process. It opens no listening socket. Outbound calls go to AI services, AI command-line tools, `git`, `cm`,
preview helpers, a shell for the terminal panel, and remote file systems.

Workers do not touch widgets. They put results on a queue, and a `QTimer` on the UI thread drains it.

| Work | Threads | Drained by |
|---|---|---|
| Directory listing | `presenters/pane_presenter.py` `_NAV_POOL`, 2 | `nav_timer`, 50 ms |
| Folder sizes, flat view | `utils/dir_size.py` `_POOL`, 4 | `size_drain_timer`, 200 ms |
| Preview rendering | `preview/presenter.py`, 1 | `preview_timer`, 100 ms |
| Copy and move | `operations/queue.py` `OpQueue`, 2, or 1 with `serial_ops` | `op_timer`, 50 ms |
| AI chat; rename shares the pool | `presenters/ai_presenter.py`, 2 | chat: `drain_timer`, 50 ms; rename: a `singleShot` loop in `app.py` `_wire_ai_rename` |
| Search | daemon threads in `presenters/search_coordinator.py` | `search_timer`, 50 ms |
| Git status | `git/worker.py`, 1 | 100 ms; `.git/HEAD` is checked every 2000 ms |
| Plastic SCM | `plastic/_presenter.py`, 1 | `PlasticPresenter.poll`, 100 ms |
| File watching | a thread per pane side, `utils/watcher.py` | `watch_timer`, 200 ms |

The sentence dialog, the AI Actions dialog, the duplicate finder, the fuzzy finder, the treemap and the Large File Finder
start their own workers. Periodic work: `refresh_timer` every 5000 ms, `session_timer` every 60000 ms.

## Startup

1. `__main__.py` hands `version`, `configure`, `doctor`, `uninstall` and `install-service` to `cli/cli.py` `dispatch`
   and exits without loading Qt. Any other argument is ignored: `--help` and a folder path both just open the window.
2. `__main__.main` creates `QApplication`, sets the Fusion style and applies the theme.
3. `app.py` `create_app` loads config and session, moves plain-text API keys into the keyring, then builds plugins,
   `VFSRouter`, stores, panes, preview, Git, `ManagerPresenter`, AI and the window, and wires their signals.
4. `__main__._show` shows the window, with the glass effect when enabled and available.

## Paths through the app

**F6 (move).** `views/action_bar.py` `ActionBar` → `app.py` `_do_copy_or_move` → `views/copy_move_dialog.py`
`CopyMoveDialog` → `presenters/manager_presenter.py` `ManagerPresenter.move_to` → `_start_op` (confirm dialog, plugin
veto) → `commands/move_cmd.py` `ProgressMoveCmd` → `OpQueue.submit` → `app.py` `_drain_op_events` (progress, conflicts,
refresh, `on_file_operation` hook).

**Opening a folder.** `views/pane_view.py` signal → `PanePresenter.navigate_to` → `vfs.listdir` on `_NAV_POOL` →
`PanePresenter.drain_nav` → `PaneView.set_items`. A newer request makes the older result stale.

## Module map

| Area | Start at |
|---|---|
| Window | `views/main_window.py` `MainWindow` |
| One pane | `views/pane_view.py` `PaneView`, `presenters/pane_presenter.py` `PanePresenter` |
| Tabs of one side | `views/pane_side_view.py` `PaneSideView`, `presenters/tabs_presenter.py` `TabsPresenter` |
| File operations | `presenters/manager_presenter.py`, `commands/`, `operations/` |
| File systems | `models/vfs.py`, `models/vfs_router.py`, `models/archive_vfs.py` |
| Side panels | `panel_manager.py` `PanelManager` (state), `views/panel_coordinator.py` `PanelCoordinator` (widgets) |
| Events between parts | `event_bus.py` |
| Shared Qt imports | `qt.py` |

`event_bus.py` `EventBus.publish` calls handlers on the calling thread and logs their exceptions. Its events are
`ActivePaneChanged`, `OperationStarted`, `OperationFinished`, `AsyncOpSubmitted`, `SyncBrowsingToggled`,
`ShowHiddenToggled`, `BookmarkChanged`, `ThemeChanged`, `RemoteConnected`, `RemoteDisconnected` and `RemoteSyncing`.
`app.py` builds `VFSRouter` without the bus, so the `Remote*` events are never published.

## Modules the app never imports

Nothing reachable from `__main__` or the Plastic entry point imports these. Their tests can pass while the feature does
not exist in the window. Wire a module before you describe it. The [reachability check](testing.md#reachability-check)
prints this list.

<!-- unused-modules:start -->
- `commands/`: `remote_edit_cmd`, `symlink_cmd`
- `git/`: `commit_ops`
- `models/`: `app_chooser`, `archive_7z`, `associations`, `config_bundle`, `deps_scanner`, `dmg_vfs`, `docker_vfs`,
  `fish_vfs`, `icon_provider`, `iso_vfs`, `ls_parser`, `macro_store`, `opener_rules`, `preview_file_cache`,
  `script_runner`, `script_vfs`, `shortcut_store`, `sync_profiles`, `tab_group_store`, `template_store`
- `presenters/`: `ai_diff_summary`, `rename_template`, `space_reclaimer_presenter`, `sync_executor`
- `views/`: `archive_format_dialog`, `compare_panel`, `diff_view_dialog`, `dir_tree_panel`, `dry_run_dialog`,
  `gallery_view`, `git_commit_dialog`, `git_stash_dialog`, `menu_builder_dialog`, `open_with_dialog`,
  `properties_dialog`, `s3_versions_dialog`, `sftp_connect_dialog`, `toolbar`, `toolbar_builder_dialog`
<!-- unused-modules:end -->

Reachable modules also hold uncalled members, for example `ProgressArchiveCmd`, `VerifyArchiveCmd` and
`Encrypted7zCmd` in `commands/archive_cmd.py`. Search for callers before you rely on a name.

## Invariants

- `app.py` `_wire_all` is the single wiring point for a tab. New tabs reach it through `TabsPresenter.on_tab_created`.
  It does not apply show-hidden, hidden columns or highlight rules, so a new tab starts without them. Add per-view state
  there.
- `PanePresenter` connects signals with `_track`, so that `cleanup` can disconnect them when a tab closes.
- `_on_close` stops `nav_timer` before it shuts the presenters down.
- Presenters do not import Qt, except `SearchCoordinator`, which opens `views/search_dialog.py`.
- Views import model types. `DirectoryModel` and `models/volume_watcher.py` are Qt classes inside `models/`.
- A command implements `execute()` and optionally `preview()`. There is no `undo`.
- Only copy and move use the queue. Sync, the duplicate finder and Temp Files work on the UI thread; of these, only the
  move to the trash is a command.
- Both panes use one `VFSRouter`.

## Failure behaviour

| Situation | What happens |
|---|---|
| `listdir` raises `OSError` | The pane returns to the previous folder and shows the error |
| `listdir` raises anything else (missing SFTP or S3 library, SSH error) | The pane stays on "Loading..." (`drain_nav` handles `OSError` only) |
| Copy or move fails in the queue | The progress dialog shows the error; finished items stay |
| Delete, mkdir, rename, compress or extract fails | They run on the UI thread and the error escapes to Qt. `_run` publishes `OperationFinished` with the error, but only successes are shown, so you see nothing. Compress and Extract show a message (`views/archive_dialogs.py`) |
| A plugin hook raises | Logged; the app continues. A crashing `before_file_operation` allows the operation |
| One shutdown step raises | Logged; the other steps still run (`_on_close`) |
| Quit while the queue is busy | A question dialog first |
| `session.json` or `config.toml` unreadable | Defaults |

## Extension points

| To add | Touch |
|---|---|
| A palette command | a `Command` in `commands/`, a `CommandEntry` in `app.py`, and a `QShortcut` if it needs a key. For a menu item, a signal and a `QAction` in `views/main_window.py`, connected in `app.py`. A key also goes into `SHORTCUTS` (`views/shortcut_help_dialog.py`) and `docs/keyboard-shortcuts.md` |
| A preview type | a provider with `priority`, `can_handle`, `render` (`preview/provider.py`), registered in `app.py`, or the `provide_preview_providers` hook. A binary format also needs a change in `preview/presenter.py` `_get_provider`: the hex sniff runs before the registry |
| A file system | a `ReadableVFS` or `WritableVFS` (`models/vfs.py`), chosen in `VFSRouter._create_vfs` or through `provide_vfs`. A new URI scheme also goes into `utils/uri_parser.py` `_KNOWN`. A new archive format needs `_BUILTIN_EXTENSIONS`, `ArchiveVFS`, `_is_archive` in `presenters/pane_presenter.py` and the Extract list in `views/pane_view.py` |
| A theme | a TOML file with the tokens of `themes/dark.toml` |
| A CLI AI backend | a `BackendDef` in `ai/cli/backend_def.py` added to `ALL_BACKENDS`, a parser in `ai/cli/stream_parse.py`, `_AI_MODEL_FIELDS` in `app.py`, a model field in `Config` |
| An API AI provider | `AIProviderProtocol` and `make_providers` in `ai/provider.py`, `_AI_MODEL_FIELDS` in `app.py`, a model field in `Config` |
| A setting | a field (and clamp) in `config.py` `Config`, a widget in `views/settings_dialog.py`, load and apply in `presenters/settings_presenter.py`, the live effect in `app.py` `_open_settings` |

## State on disk

The config folder is Qt's `AppConfigLocation` plus `biome-fm` (`app.py` `_config_dir`). For the `biome-fm` script on
macOS that is `~/Library/Preferences/biome-fm/biome-fm/`; on Linux Qt's rule gives `~/.config/biome-fm/biome-fm/`.
`python -m biome_fm` has another Qt application name and therefore another folder.

It holds `config.toml`, `session.json`, `sessions.json`, `workspaces.json`, `bookmarks.toml`, `tags.toml`,
`actions.json`, `dir_state.json`, `frecency.json`, `search_templates.toml`, `commands.toml`, `ssh_profiles.toml`,
`cloud_profiles.toml`, and the folders `preview_scripts`, `plugins`, `themes`. Stores write a temporary file and rename
it. There are no backups.

Outside the config folder: the F2 menu falls back to `~/.config/biome-fm/user_menu.toml`, and AI logs go to
`~/.biome-fm/`.

Files a project folder can contribute:

- `.biome-fm/bookmarks.toml` and `.biome-fm/actions.json` at the detected project root, loaded on navigation. The actions
  appear in the context menu and run with `shell=True` in the current folder. Treat them as code from that repository.
- `.biome-menu.toml`, searched from the current folder upwards (only under your home folder), shown by F2.
