"""Unit tests for EditorPresenter (Feature #18)."""
from __future__ import annotations

import codecs
import os
import sys
from pathlib import Path

import pytest

from biome_fm.presenters.editor_presenter import EditorPresenter


class _MockEditorView:
    def __init__(self, text: str = "") -> None:
        self._text = text

    def toPlainText(self) -> str:
        return self._text

    def setPlainText(self, text: str) -> None:
        self._text = text


def test_save_writes_file(tmp_path: Path) -> None:
    f = tmp_path / "test.txt"
    f.write_text("original")
    view = _MockEditorView("modified content")
    presenter = EditorPresenter(view, f)
    presenter.save()
    assert f.read_text() == "modified content"


def test_is_modified(tmp_path: Path) -> None:
    f = tmp_path / "test.txt"
    f.write_text("hello")
    view = _MockEditorView("hello")
    presenter = EditorPresenter(view, f)
    assert not presenter.is_modified()
    view.setPlainText("hello changed")
    assert presenter.is_modified()


def _editor(path: Path) -> tuple[_MockEditorView, EditorPresenter]:
    view = _MockEditorView()
    presenter = EditorPresenter(view, path)
    presenter.load()
    return view, presenter


def test_a_failed_save_restores_the_old_file(tmp_path: Path, monkeypatch) -> None:
    f = tmp_path / "data.txt"
    f.write_text("original")
    inode = f.stat().st_ino
    view, presenter = _editor(f)
    view.setPlainText("a much longer text than before")

    def disk_full(_fd: int) -> None:
        assert f.read_text() != "original"  # the write is under way
        raise OSError("disk full")

    monkeypatch.setattr(os, "fsync", disk_full)
    with pytest.raises(OSError, match="disk full"):
        presenter.save()
    assert f.read_text() == "original"
    assert f.stat().st_ino == inode
    assert presenter.is_modified()
    assert [p.name for p in tmp_path.iterdir()] == ["data.txt"]


def test_the_backup_is_kept_and_named_if_it_cannot_be_restored(tmp_path: Path, monkeypatch) -> None:
    import shutil

    f = tmp_path / "data.txt"
    f.write_text("original")
    view, presenter = _editor(f)
    view.setPlainText("modified")
    copyfile = shutil.copyfile

    def broken_disk(src, dst, **kwargs):
        if Path(dst) == f:
            raise OSError("still full")
        return copyfile(src, dst, **kwargs)

    def disk_full(_fd: int) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "fsync", disk_full)
    monkeypatch.setattr(shutil, "copyfile", broken_disk)
    with pytest.raises(OSError, match=r"disk full.*old version is in .*\.biome_bak_"):
        presenter.save()
    backup = next(p for p in tmp_path.iterdir() if p != f)
    assert backup.read_text() == "original"


@pytest.mark.parametrize("data", [
    "ä\r\nb\r\n".encode(),
    codecs.BOM_UTF8 + "ä\n".encode(),
    codecs.BOM_UTF16_LE + "ä\r\n😀".encode("utf-16-le"),
    codecs.BOM_UTF16_BE + "ä\n".encode("utf-16-be"),
    b"a\rb\r",
    b"mixed\r\nline\nends\r",
    b"",
    b"no end",
])
def test_an_unchanged_file_is_saved_byte_for_byte(tmp_path: Path, data: bytes) -> None:
    f = tmp_path / "a.txt"
    f.write_bytes(data)
    _view, presenter = _editor(f)
    assert presenter.read_only == ""
    presenter.save()
    assert f.read_bytes() == data


@pytest.mark.parametrize(("data", "expected"), [
    (b"a\r\nb", b"a\r\nb\r\nc"),
    (b"a\rb", b"a\rb\rc"),
    (b"a\nb", b"a\nb\nc"),
    (b"a\r\nb\r\nc\nd", b"a\r\nb\r\nc\r\nd\r\nc"),
    (codecs.BOM_UTF8 + b"a\r\nb", codecs.BOM_UTF8 + b"a\r\nb\r\nc"),
    (codecs.BOM_UTF16_LE + "a\nb".encode("utf-16-le"),
     codecs.BOM_UTF16_LE + "a\nb\nc".encode("utf-16-le")),
    (codecs.BOM_UTF16_BE + "a\nb".encode("utf-16-be"),
     codecs.BOM_UTF16_BE + "a\nb\nc".encode("utf-16-be")),
])
def test_a_changed_file_keeps_encoding_and_line_ends(tmp_path: Path, data: bytes, expected: bytes) -> None:
    f = tmp_path / "a.txt"
    f.write_bytes(data)
    view, presenter = _editor(f)
    assert "\r" not in view.toPlainText()
    view.setPlainText(view.toPlainText() + "\nc")
    presenter.save()
    assert f.read_bytes() == expected


@pytest.mark.parametrize("data", [
    b"caf\xe9",  # Latin-1
    b"\x89PNG\r\n\x1a\n\0\0",
    b"text with \0 inside",
    codecs.BOM_UTF16_LE + b"\x00\xd8a\x00",  # half a character
    codecs.BOM_UTF32_LE + "a".encode("utf-32-le"),
])
def test_other_content_is_read_only(tmp_path: Path, data: bytes) -> None:
    f = tmp_path / "a.bin"
    f.write_bytes(data)
    view, presenter = _editor(f)
    assert presenter.read_only
    view.setPlainText("changed")
    assert not presenter.is_modified()
    with pytest.raises(OSError, match="read-only"):
        presenter.save()
    assert f.read_bytes() == data


def test_a_path_that_is_no_local_file_is_read_only(tmp_path: Path) -> None:
    for path in (tmp_path, Path("sftp:/host/a.txt")):
        assert _editor(path)[1].read_only


def test_permissions_links_and_hard_links_survive(symlink_capable, tmp_path: Path) -> None:
    folder = tmp_path / "real"
    folder.mkdir()
    real, hard, link = folder / "run.sh", tmp_path / "hard.sh", tmp_path / "link.sh"
    real.write_text("echo old")
    if sys.platform != "win32":
        real.chmod(0o755)
    hard.hardlink_to(real)
    link.symlink_to(real)
    view, presenter = _editor(link)
    view.setPlainText("echo new")
    presenter.save()
    assert link.is_symlink()
    assert real.read_text() == hard.read_text() == "echo new"
    if sys.platform != "win32":
        assert real.stat().st_mode & 0o777 == 0o755  # Unix modes not preserved on Windows
    assert [p.name for p in folder.iterdir()] == ["run.sh"]


def test_a_write_protected_file_is_not_replaced(tmp_path: Path) -> None:
    if os.name == "nt" or os.geteuid() == 0:
        pytest.skip("needs file permissions")
    f = tmp_path / "a.txt"
    f.write_text("original")
    f.chmod(0o444)
    view, presenter = _editor(f)
    view.setPlainText("changed")
    with pytest.raises(PermissionError):
        presenter.save()
    assert f.read_text() == "original"
    assert [p.name for p in tmp_path.iterdir()] == ["a.txt"]


def test_a_change_on_disk_is_noticed(tmp_path: Path) -> None:
    f = tmp_path / "a.txt"
    f.write_text("one")
    st = f.stat()
    view, presenter = _editor(f)
    assert not presenter.changed_on_disk()
    f.write_text("two")
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))  # same size and time
    assert presenter.changed_on_disk()
    view.setPlainText("mine")
    presenter.save()
    assert not presenter.changed_on_disk()
    f.unlink()
    assert presenter.changed_on_disk()
