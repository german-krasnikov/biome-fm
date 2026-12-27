"""Tests for VFSRouter — transparent dispatch by path type."""
from __future__ import annotations

import zipfile
import sys
from pathlib import Path

import pytest

from biome_fm.models.archive_vfs import ArchiveVFS
from biome_fm.models.vfs_router import VFSRouter, is_remote_path


@pytest.fixture
def zip_archive(tmp_path: Path) -> Path:
    archive = tmp_path / "test.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("inside.txt", "content")
        zf.writestr("sub/child.txt", "nested")
    return archive


def test_plain_dir_uses_local(tmp_path: Path) -> None:
    (tmp_path / "afile.txt").write_text("hi")
    router = VFSRouter()
    items = router.listdir(tmp_path)
    assert any(i.name == "afile.txt" for i in items)


def test_zip_path_uses_archive(zip_archive: Path) -> None:
    router = VFSRouter()
    items = router.listdir(zip_archive)
    assert any(i.name == "inside.txt" for i in items)


def test_nested_path_same_cache(zip_archive: Path) -> None:
    router = VFSRouter()
    router.listdir(zip_archive)
    router.listdir(zip_archive / "sub")
    assert len(router._cache) == 1
    assert isinstance(router._cache[zip_archive], ArchiveVFS)


def test_parent_of_archive_uses_local(zip_archive: Path) -> None:
    router = VFSRouter()
    items = router.listdir(zip_archive.parent)
    assert any(i.name == zip_archive.name for i in items)


def test_copy_from_archive_extracts(zip_archive: Path, tmp_path: Path) -> None:
    router = VFSRouter()
    out = tmp_path / "out.txt"
    router.copy(zip_archive / "inside.txt", out)
    assert out.exists()


def test_exists_inside_archive(zip_archive: Path) -> None:
    router = VFSRouter()
    assert router.exists(zip_archive / "inside.txt") is True
    assert router.exists(zip_archive / "ghost.txt") is False


def test_stat_inside_archive(zip_archive: Path) -> None:
    router = VFSRouter()
    item = router.stat(zip_archive / "inside.txt")
    assert item.name == "inside.txt"
    assert item.is_dir is False


def test_tar_gz_treated_as_archive(tmp_path: Path) -> None:
    """Compound suffix .tar.gz must be found as archive root."""
    from biome_fm.models.vfs_router import _BUILTIN_EXTENSIONS, _find_archive_root

    tgz = tmp_path / "pkg.tar.gz"
    tgz.write_bytes(b"fake")
    assert _find_archive_root(tgz, _BUILTIN_EXTENSIONS) == tgz
    # Path inside should also resolve to the archive
    assert _find_archive_root(tgz / "readme.txt", _BUILTIN_EXTENSIONS) == tgz


def test_gz_not_treated_as_archive(tmp_path: Path) -> None:
    """Bare .gz (manpage, config) must NOT be dispatched to ArchiveVFS."""
    from biome_fm.models.vfs_router import _BUILTIN_EXTENSIONS, _find_archive_root

    gz = tmp_path / "page.1.gz"
    gz.write_bytes(b"fake gzip data")
    # The regression: old code matched "gz" suffix → archive root; new code must return None
    assert _find_archive_root(gz, _BUILTIN_EXTENSIONS) is None
    # Also verify via router: parent listing sees .gz as plain file
    router = VFSRouter()
    items = router.listdir(tmp_path)
    assert any(i.name == "page.1.gz" for i in items)
    assert len(router._cache) == 0


# ── Different backends, and the archive file itself ──────────────────────────


class _Remote:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def listdir(self, path): return []
    def stat(self, path): ...
    def read_bytes(self, path): return b""
    def exists(self, path): return False
    def copy(self, src, dst): self.calls.append(("copy", src, dst))
    def move(self, src, dst): self.calls.append(("move", src, dst))
    def delete(self, path): self.calls.append(("delete", path))
    def mkdir(self, path): ...


@pytest.fixture
def remotes() -> tuple[VFSRouter, _Remote, _Remote]:
    router = VFSRouter()
    one, two = _Remote(), _Remote()
    router._remote = {"sftp://u@one:": one, "sftp://u@two:": two}
    return router, one, two


@pytest.mark.parametrize("op", ["copy", "move"])
def test_local_to_remote_is_refused(remotes, tmp_path: Path, op: str) -> None:
    router, one, _ = remotes
    src = tmp_path / "a.txt"
    src.write_text("data")
    target = tmp_path / "data"  # the path part of the URL is a local path as well
    target.mkdir()
    with pytest.raises(OSError, match="different file systems"):
        getattr(router, op)(src, Path(f"sftp://u@one{target.as_posix()}/a.txt"))
    assert src.read_text() == "data"
    assert list(target.iterdir()) == []
    assert one.calls == []


