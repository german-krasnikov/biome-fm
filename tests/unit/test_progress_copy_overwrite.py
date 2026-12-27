"""ProgressCopyCmd with Overwrite: the old file stays until the new one is complete."""
from __future__ import annotations

import os
import sys
import threading
import zipfile
from pathlib import Path

import pytest

from biome_fm.commands.copy_cmd import ProgressCopyCmd
from biome_fm.models.conflict_resolver import ConflictAction
from biome_fm.models.file_item import FileItem
from biome_fm.models.vfs import LocalVFS
from biome_fm.models.vfs_router import VFSRouter
from biome_fm.operations.task import Cancelled

NEW = b"new " * 100


def _write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def _copy(sources, dest_dir, *, vfs=None, cancel=None, report=lambda *_: None, **kwargs) -> None:
    kwargs.setdefault("strategy", ConflictAction.OVERWRITE)
    ProgressCopyCmd(
        sources, dest_dir, vfs or LocalVFS(), cancel or threading.Event(), report,
        chunk=16, **kwargs,
    ).execute()


def _failing_report(*_args) -> None:
    raise OSError("disk full")


def test_overwrite_leaves_only_the_new_file(tmp_path: Path) -> None:
    src = _write(tmp_path / "src" / "a.txt", NEW)
    if sys.platform != "win32":
        os.chmod(src, 0o640)
    dst = _write(tmp_path / "dst" / "a.txt", b"old").parent
    _copy([src], dst)
    assert (dst / "a.txt").read_bytes() == NEW
    if sys.platform != "win32":
        assert (dst / "a.txt").stat().st_mode & 0o777 == 0o640  # Windows does not preserve Unix modes
    assert (dst / "a.txt").stat().st_mtime == src.stat().st_mtime
    assert _names(dst) == ["a.txt"]


@pytest.mark.parametrize("folder", [False, True])
def test_cancel_keeps_the_old_file(tmp_path: Path, folder: bool) -> None:
    src = _write(tmp_path / "src" / "proj" / "a.txt", NEW)
    old = _write(tmp_path / "dst" / "proj" / "a.txt", b"old")
    cancel = threading.Event()
    sources, dest = ([src.parent], old.parent.parent) if folder else ([src], old.parent)
    with pytest.raises(Cancelled):
        _copy(sources, dest, cancel=cancel, report=lambda *_: cancel.set())
    assert old.read_bytes() == b"old"
    assert _names(old.parent) == ["a.txt"]


@pytest.mark.parametrize("folder", [False, True])
def test_failure_keeps_the_old_file(tmp_path: Path, folder: bool) -> None:
    src = _write(tmp_path / "src" / "proj" / "a.txt", NEW)
    old = _write(tmp_path / "dst" / "proj" / "a.txt", b"old")
    inode = old.stat().st_ino
    sources, dest = ([src.parent], old.parent.parent) if folder else ([src], old.parent)
    with pytest.raises(OSError, match="disk full"):
        _copy(sources, dest, report=_failing_report)
    assert old.read_bytes() == b"old"
    assert old.stat().st_ino == inode  # never touched, not restored from a copy
    assert _names(old.parent) == ["a.txt"]


def test_the_old_file_is_complete_while_the_copy_runs(tmp_path: Path) -> None:
    src = _write(tmp_path / "src" / "a.txt", NEW)
    old = _write(tmp_path / "dst" / "a.txt", b"old")
    seen: list[bytes] = []
    _copy([src], old.parent, report=lambda *_: seen.append(old.read_bytes()))
    assert seen[0] == b"old"
    assert seen[-1] == NEW


@pytest.mark.parametrize("folder", [False, True])
def test_a_checksum_mismatch_keeps_the_old_file(tmp_path: Path, monkeypatch, folder: bool) -> None:
    src = _write(tmp_path / "src" / "proj" / "a.txt", NEW)
    old = _write(tmp_path / "dst" / "proj" / "a.txt", b"old")

    def mismatch(self, src, dst):
        raise RuntimeError("Checksum mismatch")

    monkeypatch.setattr(ProgressCopyCmd, "_verify_file", mismatch)
    sources, dest = ([src.parent], old.parent.parent) if folder else ([src], old.parent)
    with pytest.raises(RuntimeError, match="mismatch"):
        _copy(sources, dest, verify=True)
    assert old.read_bytes() == b"old"
    assert _names(old.parent) == ["a.txt"]


def test_a_link_is_replaced_and_its_target_is_kept(tmp_path: Path) -> None:
    src = _write(tmp_path / "src" / "a.txt", NEW)
    other = _write(tmp_path / "other.txt", b"other")
    dst = tmp_path / "dst"
    dst.mkdir()
    (dst / "a.txt").symlink_to(other)
    _copy([src], dst)
    assert other.read_bytes() == b"other"
    assert not (dst / "a.txt").is_symlink()
    assert (dst / "a.txt").read_bytes() == NEW


