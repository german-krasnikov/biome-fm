"""Sync presenter — pure Python, no Qt."""
from __future__ import annotations

import fnmatch
import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from biome_fm.commands.move_cmd import _is_inside
from biome_fm.commands.trash_cmd import TrashCmd
from biome_fm.models.file_item import FileItem
from biome_fm.models.vfs import VFSProtocol
from biome_fm.models.vfs_router import is_remote_path
from biome_fm.presenters.compare_presenter import CompareEntry, CompareStatus
from biome_fm.utils.format import shorten_list
from biome_fm.utils.replace_file import replace_when_complete

Direction = Literal["left_to_right", "right_to_left", "newer_wins"]

# Each tuple is (src_path, dest_dir); caller builds CopyCmd with VFS.
SyncPair = tuple[Path, Path]

_LEFT_TO_RIGHT = {CompareStatus.LEFT_ONLY, CompareStatus.NEWER_LEFT, CompareStatus.DIFF_SIZE}
_RIGHT_TO_LEFT = {CompareStatus.RIGHT_ONLY, CompareStatus.NEWER_RIGHT, CompareStatus.DIFF_SIZE}


@dataclass
class SyncOp:
    action: str  # "copy_left_to_right" | "copy_right_to_left" | "delete_orphan"
    src: Path
    dst: Path
    size: int = field(default=0)
    replaces: FileItem | None = None  # the item of this name in dst when the folders were compared
    replaces_newer: bool = False


def _copy_op(action: str, src: FileItem, dst_root: Path, old: FileItem | None) -> SyncOp:
    newer = old is not None and old.modified > src.modified
    return SyncOp(action, src.path, dst_root, src.size, old, newer)


def _excluded(name: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(name, p) for p in patterns)


def preview_sync(
    entries: list[CompareEntry],
    direction: Direction,
    left_root: Path,
    right_root: Path,
    exclude: list[str] | None = None,
    mirror: bool = False,
) -> list[SyncOp]:
    """Return planned SyncOp list without touching the filesystem."""
    excl = exclude or []
    ops: list[SyncOp] = []
    for e in entries:
        if excl and _excluded(e.name, excl):
            continue
        if e.status == CompareStatus.EQUAL:
            continue
        if direction == "left_to_right":
            if e.status in _LEFT_TO_RIGHT and e.left:
                ops.append(_copy_op("copy_left_to_right", e.left, right_root, e.right))
            elif mirror and e.status == CompareStatus.RIGHT_ONLY and e.right:
                ops.append(SyncOp("delete_orphan", e.right.path, right_root))
        elif direction == "right_to_left":
            if e.status in _RIGHT_TO_LEFT and e.right:
                ops.append(_copy_op("copy_right_to_left", e.right, left_root, e.left))
            elif mirror and e.status == CompareStatus.LEFT_ONLY and e.left:
                ops.append(SyncOp("delete_orphan", e.left.path, left_root))
        elif direction == "newer_wins":
            if e.status in (CompareStatus.LEFT_ONLY, CompareStatus.NEWER_LEFT) and e.left:
                ops.append(_copy_op("copy_left_to_right", e.left, right_root, e.right))
            elif e.status in (CompareStatus.RIGHT_ONLY, CompareStatus.NEWER_RIGHT) and e.right:
                ops.append(_copy_op("copy_right_to_left", e.right, left_root, e.left))
            elif e.status == CompareStatus.DIFF_SIZE and e.left and e.right:
                if e.left.modified >= e.right.modified:
                    ops.append(_copy_op("copy_left_to_right", e.left, right_root, e.right))
                else:
                    ops.append(_copy_op("copy_right_to_left", e.right, left_root, e.left))
    return ops


def build_sync_commands(
    entries: list[CompareEntry],
    direction: Direction,
    left_root: Path,
    right_root: Path,
    exclude: list[str] | None = None,
    mirror: bool = False,
) -> list[SyncPair]:
    """Return (src, dest_dir) pairs for copy ops only (delete_orphan excluded)."""
    return [
        (op.src, op.dst)
        for op in preview_sync(entries, direction, left_root, right_root, exclude=exclude, mirror=mirror)
        if op.action != "delete_orphan"
    ]


