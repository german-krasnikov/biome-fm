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

- **Writing across backends is refused.** `VFSRouter.move` and `copy` raise `OSError` when source and destination belong
  to different backends, for example local and remote, or two servers. Copying out of an archive to a local folder works.
  `provide_vfs` may return a new object per call, so two plugin backends of one type count as the same backend.
- `ProgressCopyCmd` writes through local file calls, so it refuses every remote or archive destination before it writes
  (`_refuse_non_local`). `ProgressMoveCmd` refuses a move between local and remote without a connection attempt.
- A copy inside one remote server reaches the backend's own `copy`. `FsspecVFS.copy` and `RcloneVFS.copy` treat one side
  as a local path there, so it does not work. Only sync can get there.
- Copying a single file out of an archive works. Copying a folder out fails: `ManagerPresenter._start_op` treats the
  router as a remote source, which bypasses the archive branch in `ProgressCopyCmd`.
- An archive **file** can be copied, moved, renamed and deleted like any file (`VFSRouter._resolve_entry`). Reading it
  (`listdir`, `stat`, `read_bytes`) opens the archive, and paths inside it are read-only.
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
| Compress (creates zip), Extract Here | `ArchiveCmd`, `ExtractCmd` | UI thread |
| Permissions, checksums, tags, quarantine flag | `ChmodCmd`, `ChecksumCmd`, `TagCmd`, `RemoveQuarantineCmd` | UI thread or dialog |
| Git stage, unstage | `commands/git_stage.py` | UI thread |

A new version is written to a hidden sibling, `.biome_tmp_*.tmp`, which takes the place of the old file when it is
complete (`utils/replace_file.py` `replace_when_complete`). Copy with Overwrite, Compress and sync use it. The hidden file
stays if the app is killed in between.

- **New File** refuses a taken name (`views/new_file_dialog.py`).
- **Compress** asks before it replaces an archive (`views/archive_dialogs.py`); `ArchiveCmd` refuses an existing target
  unless `overwrite=True`. A failure keeps the old archive. The archive leaves out itself and its temporary file, and it
  cannot replace an archive that is one of the selected items. Two selected items with the same name are refused. A zip
  gets an entry for every folder, so empty ones are kept. Inside a selected folder, links to folders and links that point
  nowhere are left out of a zip without a message.
- **Extract Here** unpacks into a hidden folder inside the destination, then moves the files into place. A damaged archive
  changes nothing. If files exist already, a dialog offers Replace, Skip and Cancel; `ExtractCmd` raises
  `ExtractConflictError` by default. Existing folders are merged, also through an existing link that stays inside the
  destination. A link in the archive counts as a file and can replace a link, also one to a folder. A file never replaces
  a folder or the other way round. Names that cannot be placed, for example a locked file, are left out, the rest is
  extracted, and a message names up to 20 of them. Names that leave the folder are rejected (`_validate_zip_names`, tar
  `filter="data"`), and nothing is written through an existing link that leads out of the folder.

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

`views/editor_dialog.py`, `presenters/editor_presenter.py`.

- Editable: UTF-8, UTF-8 with BOM, UTF-16 with BOM. Everything else opens read-only with a note: other encodings, NUL
  characters, a path that is no local file, and characters that Qt would change, such as U+2029.
- A save keeps encoding, BOM and line ends. Mixed line ends become the most frequent kind once the text was changed; an
  unchanged text is saved byte for byte.
- It writes in place, so permissions, links, hard links and extended attributes stay. A copy named `.biome_bak_*.tmp`
  exists during the write and is restored if the write fails. If that fails too, the message names the copy.
- If the content on disk differs from what was opened, it asks before overwriting. A failed save shows a message and the
  dialog stays open with the text.

## Confirm, conflict, cancel, verify

- `views/confirm_dialog.py` shows the destination and up to 5 source paths.
- A name clash opens `views/conflict_dialog.py`: Overwrite, Overwrite All, Skip, Skip All, Rename, Cancel. Enter picks
  Overwrite. If nobody answers within 30 s the worker cancels (`models/conflict_resolver.py`).
- **Copy, overwrite:** an existing folder is merged. Each replaced file, also inside a merged folder, stays until its new
  version is complete and, if asked for, verified. An existing link is replaced, not written through. A file does not
  replace a folder.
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
- Cancel of a copy removes the new file being written, or the whole folder if the copy created it. A file that was to be
  replaced keeps its old content. Finished items stay.
- "Verify checksum after copy" compares SHA-256 for local file copies. A mismatch raises `RuntimeError` and stops the
  operation. A new top-level file keeps the bad copy; an overwritten one keeps its old content; a new folder is removed.

## Delete paths

| Trigger | Result | Asks first |
|---|---|---|
| `Delete` key | System trash | No |
| F6, then Overwrite | Removes the old destination after the move succeeded | Conflict dialog only |
| F8, Shift+Delete, context menu Delete, sentence dialog | Permanent | Yes |
| Duplicate finder, delete button (`views/duplicate_panel.py`) | System trash, every copy but the first found, in every group | Yes |
| Sync with "Delete files not in source" | System trash; permanent on a remote server | Yes |
| Temp Files, "Delete >7 days" | Permanent. Files and folders among the listed system temp entries; a folder only if nothing inside is younger | Yes |
| Temp Files, "Delete All" | Permanent. The listed entries (at most 200) | Yes |

The duplicate finder ignores symlinks and empty files and counts hard links of one file once. It does not enter `.git`,
`.hg`, `.svn`, `*.app`, `*.framework`, `*.bundle` and `*.photoslibrary` folders, because removing single files breaks
them. That does not apply to the folder you start in. Directly before a file goes to the trash,
`presenters/duplicate_presenter.py` `trash_duplicates` compares it byte by byte with the kept one and skips it if they
differ or are the same file. A message names up to 20 skipped files.

## Sync

Tools, Synchronize Directories (`views/sync_dialog.py`, `app.py` `_open_sync_dialog`). It compares the top level of the two
panes by name, size and time (`presenters/compare_presenter.py`). The Preview buttons list the planned operations
(`presenters/sync_presenter.py` `preview_sync`). Folders with the same name count as equal; it does not look into
them. "Include subdirectories" is read by nothing.

The Sync buttons refuse two folders that are the same or lie inside each other (`folders_overlap`). Then they ask once,
with the number of copies, replaced files, replaced newer files and deletions, and up to five names of the last two
(`sync_question`). `run_sync` works on the UI thread:

- Copies come first. If one fails, nothing is deleted, and the message says so.
- A file that changed in the destination after the comparison is not replaced, nor is one that has the same name there
  but was not in the comparison, such as `photo.jpg` for `Photo.jpg` on macOS.
- A new folder in which some files cannot be copied, for example a dead link, stays without them. It counts as failed.
- A message names up to 20 items that failed. The list is compared again, and what the user unticked stays unticked.

## Search

Ctrl+Shift+F (`views/search_dialog.py`, `presenters/search_presenter.py`).

- Modes: wildcard, regex, content, content regex. `;` separates wildcard patterns.
- Scopes: subtree, current folder, selected files, both panes, duplicate names.
- Options: case, whole word, context lines, excluded folders, size and date filters, saved templates.
- Search does not descend into archive files it finds. It works inside an archive you have opened.
