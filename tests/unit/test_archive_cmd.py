"""Tests for ArchiveCmd and ExtractCmd."""
from __future__ import annotations

import io
import os
import sys
import tarfile
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

from biome_fm.commands.archive_cmd import ArchiveCmd, ExtractCmd


def _names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


# ── ArchiveCmd ──────────────────────────────────────────────────────────────

def test_archive_cmd_creates_zip(tmp_path: Path) -> None:
    src = tmp_path / "a.txt"
    src.write_text("hello")
    archive = tmp_path / "out.zip"
    ArchiveCmd([src], archive).execute()
    assert archive.exists()
    assert zipfile.is_zipfile(archive)


def test_archive_cmd_zip_contains_files(tmp_path: Path) -> None:
    src = tmp_path / "hello.txt"
    src.write_text("world")
    archive = tmp_path / "out.zip"
    ArchiveCmd([src], archive).execute()
    with zipfile.ZipFile(archive) as zf:
        assert "hello.txt" in zf.namelist()


def test_archive_cmd_directory_recursive(tmp_path: Path) -> None:
    d = tmp_path / "mydir"
    d.mkdir()
    (d / "sub").mkdir()
    (d / "sub" / "deep.txt").write_text("deep")
    (d / "top.txt").write_text("top")
    archive = tmp_path / "out.zip"
    ArchiveCmd([d], archive).execute()
    with zipfile.ZipFile(archive) as zf:
        names = zf.namelist()
    assert any("deep.txt" in n for n in names)
    assert any("top.txt" in n for n in names)


def test_archive_cmd_description(tmp_path: Path) -> None:
    src = tmp_path / "a.txt"
    cmd = ArchiveCmd([src, src], tmp_path / "out.zip")
    assert "2" in cmd.description


@patch("biome_fm.commands.archive_cmd.zipfile.ZipFile")
def test_a_failed_archive_keeps_the_old_one_and_no_partial_file(mock_zip_cls, tmp_path: Path) -> None:
    def fail_halfway(*_args) -> None:
        Path(mock_zip_cls.call_args.args[0]).write_bytes(b"half")
        raise OSError("disk full")

    mock_zip_cls.return_value.__enter__.return_value.write.side_effect = fail_halfway
    archive = tmp_path / "out.zip"
    src = tmp_path / "a.txt"
    src.write_text("ok")
    with pytest.raises(RuntimeError, match="disk full"):
        ArchiveCmd([src], archive).execute()
    assert _names(tmp_path) == ["a.txt"]
    archive.write_bytes(b"old")
    with pytest.raises(RuntimeError, match="disk full"):
        ArchiveCmd([src], archive, overwrite=True).execute()
    assert archive.read_bytes() == b"old"
    assert _names(tmp_path) == ["a.txt", "out.zip"]


def test_an_existing_archive_is_refused_without_overwrite(tmp_path: Path) -> None:
    src = tmp_path / "a.txt"
    src.write_text("new")
    archive = tmp_path / "out.zip"
    archive.write_bytes(b"old")
    with pytest.raises(FileExistsError, match="already exists"):
        ArchiveCmd([src], archive).execute()
    assert archive.read_bytes() == b"old"
    ArchiveCmd([src], archive, overwrite=True).execute()
    with zipfile.ZipFile(archive) as zf:
        assert zf.namelist() == ["a.txt"]


@pytest.mark.parametrize("fmt", ["zip", "tar.gz"])
@pytest.mark.parametrize("exists", [False, True])
def test_an_archive_in_the_packed_folder_does_not_pack_itself(
    tmp_path: Path, fmt: str, exists: bool
) -> None:
    folder = tmp_path / "proj"
    folder.mkdir()
    (folder / "a.txt").write_text("a")
    archive = folder / f"out.{fmt}"
    if exists:
        archive.write_bytes(b"old")
    ArchiveCmd([folder], archive, fmt, overwrite=exists).execute()
    if fmt == "zip":
        with zipfile.ZipFile(archive) as zf:
            assert zf.namelist() == ["proj/", "proj/a.txt"]
    else:
        with tarfile.open(archive) as tf:
            assert tf.getnames() == ["proj", "proj/a.txt"]
    assert _names(folder) == ["a.txt", f"out.{fmt}"]


