"""Tests for replace_when_complete — the old version stays until the new one is complete."""
from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from biome_fm.utils.replace_file import replace_when_complete


def _names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def test_the_new_version_takes_the_place_of_the_old_one(tmp_path: Path) -> None:
    dst = tmp_path / "a.txt"
    dst.write_text("old")
    with replace_when_complete(dst) as tmp:
        tmp.write_text("new")
        assert dst.read_text() == "old"
    assert dst.read_text() == "new"
    assert _names(tmp_path) == ["a.txt"]


@pytest.mark.parametrize("folder", [False, True])
def test_a_failure_keeps_the_old_version_and_no_temporary_file(tmp_path: Path, folder: bool) -> None:
    dst = tmp_path / "a.txt"
    dst.write_text("old")
    with pytest.raises(OSError, match="disk full"), replace_when_complete(dst) as tmp:
        if folder:
            tmp.mkdir()
            (tmp / "x").write_text("half")
        else:
            tmp.write_text("half")
        raise OSError("disk full")
    assert dst.read_text() == "old"
    assert _names(tmp_path) == ["a.txt"]


@pytest.mark.skipif(not hasattr(os, "chflags"), reason="macOS file flags")
def test_a_locked_file_can_take_the_place_and_stays_locked(tmp_path: Path) -> None:
    dst = tmp_path / "a.txt"
    dst.write_text("old")
    with replace_when_complete(dst) as tmp:
        tmp.write_text("new")
        os.chflags(tmp, stat.UF_IMMUTABLE)  # what copystat does with a locked source
    locked = os.lstat(dst).st_flags & stat.UF_IMMUTABLE
    os.chflags(dst, 0)
    assert locked
    assert dst.read_text() == "new"
