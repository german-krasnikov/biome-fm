"""Tests for ProgressMoveCmd."""
import os
import shutil
import threading
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from biome_fm.commands.move_cmd import ProgressMoveCmd
from biome_fm.models.conflict_resolver import (
    ConflictAction,
    ConflictResolver,
    PreCopyConflictResolver,
)
from biome_fm.models.vfs import LocalVFS
from biome_fm.operations.task import Cancelled


def test_progress_move(tmp_path):
    src = tmp_path / "a.txt"
    src.write_text("data")
    dst = tmp_path / "dst"
    dst.mkdir()
    vfs = MagicMock()
    vfs.move.side_effect = lambda s, d: s.rename(d)
    cancel = threading.Event()
    events = []
    cmd = ProgressMoveCmd([src], dst, vfs, cancel, lambda *a: events.append(a))
    cmd.execute()
    assert len(events) == 1


def test_progress_move_cancel(tmp_path):
    src1 = tmp_path / "a.txt"
    src1.write_text("a")
    src2 = tmp_path / "b.txt"
    src2.write_text("b")
    dst = tmp_path / "dst"
    dst.mkdir()
    vfs = MagicMock()
    cancel = threading.Event()
    cancel.set()  # pre-cancelled
    with pytest.raises(Cancelled):
        ProgressMoveCmd([src1, src2], dst, vfs, cancel, lambda *_: None).execute()


def test_overwrite_move_replaces_dst(tmp_path):
    src = tmp_path / "a.txt"
    src.write_text("new")
    dst_dir = tmp_path / "dst"
    dst_dir.mkdir()
    existing = dst_dir / "a.txt"
    existing.write_text("old")
    cmd = ProgressMoveCmd(
        [src], dst_dir, LocalVFS(), threading.Event(), lambda *a: None,
        conflict_resolver=PreCopyConflictResolver(ConflictAction.OVERWRITE),
    )
    cmd.execute()
    assert (dst_dir / "a.txt").read_text() == "new"
    assert not src.exists()


# ── Overwrite must never cost a file ─────────────────────────────────────────


def _move(sources, dest_dir, action=ConflictAction.OVERWRITE, vfs=None, events=None):
    ProgressMoveCmd(
        sources, dest_dir, vfs or LocalVFS(), threading.Event(),
        lambda *a: events.append(a) if events is not None else None,
        conflict_resolver=PreCopyConflictResolver(action),
    ).execute()


def _names(folder):
    return sorted(p.name for p in folder.iterdir())


@pytest.mark.parametrize("action", [ConflictAction.OVERWRITE, ConflictAction.RENAME])
def test_move_into_own_folder_keeps_the_file(tmp_path, action):
    src = tmp_path / "a.txt"
    src.write_text("data")
    with pytest.raises(shutil.SameFileError, match="same folder"):
        _move([src], tmp_path, action)
    assert _names(tmp_path) == ["a.txt"]
    assert src.read_text() == "data"


def test_move_folder_into_own_parent_keeps_the_folder(tmp_path):
    src = tmp_path / "photos"
    src.mkdir()
    (src / "1.jpg").write_text("data")
    with pytest.raises(shutil.SameFileError):
        _move([src], tmp_path)
    assert (src / "1.jpg").read_text() == "data"