def test_a_link_that_points_nowhere_is_a_conflict(tmp_path: Path) -> None:
    src = _write(tmp_path / "src" / "a.txt", NEW)
    dst = tmp_path / "dst"
    dst.mkdir()
    (dst / "a.txt").symlink_to(tmp_path / "missing")
    _copy([src], dst, strategy=ConflictAction.SKIP)
    assert (dst / "a.txt").is_symlink()
    assert not (tmp_path / "missing").exists()


def test_a_file_does_not_overwrite_a_folder(tmp_path: Path) -> None:
    src = _write(tmp_path / "src" / "a", NEW)
    inside = _write(tmp_path / "dst" / "a" / "b", b"old")
    with pytest.raises(IsADirectoryError, match="is a folder"):
        _copy([src], tmp_path / "dst")
    assert inside.read_bytes() == b"old"


def test_cancel_of_a_resumed_copy_keeps_the_first_part(tmp_path: Path) -> None:
    src = _write(tmp_path / "src" / "a.bin", NEW)
    part = _write(tmp_path / "dst" / "a.bin", NEW[:20])
    os.utime(part, (src.stat().st_mtime + 10,) * 2)
    cancel = threading.Event()
    with pytest.raises(Cancelled):
        _copy([src], part.parent, strategy=None, cancel=cancel, report=lambda *_: cancel.set())
    assert part.read_bytes() == NEW[:20]


# ── Sources from an archive or another backend ───────────────────────────────


@pytest.fixture()
def archive(tmp_path: Path) -> Path:
    path = tmp_path / "a.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("proj/a.txt", NEW)
    return path


def test_archive_file_replaces_the_old_one_when_complete(tmp_path: Path, archive: Path) -> None:
    old = _write(tmp_path / "dst" / "a.txt", b"old")
    if sys.platform != "win32":
        old.chmod(0o600)
    with pytest.raises(OSError, match="disk full"):
        _copy([archive / "proj" / "a.txt"], old.parent, vfs=VFSRouter(), report=_failing_report)
    assert old.read_bytes() == b"old"
    _copy([archive / "proj" / "a.txt"], old.parent, vfs=VFSRouter())
    assert old.read_bytes() == NEW
    if sys.platform != "win32":
        assert old.stat().st_mode & 0o777 == 0o600  # Windows does not preserve Unix modes
    assert _names(old.parent) == ["a.txt"]


def test_failed_archive_folder_keeps_the_existing_folder(tmp_path: Path, archive: Path) -> None:
    keep = _write(tmp_path / "dst" / "proj" / "keep.txt", b"keep")
    with pytest.raises(OSError, match="disk full"):
        _copy([archive / "proj"], tmp_path / "dst", vfs=VFSRouter(), report=_failing_report)
    assert keep.read_bytes() == b"keep"


class _Remote:
    """A source backend that breaks off after the first bytes."""

    def __init__(self, fail: bool) -> None:
        self._fail = fail

    def stat(self, path: Path) -> FileItem:
        return FileItem(name=path.name, path=path, is_dir=False, size=len(NEW), modified=5.0)

    def open_read(self, path: Path, offset: int = 0):
        import contextlib
        import io

        fail = self._fail

        class Stream(io.BytesIO):
            def read(self, size=-1):
                if fail and self.tell():
                    raise OSError("connection lost")
                return super().read(size)

        return contextlib.nullcontext(Stream(NEW[offset:]))


def test_lost_connection_keeps_the_old_file(tmp_path: Path) -> None:
    old = _write(tmp_path / "dst" / "a.txt", b"old")
    with pytest.raises(OSError, match="connection lost"):
        _copy([Path("/remote/a.txt")], old.parent, src_vfs=_Remote(fail=True))
    assert old.read_bytes() == b"old"
    _copy([Path("/remote/a.txt")], old.parent, src_vfs=_Remote(fail=False))
    assert old.read_bytes() == NEW
    assert old.stat().st_mtime == 5.0
    assert _names(old.parent) == ["a.txt"]


# ── Destinations that local file calls cannot reach ──────────────────────────


@pytest.mark.parametrize("dest", ["sftp:/host/dir", "s3://bucket/dir"])
def test_remote_destination_is_refused_before_anything_is_written(
    tmp_path: Path, monkeypatch, dest: str
) -> None:
    monkeypatch.chdir(tmp_path)  # a path without a leading slash would be created here
    src = tmp_path / "proj"
    _write(src / "a.txt", NEW)
    with pytest.raises(OSError, match="remote folder"):
        _copy([src], Path(dest), vfs=VFSRouter())
    assert _names(tmp_path) == ["proj"]


def test_archive_destination_is_refused(tmp_path: Path, archive: Path) -> None:
    src = _write(tmp_path / "b.txt", NEW)
    before = archive.read_bytes()
    for dest in (archive, archive / "proj"):
        with pytest.raises(OSError, match="archives are read-only"):
            _copy([src], dest, vfs=VFSRouter())
    assert archive.read_bytes() == before


def test_an_archive_file_can_be_copied(tmp_path: Path, archive: Path) -> None:
    dst = tmp_path / "dst"
    dst.mkdir()
    router = VFSRouter()
    _copy([archive], dst, vfs=router, src_vfs=router)
    assert (dst / "a.zip").read_bytes() == archive.read_bytes()