def test_a_selected_archive_is_not_replaced_by_the_new_one(tmp_path: Path) -> None:
    src = tmp_path / "a.txt"
    src.write_text("a")
    archive = tmp_path / "out.zip"
    archive.write_bytes(b"old")
    with pytest.raises(OSError, match="one of the items"):
        ArchiveCmd([src, archive], archive, overwrite=True).execute()
    assert archive.read_bytes() == b"old"


# ── ExtractCmd ──────────────────────────────────────────────────────────────

def test_extract_cmd_zip(tmp_path: Path) -> None:
    archive = tmp_path / "test.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("file.txt", "content")
    dest = tmp_path / "out"
    dest.mkdir()
    ExtractCmd(archive, dest).execute()
    assert (dest / "file.txt").exists()


def test_extract_cmd_tar_gz(tmp_path: Path) -> None:
    archive = tmp_path / "test.tar.gz"
    src = tmp_path / "file.txt"
    src.write_text("hello")
    with tarfile.open(archive, "w:gz") as tf:
        tf.add(src, arcname="file.txt")
    dest = tmp_path / "out"
    dest.mkdir()
    ExtractCmd(archive, dest).execute()
    assert (dest / "file.txt").exists()


# ── Security: Zip Slip prevention ────────────────────────────────────────────

def test_extract_zip_slip_raises(tmp_path: Path) -> None:
    bad_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../../evil.txt", "pwned")
    dest = tmp_path / "dest"
    dest.mkdir()
    cmd = ExtractCmd(bad_zip, dest)
    with pytest.raises((ValueError, RuntimeError)):
        cmd.execute()
    assert not (tmp_path / "evil.txt").exists()


def test_extract_absolute_path_raises(tmp_path: Path) -> None:
    bad_zip = tmp_path / "abs.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("/etc/passwd", "root:x:0:0")
    dest = tmp_path / "dest"
    dest.mkdir()
    with pytest.raises((ValueError, RuntimeError)):
        ExtractCmd(bad_zip, dest).execute()


def test_extract_safe_zip_succeeds(tmp_path: Path) -> None:
    good_zip = tmp_path / "good.zip"
    with zipfile.ZipFile(good_zip, "w") as zf:
        zf.writestr("readme.txt", "hello")
        zf.writestr("subdir/file.txt", "world")
    dest = tmp_path / "dest"
    dest.mkdir()
    ExtractCmd(good_zip, dest).execute()
    assert (dest / "readme.txt").read_text() == "hello"
    assert (dest / "subdir" / "file.txt").read_text() == "world"


# ── ExtractCmd: files that exist already ─────────────────────────────────────