def test_move_into_own_folder_through_a_link_keeps_the_file(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (real / "a.txt").write_text("data")
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    with pytest.raises(shutil.SameFileError):
        _move([real / "a.txt"], link)
    assert (real / "a.txt").read_text() == "data"


def test_move_into_own_folder_spelled_in_another_case_keeps_the_file(tmp_path):
    real = tmp_path / "Docs"
    real.mkdir()
    (real / "a.txt").write_text("data")
    if not (tmp_path / "docs").exists():
        pytest.skip("case-sensitive file system")
    with pytest.raises(shutil.SameFileError):
        _move([real / "a.txt"], tmp_path / "docs")
    assert (real / "a.txt").read_text() == "data"


def test_items_already_in_the_destination_are_skipped(tmp_path):
    dst = tmp_path / "dst"
    dst.mkdir()
    here = dst / "here.txt"
    here.write_text("here")
    other = tmp_path / "other.txt"
    other.write_text("other")
    events = []
    _move([here, other], dst, events=events)
    assert here.read_text() == "here"
    assert (dst / "other.txt").read_text() == "other"
    assert not other.exists()
    assert [e[:2] for e in events] == [(1, 2), (2, 2)]


def test_overwriting_a_parent_folder_of_the_source_is_refused(tmp_path):
    # proj/proj moved up one level: replacing the outer folder would delete the source too.
    outer = tmp_path / "proj"
    src = outer / "proj"
    src.mkdir(parents=True)
    (src / "main.py").write_text("code")
    (outer / "notes.txt").write_text("notes")
    with pytest.raises(OSError, match="contains, an item you are moving"):
        _move([src], tmp_path)
    assert (src / "main.py").read_text() == "code"
    assert (outer / "notes.txt").read_text() == "notes"


def test_overwriting_the_target_of_a_link_with_the_link_is_refused(tmp_path):
    dst = tmp_path / "dst"
    dst.mkdir()
    (dst / "a.txt").write_text("data")
    link = tmp_path / "a.txt"
    link.symlink_to(dst / "a.txt")
    with pytest.raises(OSError):
        _move([link], dst)
    assert (dst / "a.txt").read_text() == "data"
    assert not (dst / "a.txt").is_symlink()


def test_moving_a_folder_into_itself_is_refused_before_anything_is_deleted(tmp_path):
    src = tmp_path / "a"
    inner = src / "b"
    (inner / "a").mkdir(parents=True)
    (inner / "a" / "old.txt").write_text("old")
    with pytest.raises(OSError, match="into itself"):
        _move([src], inner)
    assert (inner / "a" / "old.txt").read_text() == "old"


def test_failed_overwrite_puts_the_old_file_back(tmp_path):
    src = tmp_path / "a.txt"
    src.write_text("new")
    dst = tmp_path / "dst"
    dst.mkdir()
    (dst / "a.txt").write_text("old")

    class Failing(LocalVFS):
        def move(self, src, dst, *, overwrite=False):
            raise PermissionError("no")

    with pytest.raises(PermissionError):
        _move([src], dst, vfs=Failing())
    assert src.read_text() == "new"
    assert (dst / "a.txt").read_text() == "old"
    assert _names(dst) == ["a.txt"]


def test_overwrite_that_fails_halfway_keeps_both_versions(tmp_path):
    src = tmp_path / "proj"
    src.mkdir()
    (src / "new.txt").write_text("new")
    dst = tmp_path / "dst"
    (dst / "proj").mkdir(parents=True)
    (dst / "proj" / "old.txt").write_text("old")

    class Halfway(LocalVFS):
        def move(self, src, dst, *, overwrite=False):
            shutil.copytree(src, dst)
            raise PermissionError("cannot remove the source")

    with pytest.raises(OSError, match="proj_1"):
        _move([src], dst, vfs=Halfway())
    assert (dst / "proj" / "new.txt").read_text() == "new"
    assert (dst / "proj_1" / "old.txt").read_text() == "old"


def test_overwrite_folder_leaves_no_backup(tmp_path):
    src = tmp_path / "proj"
    src.mkdir()
    (src / "new.txt").write_text("new")
    dst = tmp_path / "dst"
    (dst / "proj").mkdir(parents=True)
    (dst / "proj" / "old.txt").write_text("old")
    _move([src], dst)
    assert _names(dst) == ["proj"]
    assert _names(dst / "proj") == ["new.txt"]
    assert not src.exists()


def test_overwriting_a_link_to_a_folder_replaces_only_the_link(tmp_path):
    keep = tmp_path / "keep"
    keep.mkdir()
    (keep / "safe.txt").write_text("safe")
    dst = tmp_path / "dst"
    dst.mkdir()
    (dst / "proj").symlink_to(keep, target_is_directory=True)
    src = tmp_path / "proj"
    src.mkdir()
    (src / "new.txt").write_text("new")
    _move([src], dst)
    assert not (dst / "proj").is_symlink()
    assert (dst / "proj" / "new.txt").read_text() == "new"
    assert (keep / "safe.txt").read_text() == "safe"


# ── Several items from different folders (search results, flat view) ──────────


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_overwrite_does_not_replace_a_selected_item_that_is_already_there(tmp_path):
    dst = tmp_path / "dst"
    here = _write(dst / "proj" / "here.txt", "here")
    other = _write(tmp_path / "src" / "proj" / "other.txt", "other")
    with pytest.raises(OSError, match="an item you are moving"):
        _move([dst / "proj", tmp_path / "src" / "proj"], dst)
    assert here.read_text() == "here"
    assert other.read_text() == "other"


def test_overwrite_does_not_replace_a_folder_with_another_selected_item_inside(tmp_path):
    dst = tmp_path / "dst"
    notes = _write(dst / "proj" / "notes.txt", "notes")
    other = _write(tmp_path / "src" / "proj" / "other.txt", "other")
    with pytest.raises(OSError, match="an item you are moving"):
        _move([tmp_path / "src" / "proj", notes], dst)
    assert notes.read_text() == "notes"
    assert other.read_text() == "other"


def test_an_item_moved_out_first_does_not_block_the_overwrite(tmp_path):
    dst = tmp_path / "dst"
    notes = _write(dst / "proj" / "notes.txt", "notes")
    _write(tmp_path / "src" / "proj" / "other.txt", "other")
    _write(tmp_path / "src" / "b.txt", "b")
    _write(dst / "b.txt", "old b")
    # b.txt is overwritten first, so the list of protected files exists before notes.txt leaves.
    _move([tmp_path / "src" / "b.txt", notes, tmp_path / "src" / "proj"], dst)
    assert (dst / "notes.txt").read_text() == "notes"
    assert _names(dst / "proj") == ["other.txt"]


@pytest.mark.parametrize("target_exists", [False, True])
def test_two_items_with_one_name_do_not_replace_each_other(tmp_path, target_exists):
    dst = tmp_path / "dst"
    dst.mkdir()
    if target_exists:
        _write(dst / "x", "old")
    first, second = _write(tmp_path / "s1" / "x", "first"), _write(tmp_path / "s2" / "x", "second")
    with pytest.raises(OSError, match="several of the items"):
        _move([first, second], dst, ConflictAction.OVERWRITE_ALL)
    assert (dst / "x").read_text() == "first"
    assert second.read_text() == "second"


def test_two_items_with_one_name_can_be_renamed(tmp_path):
    dst = tmp_path / "dst"
    dst.mkdir()
    first, second = _write(tmp_path / "s1" / "x", "first"), _write(tmp_path / "s2" / "x", "second")
    _move([first, second], dst, ConflictAction.RENAME)
    assert (dst / "x").read_text() == "first"
    assert (dst / "x_1").read_text() == "second"


# ── Moves that do not do what they say ───────────────────────────────────────


def test_old_version_returns_when_the_new_one_did_not_arrive(tmp_path):
    src = _write(tmp_path / "a.txt", "new")
    dst = tmp_path / "dst"
    _write(dst / "a.txt", "old")

    class Elsewhere(LocalVFS):
        def move(self, src, dst, *, overwrite=False):
            """A remote server that renames the file on its own side."""

    with pytest.raises(OSError, match="did not arrive"):
        _move([src], dst, vfs=Elsewhere())
    assert (dst / "a.txt").read_text() == "old"
    assert _names(dst) == ["a.txt"]


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs file permissions")
def test_an_item_in_a_read_only_folder_is_refused_before_it_is_copied(tmp_path):
    folder = tmp_path / "locked"
    inside = _write(folder / "p" / "f.txt", "data")
    dst = tmp_path / "dst"
    dst.mkdir()
    folder.chmod(0o500)
    try:
        with pytest.raises(PermissionError, match="read-only"):
            _move([folder / "p"], dst)
        assert inside.read_text() == "data"
        assert _names(dst) == []
    finally:
        folder.chmod(0o700)


def test_an_old_version_that_cannot_be_deleted_does_not_stop_the_other_items(tmp_path):
    dst = tmp_path / "dst"
    _write(dst / "a.txt", "old a")
    a, b = _write(tmp_path / "a.txt", "new a"), _write(tmp_path / "b.txt", "new b")

    with pytest.raises(OSError, match=r"The move is complete.*a_1\.txt"):
        _move([a, b], dst, vfs=_Locked())
    assert (dst / "a.txt").read_text() == "new a"
    assert (dst / "a_1.txt").read_text() == "old a"
    assert (dst / "b.txt").read_text() == "new b"
    assert _names(dst) == ["a.txt", "a_1.txt", "b.txt"]


def test_a_new_link_that_points_nowhere_is_not_replaced_by_the_old_version(tmp_path):
    src = tmp_path / "x"
    src.symlink_to("missing")
    dst = tmp_path / "dst"
    _write(dst / "x", "old")

    class Halfway(LocalVFS):
        def move(self, src, dst, *, overwrite=False):
            dst.symlink_to("missing")
            raise PermissionError("cannot remove the source")

    with pytest.raises(OSError, match="is now 'x_1'"):
        _move([src], dst, vfs=Halfway())
    assert (dst / "x").is_symlink()
    assert (dst / "x_1").read_text() == "old"


def test_local_move_never_puts_a_link_over_its_own_target(tmp_path):
    real = _write(tmp_path / "dst" / "a.txt", "data")
    link = tmp_path / "a.txt"
    link.symlink_to(real)
    with pytest.raises(FileExistsError):
        LocalVFS().move(link, real)
    assert real.read_text() == "data"
    assert not real.is_symlink()


# ── Links ────────────────────────────────────────────────────────────────────


def test_overwriting_a_link_that_the_moved_link_leads_through_is_refused(tmp_path):
    real = _write(tmp_path / "real.txt", "data")
    dst = tmp_path / "dst"
    dst.mkdir()
    (dst / "x").symlink_to(real)
    link = tmp_path / "x"
    link.symlink_to(dst / "x")
    with pytest.raises(OSError, match="leads to it"):
        _move([link], dst)
    assert (dst / "x").read_text() == "data"
    with pytest.raises(FileExistsError):
        LocalVFS().move(link, dst / "x")
    assert link.read_text() == "data"


@pytest.mark.parametrize("link_first", [False, True])
def test_the_target_of_another_selected_link_can_be_overwritten(tmp_path, link_first):
    dst = tmp_path / "dst"
    _write(dst / "a.txt", "old")
    new = _write(tmp_path / "a.txt", "new")
    latest = tmp_path / "latest"
    latest.symlink_to(dst / "a.txt")
    _move([latest, new] if link_first else [new, latest], dst)
    assert (dst / "a.txt").read_text() == "new"
    assert (dst / "latest").read_text() == "new"


def test_a_link_that_points_nowhere_is_a_conflict_too(tmp_path):
    dst = tmp_path / "dst"
    dst.mkdir()
    (dst / "x").symlink_to("missing")
    src = _write(tmp_path / "x", "new")
    _move([src], dst, ConflictAction.SKIP)
    assert (dst / "x").is_symlink()
    assert src.read_text() == "new"
    with pytest.raises(FileExistsError):
        LocalVFS().move(src, dst / "x")


def test_hard_links_can_be_overwritten(tmp_path):
    dst = tmp_path / "dst"
    old = _write(dst / "a.txt", "data")
    src = tmp_path / "a.txt"
    src.hardlink_to(old)
    other = _write(tmp_path / "b.txt", "b")
    _move([src, other], dst)
    assert (dst / "a.txt").read_text() == "data"
    assert (dst / "b.txt").read_text() == "b"
    assert not src.exists()
    assert _names(dst) == ["a.txt", "b.txt"]


@pytest.mark.parametrize("make", [
    lambda p: p.write_text("data"),
    lambda p: p.symlink_to("missing"),
])
def test_local_move_still_changes_letter_case(tmp_path, make):
    old, new = tmp_path / "name", tmp_path / "NAME"
    make(old)
    LocalVFS().move(old, new)
    assert _names(tmp_path) == ["NAME"]


# ── What the user is told, and a second try ──────────────────────────────────


class _Locked(LocalVFS):
    def delete(self, path):
        raise PermissionError("locked")


def test_an_undeleted_old_version_is_named_when_a_later_item_fails(tmp_path):
    dst = tmp_path / "dst"
    _write(dst / "a.txt", "old a")
    a = _write(tmp_path / "a.txt", "new a")
    with pytest.raises(OSError, match=r"missing.*could not be deleted: a_1\.txt"):
        _move([a, tmp_path / "missing"], dst, vfs=_Locked())
    assert (dst / "a_1.txt").read_text() == "old a"


def test_an_undeleted_old_version_is_named_after_cancel(tmp_path):
    dst = tmp_path / "dst"
    _write(dst / "a.txt", "old a")
    a, b = _write(tmp_path / "a.txt", "new a"), _write(tmp_path / "b.txt", "new b")
    cancel = threading.Event()
    cmd = ProgressMoveCmd(
        [a, b], dst, _Locked(), cancel, lambda *_: cancel.set(),
        conflict_resolver=PreCopyConflictResolver(ConflictAction.OVERWRITE),
    )
    with pytest.raises(OSError, match=r"could not be deleted: a_1\.txt"):
        cmd.execute()
    assert b.read_text() == "new b"


def test_a_very_long_name_keeps_the_hidden_backup_and_goes_on(tmp_path):
    dst = tmp_path / "dst"
    name = "n" * 254
    _write(dst / name, "old")
    long, other = _write(tmp_path / name, "new"), _write(tmp_path / "b.txt", "b")
    with pytest.raises(OSError, match=r"The move is complete.*\.biome_bak_"):
        _move([long, other], dst, vfs=_Locked())
    assert (dst / name).read_text() == "new"
    assert (dst / "b.txt").read_text() == "b"
    assert sorted(p.read_text() for p in dst.iterdir()) == ["b", "new", "old"]


def test_a_second_run_asks_again(tmp_path):
    """Overwrite All must not carry over: after a failure the source may be incomplete."""
    dst = tmp_path / "dst"
    src = _write(tmp_path / "a.txt", "new")
    _write(dst / "a.txt", "old")
    asked = []
    resolver = ConflictResolver()

    def answer(_src, _dst, res):
        asked.append(_dst)
        res.reply(ConflictAction.OVERWRITE_ALL if len(asked) == 1 else ConflictAction.SKIP)

    resolver.on_conflict = answer
    cmd = ProgressMoveCmd(
        [src], dst, LocalVFS(), threading.Event(), lambda *_: None, conflict_resolver=resolver
    )
    cmd.execute()
    src.write_text("incomplete")
    cmd.execute()
    assert len(asked) == 2
    assert (dst / "a.txt").read_text() == "new"


# ── Remote panes and archive files ───────────────────────────────────────────


def test_a_move_to_a_remote_folder_is_refused_without_a_connection(tmp_path, monkeypatch):
    from biome_fm.models.vfs_router import VFSRouter

    monkeypatch.chdir(tmp_path)
    src = _write(tmp_path / "a.txt", "data")
    with pytest.raises(OSError, match="between a local and a remote folder"):
        _move([src], Path("sftp://u@host/dir"), vfs=VFSRouter())
    assert _names(tmp_path) == ["a.txt"]


def test_an_archive_file_is_moved_and_can_replace_an_old_one(tmp_path):
    from biome_fm.models.vfs_router import VFSRouter

    src = _write(tmp_path / "a.zip", "new")
    dst = tmp_path / "dst"
    _write(dst / "a.zip", "old")
    _move([src], dst, vfs=VFSRouter())
    assert _names(dst) == ["a.zip"]
    assert (dst / "a.zip").read_text() == "new"
    assert not src.exists()