def folders_overlap(left: Path, right: Path) -> bool:
    """True if both are one folder, or one lies inside the other. A sync would copy into its source."""
    if is_remote_path(left) or is_remote_path(right):
        return left == right or left in right.parents or right in left.parents
    return _is_inside(left, right) or _is_inside(right, left)


def sync_question(ops: list[SyncOp]) -> str:
    """Say what the planned operations do to existing files."""
    copies = [op for op in ops if op.action != "delete_orphan"]
    deletes = [op.src for op in ops if op.action == "delete_orphan"]
    counts = [
        ("Items to copy", len(copies), []),
        ("Of these, replace an existing file", sum(op.replaces is not None for op in copies), []),
    ]
    named = [
        ("Of these, replace a NEWER file", [op.src.name for op in copies if op.replaces_newer]),
        ("Items to move to the trash", [p.name for p in deletes if not is_remote_path(p)]),
        ("Remote items to be deleted for good", [p.name for p in deletes if is_remote_path(p)]),
    ]
    counts += [(what, len(names), names) for what, names in named]
    lines: list[str] = []
    for what, n, names in counts:
        if n:
            lines += [f"{what}: {n}", *(f"    {name}" for name in shorten_list(names, 5))]
    return "\n".join(lines)


@dataclass
class SyncResult:
    failed: list[str] = field(default_factory=list)  # "name (reason)"
    nothing_deleted: bool = False  # deletions were planned, but a copy failed


def run_sync(ops: list[SyncOp], vfs: VFSProtocol) -> SyncResult:
    """Carry out the operations, copies first. If a copy fails, nothing is deleted."""
    result = SyncResult()
    copies = [op for op in ops if op.action != "delete_orphan"]
    deletes = [op for op in ops if op.action == "delete_orphan"]

    def attempt(op: SyncOp, action: Callable[[SyncOp, VFSProtocol], None]) -> None:
        try:
            action(op, vfs)
        except Exception as exc:  # remote and trash backends raise their own error types
            result.failed.append(f"{op.src.name} ({str(exc) or type(exc).__name__})")

    for op in copies:
        attempt(op, _sync_copy)
    if result.failed:
        result.nothing_deleted = bool(deletes)
        return result
    for op in deletes:
        attempt(op, _sync_delete)
    return result


def _sync_delete(op: SyncOp, vfs: VFSProtocol) -> None:
    if is_remote_path(op.src):
        vfs.delete(op.src)
    else:
        TrashCmd([op.src]).execute()


def _sync_copy(op: SyncOp, vfs: VFSProtocol) -> None:
    dst = op.dst / op.src.name
    if is_remote_path(dst):
        vfs.copy(op.src, dst)
        return
    if op.replaces is None and os.path.lexists(dst):
        # It appeared later, or its name differs only in letter case.
        raise OSError("something with this name exists there")
    if op.replaces is not None and _changed(op.replaces, dst):
        raise OSError("the file there was changed after the folders were compared")
    left_out: list[str] = []
    with replace_when_complete(dst) as tmp:
        try:
            vfs.copy(op.src, tmp)
        except shutil.Error as exc:  # copytree goes on after an error and lists them at the end
            if op.replaces is not None or not tmp.is_dir():
                raise
            left_out = [os.path.relpath(src, op.src) for src, _dst, _why in exc.args[0]]
        if op.replaces is not None and tmp.is_dir() != op.replaces.is_dir:
            raise OSError("a file and a folder have this name")
    if left_out:
        raise OSError(f"copied, except: {', '.join(shorten_list(left_out, 20))}")


def _changed(old: FileItem, dst: Path) -> bool:
    try:
        st = os.lstat(dst)
    except (FileNotFoundError, NotADirectoryError):
        return False
    return not old.is_dir and (st.st_size, st.st_mtime) != (old.size, old.modified)
