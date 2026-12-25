# User interface

Paths without a leading folder are under `src/biome_fm/`. Index: [README.md](README.md). On macOS, Qt's `Ctrl` is `⌘`.

## Window and panes

Menu bar, two pane sides, function-key bar (`views/action_bar.py`), command line, status bar.

- Columns: Name, Size, Modified, Ext, Accessed, Owner (`models/directory_model.py`, rows fetched 200 at a time).
- Git status is a 3 px bar on the Name column. The status bar shows the branch.
- Marks: `Insert` or `Shift+Down`; they survive leaving and reopening a folder.
- `/` opens the quick filter (fuzzy match on names). Most other printable keys jump to a name; `j`, `k`, `g`, `G`, `v`
  and digits are vi-style keys.
- The command line splits with `shlex` and starts a program without a shell, so pipes and globs do not work.

## Tabs

`TabsPresenter` keeps one `PanePresenter` per tab; restored tabs load when first shown.

A locked tab cannot be closed. Tab lock, tab link and sync browsing (Ctrl+Shift+L) are implemented in `TabsPresenter.navigate_to` and
`ManagerPresenter.navigate_active`. `app.py` `_wire_pane` connects the pane's own signals (Enter, path bar, back, up)
straight to `PanePresenter`. So **opening a folder inside a pane ignores lock, link and sync browsing**. They apply to
navigation that goes through those two methods, such as the sidebar.

Tab titles are set only by `TabsPresenter`, so they do not follow such navigation either: a new or restored tab can have a
blank title.

## Side panels

Preview, AI, search, terminal and info panels replace the **opposite** pane. One overlay is open at a time; a panel can
be detached into its own window (`panel_manager.py`, `views/panel_coordinator.py`). `session.json` restores preview and
AI only, and an overlay reopens on the right. Splitter sizes are kept in `config.toml`.

The sidebar (Ctrl+B) fills Volumes, Bookmarks and Smart Folders. Its Recent and Tags sections stay empty.

The terminal (`views/terminal_panel.py`) pipes a shell through `QProcess`. It is not a terminal emulator.

## Preview

F3 or Space. `preview/presenter.py` `PreviewPresenter` asks `preview/registry.py` for the provider with the lowest
`priority` that accepts the file. A file whose first 512 bytes are over 30% control bytes goes to the hex view,
whatever its type. Buttons: Auto, Text, Hex, Raw, Log, Blame, Wrap, Tail; Log and Blame create their provider on demand.
Results are cached for 60 s.

| Content | Limit | Needs |
|---|---|---|
| Images | 50 MB | |
| Markdown | 200,000 bytes | |
| Code, JSON, XML, TOML tree | 512 KB | YAML tree needs `pyyaml` |
| Plain text | 256 KB | |
| CSV | 10 MB, 50 rows | |
| SQLite | 5 tables, 20 rows | |
| Zip and tar listing | 500 entries | |
| Hex | 4096 bytes | |
| PDF text | 50,000 characters | `pymupdf` or the `pdftotext` program |
| Notebooks | 4 MB | |
| Office files | 2 MB | `python-docx`, `openpyxl`, `python-pptx` |
| Audio tags | | `mutagen` |
| Video frame | | `ffmpeg` |
| Git diff of a changed file | | `git` |

**The binary sniff runs before the providers.** In Auto mode many JPEG, PNG and BMP files, SQLite databases, uncompressed
tar, small zip and WAV files show as hex, so their rows above do not apply. F11 uses the registry directly.

F11 (`views/fullscreen_viewer.py` `FullscreenViewer`) scales the first image in its constructor, before the window has its
full size, so the image opens very small. Moving to another file and back draws it at full size.

Script providers come from `preview_scripts/*.toml` in the config folder (`preview/providers/script.py`): `extensions`,
`command` with `%f`, `priority` (default 50), 5 s timeout. macOS Quick Look is the last resort before the file summary.

## Themes

`views/theme.py` `apply_theme` fills `themes/_base.qss.tmpl` with tokens from a TOML file: `dark`, `light`,
`catppuccin-mocha`, `high-contrast`, `colorblind-dark`, or your own in `themes/` under the config folder. `[meta]`
`inherits` names a parent. A plugin's `provide_theme` is asked first. With `follow_system_theme`, a change of the system
colour scheme switches to `dark` or `light`.

Settings lists only the built-in themes. Select your own with `theme` in `config.toml`; pressing OK in Settings replaces
it.

## Shortcuts

Window shortcuts are `QShortcut` objects in `app.py` and `views/main_window.py` `_setup_shortcuts`. Pane keys are in
`views/pane_view.py` `keyPressEvent`. Leader sequences start with `\`; they are registered in `app.py`, and `presenters/leader_handler.py` only matches them.

Traps:

- F2 opens the user menu from `.biome-menu.toml`. The context menu labels Rename with F2, but rename is F9.
- Ctrl+P is the command palette; Ctrl+Shift+P is the fuzzy file finder.
- Menu text binds nothing for Ctrl+Shift+Y (sync) and Ctrl+Shift+P (Plastic SCM).
- A `shortcut` in `commands.toml` or in a plugin's `CommandEntry` is a label only.
- In the OmniBar (Ctrl+Space; prefixes `@` `>` `:` `/` `~` `.`) only paths open. Choosing a command or a file-name
  result does nothing, because `app.py` connects `navigated` alone.

## Settings

`Config` is loaded and clamped in `config.py`; `views/settings_dialog.py` and `presenters/settings_presenter.py` edit
it, and `app.py` debounces saving by 300 ms.
AI keys, provider and Ollama settings, `serial_ops`, `global_hotkey` and `follow_system_theme` take effect after a restart.

Stored but not applied: `sync_browsing`, `file_type_colors`, `reduce_motion`, `high_contrast`, `toolbar_visible`,
`toolbar_actions`, `window_geometry`, `layout_profiles`. The preview animation follows the system's reduce-motion
setting. `global_hotkey` needs `pynput`, and folder watching needs `watchfiles` (the `perf` extra); without it panes
refresh on the timer.

## Git

`git/status_cache.py`, `git/worker.py`, `git/branch_ops.py`, `git/worktree_ops.py`, all through `git/run.py` `run_git`
(default 5 s timeout; branch switch and blame 10 s). From the window you can stage and unstage, switch branches and jump to a worktree. There is no commit or
stash dialog.
