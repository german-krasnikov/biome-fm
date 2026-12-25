# File operations

Paths without a leading folder are under `src/biome_fm/`. Index: [README.md](README.md).

## Backends

`models/vfs_router.py` `VFSRouter` picks a backend per path, in this order: a plugin's `provide_vfs`, a URI scheme, an
archive file among the path's parents, the local disk. `models/vfs.py` defines `ReadableVFS` (`listdir`, `stat`,
`read_bytes`, `exists`) and `WritableVFS` (adds `copy`, `move`, `delete`, `mkdir`). Remote listings are cached for 30 s
(`models/remote_cache.py`).

| Backend | State |
|---|---|
| Local (`LocalVFS`) | Works. `move` refuses an existing destination |
| `.zip`, `.tar`, `.tar.gz`, `.tar.bz2`, `.tar.xz` (`ArchiveVFS`) | Read-only; a write raises `VFSReadOnlyError` |
| `sftp://`, `ssh://` (`models/sftp_vfs.py`) | Cannot connect: `paramiko` is not a dependency, no known-hosts file is loaded and `RejectPolicy` rejects every host |
| `rclone://remote:path` (`models/rclone_vfs.py`) | Needs the `rclone` program. Not verified against a remote |
| `ftp://` (`models/fsspec_vfs.py`) | Raises `TypeError`: the host is not passed to fsspec |
| `s3://`, `webdav://` | Need `s3fs` or `webdav4`, which are not dependencies. Not verified |

Limits of the router and panes:

- **A move into a remote pane writes locally.** `LocalVFS.move` receives the path part of the remote URL, so the file
  lands in a local folder with that name and leaves its source. A copy into a remote pane fails.
- A copy or move writes through local file calls, so it cannot write into an archive either.
- Copying a single file out of an archive works. Copying a folder out fails: `ManagerPresenter._start_op` treats the
  router as a remote source, which bypasses the archive branch in `ProgressCopyCmd`.
- **Archive files cannot be moved, renamed or deleted.** The router treats a path that ends in an archive extension as the
  inside of the archive, so `move` and `delete` raise `VFSReadOnlyError`. Copying the file works.
- An archive inside an archive is not browsable.
- A tar name with another dot, such as `release-1.2.tar.gz`, is not recognised by the router.
- The `extra_archive_extensions` hook changes the router only. `ArchiveVFS` reads zip and tar formats, and
  `PanePresenter` ignores the extra extensions.

Saved SSH and cloud profiles feed the quick-connect bar as URLs. SSH key and jump-host fields are not passed on.

## Commands

| Operation | Command | Runs on |
|---|---|---|
| Copy, move | `ProgressCopyCmd`, `ProgressMoveCmd` (`commands/copy_cmd.py`, `commands/move_cmd.py`) | `OpQueue` |
| Delete permanently | `DeleteCmd` | UI thread |
| Delete to trash | `TrashCmd` (`send2trash`) | UI thread |
| Rename, batch rename | `RenameCmd`, `MultiRenameCmd` | UI thread |
| Rename in `$EDITOR` (Ctrl+Shift+R) | `EditorRenameCmd` | UI thread, waits for the editor; `$EDITOR`, default `vi`; `editor_cmd` is not used |
| New folder, new file | `MkdirCmd`, `NewFileCmd` | UI thread |
| Compress (creates zip), Extract Here | `ArchiveCmd`, `ExtractCmd` (rejects zip-slip names; tar `filter="data"`) | UI thread |
| Permissions, checksums, tags, quarantine flag | `ChmodCmd`, `ChecksumCmd`, `TagCmd`, `RemoveQuarantineCmd` | UI thread or dialog |
| Git stage, unstage | `commands/git_stage.py` | UI thread |

These overwrite without asking:

- `NewFileCmd` does not check for an existing file: New File with a taken name empties it.
- Compress replaces an archive of the same name. A failed Compress deletes the target archive.
- Extract Here overwrites files in the current folder.

`ChecksumCmd` falls back silently: `xxhash` to MD5 and `blake3` to SHA-256 when the `perf` extra is absent.

## Ways to start a copy or move

All of them pass `ManagerPresenter._start_op`: confirm dialog, `before_file_operation` veto, queue.

| Entry | Call |
|---|---|
| F5, F6 (destination dialog first) | `copy_to`, `move_to` |
| Drag and drop, paste, sentence dialog | `drop_files` |
| Ctrl+. | `repeat_last` |

