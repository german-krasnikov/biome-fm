"""VFS protocol and local filesystem implementation."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

try:
    import pwd as _pwd
    def _owner(uid: int) -> str:
        try:
            return _pwd.getpwuid(uid).pw_name
        except KeyError:
            return str(uid)
except ImportError:
    def _owner(uid: int) -> str:  # type: ignore[misc]
        return str(uid)
from typing import Protocol, runtime_checkable

from biome_fm.models.file_item import FileItem


def _readlink(path: str) -> Path | None:
    try:
        return Path(os.readlink(path))
    except OSError:
        return None


class VFSReadOnlyError(OSError):
    """Raised when a write op is attempted on a read-only VFS."""


@runtime_checkable
class ReadableVFS(Protocol):
    """Minimal contract: browse + read."""
    def listdir(self, path: Path) -> list[FileItem]: ...
    def stat(self, path: Path) -> FileItem: ...
    def read_bytes(self, path: Path) -> bytes: ...
    def exists(self, path: Path) -> bool: ...


@runtime_checkable
class WritableVFS(ReadableVFS, Protocol):
    """Full contract: read + write."""
    def copy(self, src: Path, dst: Path) -> None: ...
    def move(self, src: Path, dst: Path) -> None: ...
    def delete(self, path: Path) -> None: ...
    def mkdir(self, path: Path) -> None: ...


# Backward compatibility alias
VFSProtocol = WritableVFS


class LocalVFS:
    def listdir(self, path: Path) -> list[FileItem]:
        items = []
        for entry in os.scandir(path):
            try:
                st = entry.stat(follow_symlinks=False)
                items.append(FileItem(
                    name=entry.name,
                    path=Path(entry.path),
                    is_dir=entry.is_dir(),
                    size=st.st_size if not entry.is_dir() else 0,
                    modified=st.st_mtime,
                    is_symlink=entry.is_symlink(),
                    symlink_target=_readlink(entry.path) if entry.is_symlink() else None,
                    is_broken=entry.is_symlink() and not Path(entry.path).exists(),
                    atime=st.st_atime,
                    ctime=st.st_ctime,
                    owner=_owner(st.st_uid),
                ))
            except OSError:
                continue
        return items

    def stat(self, path: Path) -> FileItem:
        st = path.stat()
        return FileItem(
            name=path.name, path=path, is_dir=path.is_dir(),
            size=st.st_size, modified=st.st_mtime,
        )

    def read_bytes(self, path: Path) -> bytes:
        return path.read_bytes()

    def copy(self, src: Path, dst: Path) -> None:
        if src.is_dir():
            shutil.copytree(src, dst)
        else:
            try:
                same = os.path.samefile(src, dst)
            except OSError:
                same = False  # no dst yet, or copy2 reports the real error
            if same:
                raise shutil.SameFileError(f"{src!r} and {dst!r} are the same file")
            shutil.copy2(src, dst)

    def move(self, src: Path, dst: Path, *, overwrite: bool = False) -> None:
        if not overwrite:
            try:
                # The same entry under another letter case is a rename. A link and its target are
                # two entries: moving the link over the target would destroy the only real file.
                taken = not os.path.samestat(os.lstat(src), os.lstat(dst))
            except FileNotFoundError:
                taken = False  # dst is free, or src is missing and shutil.move will say so
            if taken:
                raise FileExistsError(f"'{dst.name}' already exists")
        shutil.move(str(src), str(dst))

    def delete(self, path: Path) -> None:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()

    def mkdir(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)

    def exists(self, path: Path) -> bool:
        return path.exists()
