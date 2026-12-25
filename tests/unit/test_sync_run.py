"""Tests for sync_question and run_sync — what a sync does to existing files."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from biome_fm.models.vfs import LocalVFS
from biome_fm.models.vfs_router import VFSRouter
from biome_fm.presenters.compare_presenter import ComparePresenter
from biome_fm.presenters.sync_presenter import SyncOp, preview_sync, run_sync, sync_question


@pytest.fixture
def roots(tmp_path: Path) -> tuple[Path, Path]:
    left, right = tmp_path / "left", tmp_path / "right"
    left.mkdir()
    right.mkdir()
    return left, right


@pytest.fixture(autouse=True)
def trash(monkeypatch) -> list[Path]:
    moved: list[Path] = []

    def fake(path: str) -> None:
        os.lstat(path)  # the real one fails for a missing file as well
        moved.append(Path(path))

    monkeypatch.setattr("biome_fm.commands.trash_cmd._send2trash", fake)
    return moved


def _write(path: Path, text: str, mtime: float) -> Path:
    path.write_text(text)
    os.utime(path, (mtime, mtime))
    return path


def _plan(roots, direction="left_to_right", mirror=False) -> list[SyncOp]:
    vfs = LocalVFS()
    entries = ComparePresenter(*(vfs.listdir(r) for r in roots)).compare()
    return preview_sync(entries, direction, *roots, mirror=mirror)


def _names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def _fill(roots) -> None:
    left, right = roots
    _write(left / "new.txt", "new", 100)
    _write(left / "older.txt", "left", 100)
    _write(right / "older.txt", "right side", 200)
    _write(left / "newer.txt", "left", 200)
    _write(right / "newer.txt", "right side", 100)
    _write(right / "orphan.txt", "orphan", 100)


def test_the_question_counts_what_is_replaced_and_deleted(roots) -> None:
    _fill(roots)
    assert sync_question(_plan(roots, mirror=True)).splitlines() == [
        "Items to copy: 3",
        "Of these, replace an existing file: 2",
        "Of these, replace a NEWER file: 1",
        "    older.txt",
        "Items to move to the trash: 1",
        "    orphan.txt",
    ]


def test_the_question_says_that_remote_files_are_deleted_for_good() -> None:
    root = Path("sftp://u@h/dir")
    text = sync_question([SyncOp("delete_orphan", root / "a.txt", root)])
    assert "deleted for good" in text
    assert "trash" not in text


def test_run_copies_and_moves_orphans_to_the_trash(roots, trash) -> None:
    _fill(roots)
    _left, right = roots
    assert run_sync(_plan(roots, mirror=True), VFSRouter()).failed == []
    assert (right / "new.txt").read_text() == "new"
    assert (right / "older.txt").read_text() == "left"
    assert (right / "older.txt").stat().st_mtime == 100
    assert trash == [right / "orphan.txt"]
    assert _names(right) == ["new.txt", "newer.txt", "older.txt", "orphan.txt"]


def test_a_failed_copy_keeps_the_old_file_and_is_reported(roots) -> None:
    _fill(roots)
    _left, right = roots

    class Failing(LocalVFS):
        def copy(self, src, dst):
            if src.name == "older.txt":
                dst.write_text("half")
                raise OSError("disk full")
            super().copy(src, dst)

    assert run_sync(_plan(roots), Failing()).failed == ["older.txt (disk full)"]
    assert (right / "older.txt").read_text() == "right side"
    assert (right / "newer.txt").read_text() == "left"
    assert _names(right) == ["new.txt", "newer.txt", "older.txt", "orphan.txt"]


def _broken_folder(parent: Path) -> None:
    (parent / "proj" / "sub").mkdir(parents=True)
    (parent / "proj" / "ok.txt").write_text("ok")
    (parent / "proj" / "sub" / "deep.txt").write_text("deep")
    (parent / "proj" / "sub" / "broken").symlink_to("missing")


def test_a_new_folder_with_one_dead_link_is_copied_without_it(roots, trash) -> None:
    left, right = roots
    _broken_folder(left)
    _write(right / "orphan.txt", "orphan", 100)
    result = run_sync(_plan(roots, mirror=True), VFSRouter())
    assert result.failed == [f"proj (copied, except: {os.path.join('sub', 'broken')})"]
    assert _names(right) == ["orphan.txt", "proj"]
    assert (right / "proj" / "ok.txt").read_text() == "ok"
    assert _names(right / "proj" / "sub") == ["deep.txt"]
    assert result.nothing_deleted  # it counts as a failed copy
    assert trash == []


def test_an_incomplete_folder_does_not_replace_anything(roots) -> None:
    left, right = roots
    _broken_folder(left)
    (right / "proj").write_text("file")
    assert len(run_sync(_plan(roots), VFSRouter()).failed) == 1
    assert (right / "proj").read_text() == "file"
    assert _names(right) == ["proj"]


def test_nothing_is_deleted_after_a_failed_copy(roots, trash) -> None:
    _fill(roots)

    class Failing(LocalVFS):
        def copy(self, src, dst):
            if src.name == "new.txt":
                raise OSError("disk full")
            super().copy(src, dst)

    result = run_sync(_plan(roots, mirror=True), Failing())
    assert result.failed == ["new.txt (disk full)"]
    assert result.nothing_deleted
    assert trash == []
    assert not run_sync(_plan(roots), Failing()).nothing_deleted  # none was planned


def test_names_that_differ_only_in_letter_case_lose_nothing(roots, trash) -> None:
    left, right = roots
    (left / "Photo.jpg").write_text("left")
    (right / "photo.jpg").write_text("right")
    if not (right / "Photo.jpg").exists():
        pytest.skip("case-sensitive file system")
    result = run_sync(_plan(roots, mirror=True), VFSRouter())
    assert result.failed == ["Photo.jpg (something with this name exists there)"]
    assert (right / "photo.jpg").read_text() == "right"
    assert trash == []


def test_the_question_names_up_to_five_newer_and_deleted_items(roots) -> None:
    left, right = roots
    for i in range(7):
        _write(left / f"newer{i}", "left", 100)
        _write(right / f"newer{i}", "right side", 200)
        _write(right / f"orphan{i}", "orphan", 100)
    text = sync_question(_plan(roots, mirror=True))
    for kind in ("newer", "orphan"):
        assert f"{kind}4" in text
        assert f"{kind}5" not in text
    assert text.count("… and 2 more") == 2


@pytest.mark.parametrize("case", ["same", "link", "letter case", "inside", "contains", "inside link"])
def test_folders_that_overlap_are_recognised(tmp_path: Path, case: str) -> None:
    from biome_fm.presenters.sync_presenter import folders_overlap

    folder = tmp_path / "Docs"
    (folder / "sub").mkdir(parents=True)
    link = tmp_path / "link"
    link.symlink_to(folder, target_is_directory=True)
    other = {
        "same": folder, "link": link, "letter case": tmp_path / "docs", "inside": folder / "sub",
        "contains": tmp_path, "inside link": link / "sub",
    }[case]
    if not other.exists():
        pytest.skip("case-sensitive file system")
    assert folders_overlap(folder, other)
    assert folders_overlap(other, folder)


def test_separate_folders_do_not_overlap(roots) -> None:
    from biome_fm.presenters.sync_presenter import folders_overlap

    assert not folders_overlap(*roots)
    remote = Path("sftp://u@h/dir")
    assert not folders_overlap(roots[0], remote)
    assert not folders_overlap(remote, Path("sftp://u@h/dir2"))
    assert folders_overlap(remote, remote / "sub")


def test_a_trash_error_is_reported(roots, monkeypatch) -> None:
    def broken(path: str) -> None:
        raise PermissionError("no trash here")

    monkeypatch.setattr("biome_fm.commands.trash_cmd._send2trash", broken)
    _write(roots[1] / "orphan.txt", "orphan", 100)
    assert run_sync(_plan(roots, mirror=True), VFSRouter()).failed == ["orphan.txt (no trash here)"]
    assert _names(roots[1]) == ["orphan.txt"]


def test_a_file_that_appeared_or_changed_after_the_question_is_kept(roots) -> None:
    _fill(roots)
    _left, right = roots
    ops = _plan(roots)
    _write(right / "new.txt", "somebody else", 300)
    _write(right / "older.txt", "edited now", 300)
    failed = run_sync(ops, VFSRouter()).failed
    assert sorted(f.split(" (")[0] for f in failed) == ["new.txt", "older.txt"]
    assert (right / "new.txt").read_text() == "somebody else"
    assert (right / "older.txt").read_text() == "edited now"


@pytest.mark.parametrize("folder_on_the_left", [False, True])
def test_a_file_and_a_folder_do_not_replace_each_other(roots, folder_on_the_left) -> None:
    left, right = roots
    folder, file = (left, right) if folder_on_the_left else (right, left)
    (folder / "x").mkdir()
    (folder / "x" / "keep.txt").write_text("keep")
    (file / "x").write_text("file")
    assert run_sync(_plan(roots), VFSRouter()).failed == ["x (a file and a folder have this name)"]
    assert _names(folder / "x") == ["keep.txt"]
    assert (file / "x").read_text() == "file"
    assert _names(right) == ["x"]


def test_an_archive_file_is_copied(roots) -> None:
    left, right = roots
    import zipfile

    with zipfile.ZipFile(left / "a.zip", "w") as zf:
        zf.writestr("in.txt", "in")
    assert run_sync(_plan(roots), VFSRouter()).failed == []
    assert (right / "a.zip").read_bytes() == (left / "a.zip").read_bytes()


def test_a_remote_orphan_is_deleted_by_the_backend(trash) -> None:
    deleted: list[Path] = []

    class Remote(LocalVFS):
        def delete(self, path):
            deleted.append(path)

    root = Path("sftp://u@h/dir")
    assert run_sync([SyncOp("delete_orphan", root / "a.txt", root)], Remote()).failed == []
    assert deleted == [root / "a.txt"]
    assert trash == []