def _zip(path: Path, files: dict[str, str]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    return path


def _tar(path: Path, files: dict[str, str]) -> Path:
    with tarfile.open(path, "w:gz") as tf:
        for name, text in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(text), 0o755, 1_000_000
            tf.addfile(info, io.BytesIO(text.encode()))
    return path


@pytest.fixture(params=["zip", "tar.gz"])
def existing(request, tmp_path: Path) -> tuple[Path, Path]:
    """An archive with a.txt, sub/b.txt and new.txt, and a folder that has the first two."""
    files = {"a.txt": "new a", "sub/b.txt": "new b", "sub/new.txt": "new"}
    archive = (_zip if request.param == "zip" else _tar)(tmp_path / f"x.{request.param}", files)
    dest = tmp_path / "dest"
    (dest / "sub").mkdir(parents=True)
    (dest / "a.txt").write_text("old a")
    (dest / "sub" / "b.txt").write_text("old b")
    (dest / "sub" / "keep.txt").write_text("keep")
    return archive, dest


def test_extract_refuses_existing_files_by_default(existing) -> None:
    from biome_fm.commands.archive_cmd import ExtractConflictError

    archive, dest = existing
    with pytest.raises(ExtractConflictError) as caught:
        ExtractCmd(archive, dest).execute()
    assert sorted(caught.value.names) == ["a.txt", "sub/b.txt"]
    assert (dest / "a.txt").read_text() == "old a"
    assert (dest / "sub" / "b.txt").read_text() == "old b"
    assert _names(dest) == ["a.txt", "sub"]
    assert _names(dest / "sub") == ["b.txt", "keep.txt"]


@pytest.mark.parametrize(("policy", "a", "b"), [
    ("OVERWRITE", "new a", "new b"),
    ("SKIP", "old a", "old b"),
])
def test_extract_merges_folders_with_replace_or_skip(existing, policy, a, b) -> None:
    from biome_fm.models.conflict_resolver import ConflictAction

    archive, dest = existing
    ExtractCmd(archive, dest, ConflictAction[policy]).execute()
    assert (dest / "a.txt").read_text() == a
    assert (dest / "sub" / "b.txt").read_text() == b
    assert (dest / "sub" / "new.txt").read_text() == "new"
    assert (dest / "sub" / "keep.txt").read_text() == "keep"
    assert _names(dest) == ["a.txt", "sub"]


def test_a_name_with_dots_is_found_as_a_conflict_too(tmp_path: Path) -> None:
    from biome_fm.commands.archive_cmd import ExtractConflictError

    archive = _tar(tmp_path / "x.tar.gz", {"sub/b.txt": "b", "sub/../a.txt": "new"})
    dest = tmp_path / "dest"
    dest.mkdir()
    (dest / "a.txt").write_text("old")
    with pytest.raises(ExtractConflictError):
        ExtractCmd(archive, dest).execute()
    assert (dest / "a.txt").read_text() == "old"
    assert _names(dest) == ["a.txt"]


@pytest.mark.parametrize("make", [_zip, _tar])
def test_a_damaged_archive_leaves_nothing_behind(tmp_path: Path, make) -> None:
    text = "".join(str(i * 7919) for i in range(20_000))
    name = "x.zip" if make is _zip else "x.tar.gz"
    archive = make(tmp_path / name, {"a.txt": "first", "big.txt": text})
    data = bytearray(archive.read_bytes())
    middle = len(data) // 2
    data[middle:middle + 200] = b"\0" * 200 if make is _tar else b"X" * 200
    archive.write_bytes(data)
    dest = tmp_path / "dest"
    dest.mkdir()
    with pytest.raises(RuntimeError, match="Extraction failed"):
        ExtractCmd(archive, dest).execute()
    assert _names(dest) == []


def test_files_and_folders_do_not_replace_each_other(tmp_path: Path) -> None:
    from biome_fm.models.conflict_resolver import ConflictAction

    archive = _zip(tmp_path / "x.zip", {"one": "file", "two/in.txt": "in", "ok.txt": "ok"})
    dest = tmp_path / "dest"
    (dest / "one").mkdir(parents=True)
    (dest / "one" / "keep.txt").write_text("keep")
    (dest / "two").write_text("old file")
    with pytest.raises(OSError, match=r"'one' \(folder.*'two' \(file"):
        ExtractCmd(archive, dest, ConflictAction.OVERWRITE).execute()
    assert (dest / "one" / "keep.txt").read_text() == "keep"
    assert (dest / "two").read_text() == "old file"
    assert (dest / "ok.txt").read_text() == "ok"
    assert _names(dest) == ["ok.txt", "one", "two"]


def test_extract_does_not_write_through_a_link_that_leaves_the_folder(tmp_path: Path) -> None:
    from biome_fm.models.conflict_resolver import ConflictAction

    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "a.txt").write_text("outside")
    dest = tmp_path / "dest"
    dest.mkdir()
    (dest / "sub").symlink_to(outside, target_is_directory=True)
    for archive in (_zip(tmp_path / "x.zip", {"sub/a.txt": "x"}), _tar(tmp_path / "x.tar.gz", {"sub/a.txt": "x"})):
        with pytest.raises(OSError, match="link to a folder outside"):
            ExtractCmd(archive, dest, ConflictAction.OVERWRITE).execute()
    assert (outside / "a.txt").read_text() == "outside"


def test_tar_modes_and_times_are_kept(tmp_path: Path) -> None:
    archive = _tar(tmp_path / "x.tar.gz", {"run.sh": "echo"})
    dest = tmp_path / "dest"
    dest.mkdir()
    ExtractCmd(archive, dest).execute()
    st = (dest / "run.sh").stat()
    if sys.platform != "win32":
        assert st.st_mode & 0o777 == 0o755  # Unix file modes not preserved on Windows
    assert st.st_mtime == 1_000_000


