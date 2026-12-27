"""Move command — move to dest dir."""
from __future__ import annotations

import os
import shutil
import stat
import unicodedata
import uuid
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from biome_fm.commands.base import Command
from biome_fm.models.conflict_resolver import ConflictAction, ConflictResolver, auto_rename
from biome_fm.models.vfs import VFSProtocol
from biome_fm.models.vfs_router import is_remote_path
from biome_fm.operations.task import Cancelled


def _same_file(a: Path, b: Path) -> bool:
    """Compare files, not spellings: links and letter case do not matter. False if one is missing."""
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _is_inside(path: Path, folder: Path) -> bool:
    """True when path is folder itself or lies below it."""
    real = path.resolve()
    return any(_same_file(p, folder) for p in (real, *real.parents))


_EntryId = tuple[int | str, ...]


def _entry_id(path: Path) -> _EntryId | None:
    """Identity of a directory entry, None if it is missing. A link is not its target.

    Hard links share an inode, so everything but a folder also needs its folder and its name.
    """
    try:
        st = os.lstat(path)
        if stat.S_ISDIR(st.st_mode):
            return st.st_dev, st.st_ino
        folder = os.stat(path.parent)
    except OSError:
        return None
    name = unicodedata.normalize("NFC", path.name).casefold()
    return st.st_dev, st.st_ino, folder.st_dev, folder.st_ino, name


def _leads_to(link: Path, dst: Path) -> bool:
    """True when link points at dst or into it, directly or through other links."""
    goal = _entry_id(dst)
    for _ in range(40):  # the system gives up on longer chains as well
        if not link.is_symlink():
            return False
        link = link.parent / os.readlink(link)
        real = link.parent.resolve() / link.name
        if any(_entry_id(p) == goal for p in {link, *link.parents, real, *real.parents}):
            return True
    return False


class _Unmoved:
    """The selected items that are still in their old place. An overwrite must not remove them."""

    def __init__(self, sources: list[Path]) -> None:
        self._ids = {src: self._ids_of(src) for src in sources if os.path.lexists(src)}
        self._count = Counter(i for ids in self._ids.values() for i in ids)

    @staticmethod
    def _ids_of(src: Path) -> set[_EntryId]:
        """The item itself and every folder above it."""
        entry = src.parent.resolve() / src.name
        found = {_entry_id(p) for p in (entry, *entry.parents)}
        return {i for i in found if i is not None}

    def release(self, src: Path) -> None:
        self._count.subtract(self._ids.pop(src, set()))

    def would_lose(self, dst: Path) -> bool:
        dst_id = _entry_id(dst)
        return dst_id is not None and self._count[dst_id] > 0


class MoveCmd(Command):
    def __init__(self, sources: list[Path], dest_dir: Path, vfs: VFSProtocol) -> None:
        self._sources = sources
        self._dest_dir = dest_dir
        self._vfs = vfs

    def execute(self) -> None:
        for src in self._sources:
            dst = self._dest_dir / src.name
            self._vfs.move(src, dst)

    @property
    def description(self) -> str:
        n = len(self._sources)
        return f"Move {n} item{'s' if n != 1 else ''}"

    def preview(self) -> list[str]:
        return [f"Move {s.name}  →  {(self._dest_dir / s.name).as_posix()}" for s in self._sources]


