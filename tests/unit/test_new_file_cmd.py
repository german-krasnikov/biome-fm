"""Tests for NewFileCmd."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from biome_fm.commands.new_file_cmd import NewFileCmd


def test_creates_file(tmp_path: Path) -> None:
    p = tmp_path / "hello.txt"
    NewFileCmd(p).execute()
    assert p.exists()


def test_writes_content(tmp_path: Path) -> None:
    p = tmp_path / "script.py"
    NewFileCmd(p, b"# hello\n").execute()
    assert p.read_bytes() == b"# hello\n"


def test_execute_creates_file(tmp_path: Path) -> None:
    """Regression guard: execute() still creates the file after undo() removal."""
    p = tmp_path / "guard.txt"
    NewFileCmd(p, b"content").execute()
    assert p.exists()
    assert p.read_bytes() == b"content"


def test_an_existing_file_is_refused_and_kept(tmp_path: Path) -> None:
    p = tmp_path / "notes.txt"
    p.write_text("precious")
    with pytest.raises(FileExistsError, match=r"'notes\.txt' already exists"):
        NewFileCmd(p).execute()
    assert p.read_text() == "precious"


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks require admin or Developer Mode on Windows")
def test_a_link_that_points_nowhere_is_refused(tmp_path: Path) -> None:
    p = tmp_path / "link"
    p.symlink_to(tmp_path / "missing")
    with pytest.raises(FileExistsError):
        NewFileCmd(p).execute()
    assert not (tmp_path / "missing").exists()
