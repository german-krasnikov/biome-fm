"""Integration tests for EditorDialog (Feature #18)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QMessageBox

from biome_fm.views.editor_dialog import EditorDialog


@pytest.fixture(autouse=True)
def _no_real_question(monkeypatch) -> None:
    """A dialog with unsaved text asks when the test closes it. A real question would block."""
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Discard)


def test_loads_content(qtbot, tmp_path: Path) -> None:
    f = tmp_path / "hello.txt"
    f.write_text("line one\nline two\n")
    dlg = EditorDialog(f)
    qtbot.addWidget(dlg)
    assert "line one" in dlg._editor.toPlainText()
    assert dlg.windowTitle() == "hello.txt"


def test_highlighter_applied_to_python_file(qtbot, tmp_path: Path) -> None:
    f = tmp_path / "test.py"
    f.write_text("def foo(): pass\n")
    dlg = EditorDialog(f)
    qtbot.addWidget(dlg)
    assert dlg._highlighter is not None
    assert dlg._editor.document().characterCount() > 0


def test_ctrl_s_saves(qtbot, tmp_path: Path) -> None:
    f = tmp_path / "save_me.txt"
    f.write_text("original")
    dlg = EditorDialog(f)
    qtbot.addWidget(dlg)
    dlg._editor.setPlainText("updated content")
    saved_paths: list[Path] = []
    dlg.saved.connect(saved_paths.append)
    qtbot.keyClick(dlg, Qt.Key_S, Qt.ControlModifier)
    assert f.read_text() == "updated content"
    assert saved_paths == [f]


def test_escape_prompts_when_modified(qtbot, tmp_path: Path, monkeypatch) -> None:
    f = tmp_path / "esc.txt"
    f.write_text("original")
    dlg = EditorDialog(f)
    qtbot.addWidget(dlg)
    dlg.show()

    dlg._editor.setPlainText("modified")
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Cancel)
    qtbot.keyClick(dlg, Qt.Key.Key_Escape)
    assert dlg.isVisible()
    assert f.read_text() == "original"


def test_escape_save_writes_file(qtbot, tmp_path: Path, monkeypatch) -> None:
    f = tmp_path / "esc2.txt"
    f.write_text("original")
    dlg = EditorDialog(f)
    qtbot.addWidget(dlg)
    dlg.show()
    dlg._editor.setPlainText("saved via escape")
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Save)
    qtbot.keyClick(dlg, Qt.Key.Key_Escape)
    assert f.read_text() == "saved via escape"


# ── A save changes nothing but the text ──────────────────────────────────────


def _open(qtbot, path: Path) -> EditorDialog:
    dlg = EditorDialog(path)
    qtbot.addWidget(dlg)
    dlg.show()
    return dlg


def _type(dlg: EditorDialog, text: str) -> None:
    dlg._editor.moveCursor(QTextCursor.MoveOperation.End)
    dlg._editor.insertPlainText(text)


def _answer(monkeypatch, reply) -> list[tuple]:
    asked: list[tuple] = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a) or reply)
    return asked


@pytest.mark.parametrize("text", [
    "10\u00a0km\r\n",  # non-breaking space
    "a\u2028b\n",  # line separator that belongs to the text
    "tab\tform\x0cfeed\x0b\x85 ideographic\u3000space \u200b\ufeff \U0001f600\n",
])
def test_special_characters_survive_a_save(qtbot, tmp_path: Path, text: str) -> None:
    f = tmp_path / "a.txt"
    f.write_bytes(text.encode())
    dlg = _open(qtbot, f)
    assert dlg._presenter.read_only == ""
    assert not dlg._presenter.is_modified()
    assert dlg._save()
    assert f.read_bytes() == text.encode()
    _type(dlg, "x")
    assert dlg._save()
    assert f.read_bytes() == (text + "x").encode()


def test_shift_enter_is_saved_as_a_line_end(qtbot, tmp_path: Path) -> None:
    f = tmp_path / "a.txt"
    f.write_bytes(b"a\r\n")
    dlg = _open(qtbot, f)
    _type(dlg, "b\u2028c")
    assert dlg._save()
    assert f.read_bytes() == b"a\r\nb\r\nc"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows charmap codec cannot encode \\u2029")
def test_a_character_that_the_editor_cannot_keep_makes_the_file_read_only(qtbot, tmp_path: Path) -> None:
    f = tmp_path / "a.txt"
    f.write_text("a\u2029b")
    dlg = _open(qtbot, f)
    assert dlg._editor.isReadOnly()
    assert not dlg._save()
    assert f.read_text() == "a\u2029b"


def test_a_binary_file_opens_read_only_with_a_note(qtbot, tmp_path: Path, monkeypatch) -> None:
    f = tmp_path / "a.bin"
    f.write_bytes(b"one\0one\xff")
    dlg = _open(qtbot, f)
    asked = _answer(monkeypatch, QMessageBox.StandardButton.Save)
    assert dlg._editor.isReadOnly()
    assert dlg._read_only_note.isVisible()
    assert "binary" in dlg._read_only_note.text()
    dlg._find_bar._find_input.setText("one")
    dlg._find_bar._repl_input.setText("two")
    dlg._find_bar._replace_one()
    dlg._find_bar._replace_all()
    assert "two" not in dlg._editor.toPlainText()
    qtbot.keyClick(dlg, Qt.Key_S, Qt.ControlModifier)
    dlg.close()
    assert not dlg.isVisible()
    assert asked == []
    assert f.read_bytes() == b"one\0one\xff"


def test_an_editable_file_shows_no_note(qtbot, tmp_path: Path) -> None:
    f = tmp_path / "a.txt"
    f.write_text("a")
    dlg = _open(qtbot, f)
    assert not dlg._read_only_note.isVisible()
    assert not dlg._editor.isReadOnly()


@pytest.mark.parametrize("answer", [
    QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.Cancel,
])
def test_a_file_that_changed_on_disk_is_not_overwritten_unasked(
    qtbot, tmp_path: Path, monkeypatch, answer
) -> None:
    f = tmp_path / "a.txt"
    f.write_text("original")
    dlg = _open(qtbot, f)
    _type(dlg, " mine")
    f.write_text("theirs")
    asked = _answer(monkeypatch, answer)
    qtbot.keyClick(dlg, Qt.Key_S, Qt.ControlModifier)
    assert "changed on disk" in asked[0][2]
    assert asked[0][4] == QMessageBox.StandardButton.Cancel  # the default button
    saved = answer == QMessageBox.StandardButton.Yes
    assert f.read_text() == ("original mine" if saved else "theirs")
    assert dlg._presenter.is_modified() is not saved


@pytest.mark.parametrize("while_closing", [False, True])
def test_a_failed_save_shows_a_message_and_keeps_the_dialog(
    qtbot, tmp_path: Path, monkeypatch, while_closing: bool
) -> None:
    f = tmp_path / "a.txt"
    f.write_text("original")
    dlg = _open(qtbot, f)
    _type(dlg, " mine")

    def disk_full(_fd: int) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "fsync", disk_full)
    told: list[str] = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: told.append(a[2]))
    _answer(monkeypatch, QMessageBox.StandardButton.Save)
    saved: list[Path] = []
    dlg.saved.connect(saved.append)
    if while_closing:
        dlg.close()
    else:
        qtbot.keyClick(dlg, Qt.Key_S, Qt.ControlModifier)
    assert "disk full" in told[0]
    assert dlg.isVisible()
    assert dlg._presenter.is_modified()
    assert saved == []
    assert f.read_text() == "original"
    _answer(monkeypatch, QMessageBox.StandardButton.Discard)


def test_text_that_cannot_be_encoded_is_not_saved(qtbot, tmp_path: Path, monkeypatch) -> None:
    f = tmp_path / "a.txt"
    f.write_text("original")
    dlg = _open(qtbot, f)
    monkeypatch.setattr(dlg._editor, "toPlainText", lambda: "\ud800")
    told: list[str] = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: told.append(a[2]))
    assert not dlg._save()
    assert len(told) == 1
    assert f.read_text() == "original"
    _answer(monkeypatch, QMessageBox.StandardButton.Discard)