class ProgressMoveCmd(Command):
    """Move with progress reporting and cancel support."""

    def __init__(
        self,
        sources: list[Path],
        dest_dir: Path,
        vfs: VFSProtocol,
        cancel: object,  # threading.Event
        report: Callable[..., None],
        conflict_resolver: ConflictResolver | None = None,
    ) -> None:
        self._sources = sources
        self._dest_dir = dest_dir
        self._vfs = vfs
        self._cancel = cancel
        self._report = report
        self._resolver = conflict_resolver

    def execute(self) -> None:
        leftovers: list[str] = []  # old versions that were replaced but could not be deleted
        if isinstance(self._resolver, ConflictResolver):
            self._resolver.reset()  # a repeated run asks again
        try:
            self._move_all(leftovers)
        except Exception as exc:
            if not leftovers:
                raise
            raise OSError(
                f"{str(exc) or 'Cancelled'}. "
                f"Old versions that could not be deleted: {', '.join(leftovers)}"
            ) from exc
        if leftovers:
            raise OSError(
                f"The move is complete, but old versions could not be deleted: {', '.join(leftovers)}"
            )

    def _move_all(self, leftovers: list[str]) -> None:
        total = len(self._sources)
        in_place = [
            src.parent == self._dest_dir or _same_file(src.parent, self._dest_dir)
            for src in self._sources
        ]
        if in_place and all(in_place):
            raise shutil.SameFileError(
                "Source and destination are the same folder. Nothing was moved."
            )
        unmoved: _Unmoved | None = None  # built at the first overwrite
        arrived: set[_EntryId | None] = set()
        for i, src in enumerate(self._sources):
            if self._cancel.is_set():
                raise Cancelled()
            if in_place[i]:
                self._report(i + 1, total, 0, 0, src.name)
                continue
            self._check_source(src)
            dst = self._dest_dir / src.name
            overwrite = False
            if os.path.lexists(dst) and self._resolver is not None:
                action = self._resolver.ask(src, dst)
                if action in (ConflictAction.SKIP, ConflictAction.SKIP_ALL):
                    continue
                if action == ConflictAction.CANCEL:
                    raise Cancelled()
                if action == ConflictAction.RENAME:
                    dst = auto_rename(dst)
                elif action in (ConflictAction.OVERWRITE, ConflictAction.OVERWRITE_ALL):
                    overwrite = True
            if overwrite:
                if _entry_id(dst) in arrived:
                    raise OSError(
                        f"Cannot overwrite '{dst.name}': several of the items you are moving "
                        "have this name"
                    )
                unmoved = unmoved or _Unmoved(self._sources)
                if unmoved.would_lose(dst):
                    raise OSError(
                        f"Cannot overwrite '{dst.name}': it is, or contains, an item you are moving"
                    )
                if _leads_to(src, dst):
                    raise OSError(f"Cannot overwrite '{dst.name}': the link you are moving leads to it")
                leftovers += self._replace(src, dst)
            else:
                self._move(src, dst)
            if unmoved is not None:
                unmoved.release(src)
            arrived.add(_entry_id(dst))
            self._report(i + 1, total, 0, 0, src.name)

    def _check_source(self, src: Path) -> None:
        """Refuse before anything is touched. Remote sources do not exist locally and pass."""
        if is_remote_path(src) != is_remote_path(self._dest_dir):
            raise OSError(
                f"Cannot move '{src.name}' to '{self._dest_dir}': "
                "moving between a local and a remote folder is not supported"
            )
        if not is_remote_path(src) and not os.path.lexists(src):
            raise FileNotFoundError(f"'{src.name}' is missing or inaccessible")
        if src.is_dir() and not src.is_symlink() and _is_inside(self._dest_dir, src):
            raise OSError(f"Cannot move '{src.name}' into itself")
        if os.path.lexists(src) and not os.access(src.parent, os.W_OK):
            # The move would copy the item, empty the original and then fail to remove it.
            raise PermissionError(f"Cannot move '{src.name}': its folder is read-only")

    def _move(self, src: Path, dst: Path) -> None:
        existed = os.path.lexists(dst)
        try:
            self._vfs.move(src, dst)
        except Exception as exc:
            if existed or not os.path.lexists(dst):
                raise
            raise OSError(
                f"{exc}. The move of '{src.name}' stopped halfway: "
                "check both folders before you try again"
            ) from exc

    def _replace(self, src: Path, dst: Path) -> list[str]:
        """Move src over dst. The old dst is removed only after the new one has arrived.

        Returns the name of the old version if it could not be deleted.
        """
        aside = dst.with_name(f".biome_bak_{uuid.uuid4().hex}.tmp")
        dst.rename(aside)
        try:
            self._move(src, dst)
        except Exception as exc:
            if not os.path.lexists(dst):
                aside.rename(dst)
                raise
            # Halfway: the source may be incomplete, so delete neither version.
            raise OSError(f"{exc}. The old '{dst.name}' is now '{self._keep(aside, dst)}'") from exc
        if not os.path.lexists(dst):
            aside.rename(dst)
            raise OSError(f"'{src.name}' did not arrive in {dst.parent}. The old version is back")
        try:
            if aside.is_symlink():
                aside.unlink()
            else:
                self._vfs.delete(aside)
        except OSError:
            return [self._keep(aside, dst)]
        return []

    @staticmethod
    def _keep(aside: Path, dst: Path) -> str:
        """Give the old version a visible name next to dst and return it."""
        kept = auto_rename(dst)
        try:
            aside.rename(kept)
        except OSError:  # a very long name has no room for a number
            return aside.name
        return kept.name

    @property
    def description(self) -> str:
        n = len(self._sources)
        return f"Move {n} item{'s' if n != 1 else ''}"