`drop_files` differs from F5 and F6:

- It resolves symlinks first, so it copies or moves **the target**, and a moved link is left dangling.
- It silently skips sources that do not exist, and does nothing when none is left. It is for local paths.

Clipboard keys (Ctrl+C, Ctrl+X, Ctrl+V) use `models/clipboard_service.py`, inside the app only. Internal drags carry
`application/x-biome-fm-paths`; Shift or Alt on drop means move (`views/pane_view.py` `_MOVE_MODS`).

## Built-in editor (F4)

`views/editor_dialog.py`, `presenters/editor_presenter.py`. Ctrl+S writes a temporary file and puts it in place of the
original. The result is UTF-8 with LF line ends, bytes that were not UTF-8 are replaced, the mode becomes 0600, and a
symlink turns into a regular file. Do not save binary files, scripts or links with it.

## Confirm, conflict, cancel, verify

- `views/confirm_dialog.py` shows the destination and up to 5 source paths.
- A name clash opens `views/conflict_dialog.py`: Overwrite, Overwrite All, Skip, Skip All, Rename, Cancel. Enter picks
  Overwrite. If nobody answers within 30 s the worker cancels (`models/conflict_resolver.py`).
- **Copy, overwrite:** an existing folder is merged. A top-level file is backed up and restored if the copy fails. After
  success the backup, `.biome_bak_*.tmp`, stays in the destination folder.
- **Move into the same folder:** `ProgressMoveCmd` moves nothing and raises `SameFileError`. When only some items are
  already in the destination, it skips those. Folders are compared with `os.path.samefile`, so links and letter case do
  not matter.
- **Move, overwrite:** the old destination is renamed to `.biome_bak_*.tmp`, the item is moved, then the backup is
  deleted. If the move fails or the item does not arrive, the old version comes back. If the move stops halfway, both
  versions stay and the old one gets a free name such as `proj_1`. A backup that cannot be deleted gets such a name too:
  the other items are still moved, and the error at the end names it. The backup keeps its hidden name if the app is
  killed in between, or if the file name is too long for a number. For a folder, a successful overwrite deletes files
  that existed only in the old one.
- **Refused moves:** a folder into itself, an item in a folder that is not writable, an overwrite that would remove an
  item of the same operation (`_Unmoved`), and a link over an entry it leads to (`_leads_to`). The operation stops
  there; items before it are already moved.
- Cancel removes the file being written, or the whole folder if the copy created it. Inside a merged folder, the file
  being written can be an existing destination file, which has no backup. Finished items stay.
- "Verify checksum after copy" compares SHA-256 for local file copies. A mismatch raises `RuntimeError` and stops the
  operation. A new top-level file keeps the bad copy; an overwritten one is restored; a new folder is removed.

## Delete paths

| Trigger | Result | Asks first |
|---|---|---|
| `Delete` key | System trash | No |
| F6, then Overwrite | Removes the old destination after the move succeeded | Conflict dialog only |
| F8, Shift+Delete, context menu Delete, sentence dialog | Permanent | Yes |
| Duplicate finder, delete button (`app.py` `_open_dup_finder`) | Unlinks every copy but the first found, in every group. A symlink counts as a copy of its target, so the kept path can be a link to a deleted file | No |
| Sync with "Delete files not in source" | Permanent | No |
| Temp Files, "Delete >7 days" | Removes old files and folders among the listed system temp entries | No |
| Temp Files, "Delete All" | Removes the listed entries (at most 200) | Yes |

## Sync

Tools, Synchronize Directories (`views/sync_dialog.py`, `app.py` `_open_sync_dialog`). It compares the top level of the two
panes by name, size and time (`presenters/compare_presenter.py`). The Preview buttons list the planned operations
(`presenters/sync_presenter.py` `preview_sync`). The Sync buttons act at once, on the UI thread, overwrite without
asking and ignore `OSError`. "Include subdirectories" is read by nothing.

## Search

Ctrl+Shift+F (`views/search_dialog.py`, `presenters/search_presenter.py`).

- Modes: wildcard, regex, content, content regex. `;` separates wildcard patterns.
- Scopes: subtree, current folder, selected files, both panes, duplicate names.
- Options: case, whole word, context lines, excluded folders, size and date filters, saved templates.
- Search does not descend into archive files it finds. It works inside an archive you have opened.
