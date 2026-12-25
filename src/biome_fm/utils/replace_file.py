"""Put a new version in place of an old one only when it is complete."""
from __future__ import annotations

import contextlib
import os
import shutil
import stat
import uuid
from collections.abc import Iterator
from pathlib import Path

_LOCKED = stat.UF_IMMUTABLE | stat.UF_APPEND


def temp_sibling(dst: Path) -> Path:
    """A free hidden name next to dst, so that a rename stays on one file system."""
    return dst.with_name(f".biome_tmp_{uuid.uuid4().hex}.tmp")


def _unlock(path: Path) -> int:
    """Clear the macOS "Locked" flag, which blocks a rename. Return the old flags if it was set."""
    flags = getattr(os.lstat(path), "st_flags", 0)
    if not flags & _LOCKED:
        return 0
    os.chflags(path, flags & ~_LOCKED, follow_symlinks=False)
    return flags


def _remove(path: Path) -> None:
    with contextlib.suppress(OSError):
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            _unlock(path)
            path.unlink()


@contextlib.contextmanager
def replace_when_complete(dst: Path) -> Iterator[Path]:
    """Yield a temporary sibling of dst to write to. It takes the place of dst if the block succeeds.

    If the block fails, the temporary file or folder is removed and dst is not touched.
    """
    tmp = temp_sibling(dst)
    try:
        yield tmp
        flags = _unlock(tmp)
        os.replace(tmp, dst)
    except BaseException:
        _remove(tmp)
        raise
    if flags:
        os.chflags(dst, flags, follow_symlinks=False)
