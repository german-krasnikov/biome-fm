"""Unit tests for duplicate file finder (pure Python, no Qt)."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from biome_fm.presenters.duplicate_presenter import _file_hash, find_duplicates


def _write(p: Path, content: bytes) -> Path:
    p.write_bytes(content)
    return p


def test_identical_files_grouped(tmp_path):
    content = b"hello world"
    _write(tmp_path / "a.txt", content)
    _write(tmp_path / "b.txt", content)
    groups = find_duplicates(tmp_path, [False])
    assert len(groups) == 1
    assert len(groups[0].paths) == 2
    assert groups[0].size == len(content)


def test_no_duplicates_empty(tmp_path):
    _write(tmp_path / "a.txt", b"aaa")
    _write(tmp_path / "b.txt", b"bbb")
    assert find_duplicates(tmp_path, [False]) == []


def test_cancel_returns_empty(tmp_path):
    _write(tmp_path / "a.txt", b"x")
    _write(tmp_path / "b.txt", b"x")
    assert find_duplicates(tmp_path, [True]) == []


def test_different_content_not_grouped(tmp_path):
    _write(tmp_path / "a.txt", b"foo")
    _write(tmp_path / "b.txt", b"bar")
    assert find_duplicates(tmp_path, [False]) == []


def test_file_hash_consistent(tmp_path):
    p = _write(tmp_path / "f.txt", b"consistent")
    assert _file_hash(p) == _file_hash(p)
    assert _file_hash(p) is not None


def test_size_filter_skips_different_sizes(tmp_path):
    """Files with different sizes must not end up in a group."""
    _write(tmp_path / "a.txt", b"short")
    _write(tmp_path / "b.txt", b"longer content")
    assert find_duplicates(tmp_path, [False]) == []


def test_three_identical_files_one_group(tmp_path):
    content = b"same"
    for name in ("x.txt", "y.txt", "z.txt"):
        _write(tmp_path / name, content)
    groups = find_duplicates(tmp_path, [False])
    assert len(groups) == 1
    assert len(groups[0].paths) == 3


# ── Links, and the last check before the trash ───────────────────────────────


def test_symlinks_are_ignored(tmp_path):
    real = _write(tmp_path / "z_real.txt", b"data")
    (tmp_path / "a_link.txt").symlink_to(real)
    assert find_duplicates(tmp_path, [False]) == []


def test_hard_links_count_once(tmp_path):
    first = _write(tmp_path / "a.txt", b"data")
    (tmp_path / "b.txt").hardlink_to(first)
    assert find_duplicates(tmp_path, [False]) == []
    _write(tmp_path / "c.txt", b"data")
    groups = find_duplicates(tmp_path, [False])
    assert [len(g.paths) for g in groups] == [2]


def test_overlapping_roots_do_not_list_a_file_twice(tmp_path):
    (tmp_path / "sub").mkdir()
    _write(tmp_path / "sub" / "a.txt", b"data")
    assert find_duplicates([tmp_path, tmp_path / "sub"], [False]) == []


@pytest.fixture
def trash(monkeypatch):
    moved = []

    def fake(path):
        moved.append(Path(path))
        os.unlink(path)

    monkeypatch.setattr("biome_fm.commands.trash_cmd._send2trash", fake)
    return moved


def _group(*paths):
    from biome_fm.presenters.duplicate_presenter import DupGroup

    return DupGroup(hash="h", paths=list(paths), size=4)


def test_trash_keeps_the_first_file_of_each_group(tmp_path, trash):
    from biome_fm.presenters.duplicate_presenter import trash_duplicates

    a, b, c = (_write(tmp_path / n, b"data") for n in "abc")
    result = trash_duplicates([_group(a, b, c)])
    assert result.moved == trash == [b, c]
    assert result.skipped == []
    assert a.read_bytes() == b"data"


def _change(kept, path):
    st = path.stat()
    path.write_bytes(b"DATA")
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))  # same size and time


def _remove_kept(kept, path):
    kept.unlink()


def _link_kept(kept, path):
    kept.unlink()
    kept.symlink_to(path)


def _hard_link(kept, path):
    path.unlink()
    path.hardlink_to(kept)


@pytest.mark.parametrize(("change", "reason"), [
    (_change, "no longer equal"),
    (_remove_kept, "kept file is gone"),
    (_link_kept, "kept file is gone"),
    (_hard_link, "same file"),
])
def test_files_that_changed_after_the_scan_are_skipped(tmp_path, trash, change, reason):
    import filecmp

    from biome_fm.presenters.duplicate_presenter import trash_duplicates

    kept, path = _write(tmp_path / "a", b"data"), _write(tmp_path / "b", b"data")
    filecmp.cmp(kept, path, shallow=False)  # an older result is in the cache
    change(kept, path)
    result = trash_duplicates([_group(kept, path)])
    assert result.moved == trash == []
    assert reason in result.skipped[0]
    assert path.exists()


def test_a_trash_error_is_reported_and_the_others_go_on(tmp_path, monkeypatch):
    from biome_fm.presenters.duplicate_presenter import trash_duplicates

    a, b, c = (_write(tmp_path / n, b"data") for n in "abc")

    def fake(path):
        if path == str(b):
            raise PermissionError("no trash here")

    monkeypatch.setattr("biome_fm.commands.trash_cmd._send2trash", fake)
    result = trash_duplicates([_group(a, b, c)])
    assert result.moved == [c]
    assert result.skipped == [f"{b} (no trash here)"]


def test_empty_files_are_ignored(tmp_path):
    for name in ("a/__init__.py", "b/__init__.py"):
        (tmp_path / name).parent.mkdir()
        _write(tmp_path / name, b"")
    assert find_duplicates(tmp_path, [False]) == []


@pytest.mark.parametrize("name", [
    ".git", ".hg", ".svn", "X.app", "X.framework", "X.bundle", "X.photoslibrary", "X.APP",
])
def test_folders_that_must_stay_complete_are_not_entered(tmp_path, name):
    inside = tmp_path / "sub" / name / "deep"
    inside.mkdir(parents=True)
    _write(inside / "one", b"data")
    _write(inside / "two", b"data")
    _write(tmp_path / "three", b"data")
    assert find_duplicates(tmp_path, [False]) == []