def test_a_locked_file_is_left_out_and_the_rest_goes_on(existing, monkeypatch) -> None:
    from biome_fm.models.conflict_resolver import ConflictAction

    archive, dest = existing
    replace = os.replace

    def locked(src, dst):
        if Path(dst) == dest / "a.txt":
            raise PermissionError(1, "Operation not permitted")
        replace(src, dst)

    monkeypatch.setattr(os, "replace", locked)
    with pytest.raises(OSError, match=r"'a\.txt' \(Operation not permitted\)$"):
        ExtractCmd(archive, dest, ConflictAction.OVERWRITE).execute()
    assert (dest / "a.txt").read_text() == "old a"
    assert (dest / "sub" / "b.txt").read_text() == "new b"
    assert _names(dest) == ["a.txt", "sub"]


def _tar_with_link(path: Path, target: str) -> Path:
    with tarfile.open(path, "w") as tf:
        for name in ("v1", "v2"):
            info = tarfile.TarInfo(name)
            info.type = tarfile.DIRTYPE
            tf.addfile(info)
        link = tarfile.TarInfo("current")
        link.type, link.linkname = tarfile.SYMTYPE, target
        tf.addfile(link)
    return path


@pytest.mark.parametrize(("policy", "target"), [("OVERWRITE", "v2"), ("SKIP", "v1")])
def test_a_link_to_a_folder_is_replaced_like_a_file(symlink_capable, tmp_path: Path, policy, target) -> None:
    from biome_fm.commands.archive_cmd import ExtractConflictError
    from biome_fm.models.conflict_resolver import ConflictAction

    dest = tmp_path / "dest"
    dest.mkdir()
    ExtractCmd(_tar_with_link(tmp_path / "1.tar", "v1"), dest).execute()
    (dest / "v1" / "keep.txt").write_text("keep")
    newer = _tar_with_link(tmp_path / "2.tar", "v2")
    with pytest.raises(ExtractConflictError) as caught:
        ExtractCmd(newer, dest).execute()
    assert caught.value.names == ["current"]
    ExtractCmd(newer, dest, ConflictAction[policy]).execute()
    assert os.readlink(dest / "current") == target
    assert (dest / "v1" / "keep.txt").read_text() == "keep"


@pytest.mark.skipif(sys.platform == "win32", reason="os.replace cannot replace a link to a folder on Windows")
def test_a_link_survives_when_its_replacement_fails(tmp_path: Path) -> None:
    from biome_fm.models.conflict_resolver import ConflictAction

    dest = tmp_path / "dest"
    dest.mkdir()
    ExtractCmd(_tar_with_link(tmp_path / "1.tar", "v1"), dest).execute()
    newer = ExtractCmd(_tar_with_link(tmp_path / "2.tar", "v2"), dest, ConflictAction.OVERWRITE)
    with (
        patch("biome_fm.commands.archive_cmd.os.replace", side_effect=PermissionError("locked")),
        pytest.raises(OSError, match="current"),
    ):
        newer.execute()
    assert os.readlink(dest / "current") == "v1"


def test_a_folder_still_merges_through_a_link_inside_the_destination(tmp_path: Path) -> None:
    dest = tmp_path / "dest"
    (dest / "real").mkdir(parents=True)
    (dest / "sub").symlink_to("real", target_is_directory=True)
    ExtractCmd(_zip(tmp_path / "x.zip", {"sub/a.txt": "a"}), dest).execute()
    assert (dest / "sub").is_symlink()
    assert (dest / "real" / "a.txt").read_text() == "a"


@pytest.mark.parametrize("fmt", ["zip", "tar.gz"])
def test_two_items_with_one_name_are_refused(tmp_path: Path, fmt: str) -> None:
    for folder in ("one", "two"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "a.txt").write_text(folder)
    archive = tmp_path / f"out.{fmt}"
    with pytest.raises(OSError, match=r"2 of the selected items are named 'a\.txt'"):
        ArchiveCmd([tmp_path / "one" / "a.txt", tmp_path / "two" / "a.txt"], archive, fmt).execute()
    assert not archive.exists()


def test_a_zip_keeps_empty_folders_and_leaves_out_links_to_folders(tmp_path: Path) -> None:
    folder = tmp_path / "proj"
    (folder / "empty").mkdir(parents=True)
    os.utime(folder / "empty", (0, 0))  # before 1980, which a zip cannot store
    (folder / "link").symlink_to("empty", target_is_directory=True)
    ArchiveCmd([folder], tmp_path / "out.zip").execute()
    dest = tmp_path / "dest"
    ExtractCmd(tmp_path / "out.zip", dest).execute()
    assert _names(dest / "proj") == ["empty"]
    assert (dest / "proj" / "empty").is_dir()
