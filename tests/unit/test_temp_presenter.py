"""Unit tests for temp_presenter — TDD red phase first."""
from __future__ import annotations

import os
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


def _make_entry(name: str, size: int = 100, mtime_offset: float = 0) -> MagicMock:
    """Build a fake os.DirEntry."""
    e = MagicMock(spec=os.DirEntry)
    e.name = name
    e.path = f"/tmp/{name}"
    stat = MagicMock()
    stat.st_size = size
    stat.st_mtime = time.time() - mtime_offset
    e.stat.return_value = stat
    return e


def test_list_entries_finds_files():
    from biome_fm.presenters.temp_presenter import TempEntry, list_temp_entries

    fake = [_make_entry("foo.tmp", 512, 86400), _make_entry("bar.log", 256, 0)]
    with patch("os.scandir", return_value=iter(fake)):
        result = list_temp_entries()
    assert len(result) == 2
    assert all(isinstance(r, TempEntry) for r in result)
    assert result[0].path == Path("/tmp/foo.tmp")
    assert result[0].size == 512
    assert result[0].age_days == pytest.approx(1.0, abs=0.1)


def test_list_entries_skips_permission_error():
    from biome_fm.presenters.temp_presenter import list_temp_entries

    bad = _make_entry("locked.tmp")
    bad.stat.side_effect = PermissionError("nope")
    good = _make_entry("ok.tmp", 100, 0)

    with patch("os.scandir", return_value=iter([bad, good])):
        result = list_temp_entries()
    assert len(result) == 1
    assert result[0].path == Path("/tmp/ok.tmp")


def test_delete_entries_removes_files(tmp_path: Path):
    from biome_fm.presenters.temp_presenter import TempEntry, delete_entries

    f1 = tmp_path / "a.tmp"
    f2 = tmp_path / "b.tmp"
    f1.write_text("x")
    f2.write_text("y")

    entries = [TempEntry(f1, 1, 0.0), TempEntry(f2, 1, 0.0)]
    count = delete_entries(entries)

    assert count == 2
    assert not f1.exists()
    assert not f2.exists()


def test_delete_entries_skips_missing(tmp_path: Path):
    from biome_fm.presenters.temp_presenter import TempEntry, delete_entries

    ghost = tmp_path / "gone.tmp"
    # doesn't exist — should not raise
    count = delete_entries([TempEntry(ghost, 0, 0.0)])
    assert count == 0


# ── What counts as old, and links ────────────────────────────────────────────


def _aged(path: Path, days: float) -> Path:
    when = time.time() - days * 86400
    os.utime(path, (when, when))
    return path


def test_a_folder_with_a_young_file_inside_is_not_old(tmp_path: Path):
    from biome_fm.presenters.temp_presenter import TempEntry, old_entries

    busy, idle = tmp_path / "busy", tmp_path / "idle"
    for folder, days in ((busy, 1), (idle, 20)):
        (folder / "sub").mkdir(parents=True)
        (folder / "sub" / "f").write_text("x")
        for path in (folder / "sub" / "f", folder / "sub", folder):
            _aged(path, 20)
        _aged(folder / "sub" / "f", days)
    young = tmp_path / "young.txt"
    young.write_text("x")
    entries = [TempEntry(busy, 0, 20.0), TempEntry(idle, 0, 20.0), TempEntry(young, 1, 1.0)]
    assert [e.path.name for e in old_entries(entries)] == ["idle"]


def test_a_file_changed_after_the_list_was_made_is_not_old(tmp_path: Path):
    from biome_fm.presenters.temp_presenter import TempEntry, old_entries

    f = tmp_path / "f"
    f.write_text("x")
    assert old_entries([TempEntry(f, 1, 20.0)]) == []


def test_delete_entries_removes_a_link_but_not_its_target(tmp_path: Path):
    from biome_fm.presenters.temp_presenter import TempEntry, delete_entries

    target = tmp_path / "target"
    target.mkdir()
    (target / "keep.txt").write_text("keep")
    link = tmp_path / "link"
    link.symlink_to(target, target_is_directory=True)
    assert delete_entries([TempEntry(link, 0, 20.0)]) == 1
    assert not link.is_symlink()
    assert (target / "keep.txt").read_text() == "keep"


def test_list_uses_the_age_of_a_link_not_of_its_target(tmp_path: Path):
    from biome_fm.presenters.temp_presenter import list_temp_entries

    old = tmp_path / "old"
    old.write_text("x")
    _aged(old, 20)
    folder = tmp_path / "tmp"
    folder.mkdir()
    (folder / "link").symlink_to(old)
    (folder / "broken").symlink_to(tmp_path / "missing")
    with patch("tempfile.gettempdir", return_value=str(folder)):
        ages = {e.path.name: e.age_days for e in list_temp_entries()}
    assert sorted(ages) == ["broken", "link"]
    assert ages["link"] < 1