@pytest.mark.parametrize("op", ["copy", "move"])
def test_remote_to_another_backend_is_refused(remotes, tmp_path: Path, op: str) -> None:
    router, one, two = remotes
    for dst in (tmp_path / "a.txt", Path("sftp://u@two/a.txt")):
        with pytest.raises(OSError, match="different file systems"):
            getattr(router, op)(Path("sftp://u@one/a.txt"), dst)
    assert one.calls == two.calls == []


@pytest.mark.parametrize("op", ["copy", "move"])
def test_inside_one_remote_server_still_works(remotes, op: str) -> None:
    router, one, _ = remotes
    getattr(router, op)(Path("sftp://u@one/a.txt"), Path("sftp://u@one/b.txt"))
    assert one.calls == [(op, Path("/a.txt"), Path("/b.txt"))]


def test_extraction_to_a_remote_folder_is_refused(
    remotes, zip_archive: Path, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)  # the old code created a folder named "sftp:" here
    router, _, _ = remotes
    with pytest.raises(OSError, match="different file systems"):
        router.copy(zip_archive / "inside.txt", Path("sftp://u@one/x.txt"))


def test_archive_file_can_be_moved_renamed_and_deleted(zip_archive: Path, tmp_path: Path) -> None:
    from biome_fm.commands.rename_cmd import RenameCmd

    data = zip_archive.read_bytes()
    router = VFSRouter()
    router.listdir(zip_archive)  # opened before: the archive backend is cached
    RenameCmd(zip_archive, "new.zip", router).execute()
    folder = tmp_path / "folder"
    folder.mkdir()
    router.move(tmp_path / "new.zip", folder / "new.zip")
    assert (folder / "new.zip").read_bytes() == data
    router.copy(folder / "new.zip", tmp_path / "copy.zip")
    assert (tmp_path / "copy.zip").read_bytes() == data
    router.delete(folder / "new.zip")
    assert list(folder.iterdir()) == []


def test_an_existing_archive_file_is_not_replaced_by_a_rename(zip_archive: Path, tmp_path: Path) -> None:
    from biome_fm.commands.rename_cmd import RenameCmd

    data = zip_archive.read_bytes()
    other = tmp_path / "other.txt"
    other.write_text("other")
    with pytest.raises(FileExistsError):
        RenameCmd(other, zip_archive.name, VFSRouter()).execute()
    assert zip_archive.read_bytes() == data
    assert other.read_text() == "other"


def test_paths_inside_an_archive_stay_read_only(zip_archive: Path, tmp_path: Path) -> None:
    from biome_fm.models.vfs import VFSReadOnlyError

    data = zip_archive.read_bytes()
    router = VFSRouter()
    src = tmp_path / "a.txt"
    src.write_text("data")
    for action in (
        lambda: router.delete(zip_archive / "inside.txt"),
        lambda: router.move(zip_archive / "inside.txt", tmp_path / "x.txt"),
        lambda: router.move(src, zip_archive / "x.txt"),
        lambda: router.copy(src, zip_archive / "x.txt"),
    ):
        with pytest.raises(VFSReadOnlyError):
            action()
    assert src.read_text() == "data"
    assert zip_archive.read_bytes() == data


def test_reading_an_archive_file_still_opens_the_archive(zip_archive: Path) -> None:
    router = VFSRouter()
    assert router.listdir(zip_archive)
    assert router.read_bytes(zip_archive / "inside.txt") == b"content"
    with router.open_file(zip_archive / "sub" / "child.txt") as f:
        assert f.read() == b"nested"


# ── Plugin backends: provide_vfs may return a new object per call ────────────


@pytest.mark.parametrize("op", ["copy", "move"])
def test_inside_one_plugin_backend_works_with_a_new_object_per_call(tmp_path: Path, op: str) -> None:
    calls: list[tuple] = []

    class Backend(_Remote):
        def __init__(self) -> None:
            self.calls = calls

    class Other(_Remote):
        def __init__(self) -> None:
            self.calls = calls

    class Plugins:
        def provide_vfs(self, path: str):
            return Backend() if path.startswith("one:") else Other() if path.startswith("two:") else None

        def extra_archive_extensions(self) -> list:
            return []

    router = VFSRouter(plugin_manager=Plugins())
    src, dst = Path("one:/a.txt"), Path("one:/b.txt")
    getattr(router, op)(src, dst)
    assert calls == [(op, src, dst)]
    for elsewhere in (Path("two:/a.txt"), tmp_path / "a.txt"):
        with pytest.raises(OSError, match="different file systems"):
            getattr(router, op)(src, elsewhere)
    assert len(calls) == 1

@pytest.mark.skipif(sys.platform == "win32", reason="backslash is a path separator on Windows, not a filename char")
def test_posix_path_with_backslash_in_name_is_not_remote() -> None:
    """On POSIX, a filename component containing a literal backslash must not
    false-positive as a URI after str().replace() normalization.
    'proto\\data' has 'proto' followed by backslash-then-data: not a URI."""
    p = Path("proto\\data")
    assert not is_remote_path(p)
