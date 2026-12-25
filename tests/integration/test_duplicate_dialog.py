"""Integration tests for DuplicateFinderDialog."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QMessageBox
from pytestqt.qtbot import QtBot

from biome_fm.views.duplicate_panel import DuplicateFinderDialog


def _write(p: Path, content: bytes) -> Path:
    p.write_bytes(content)
    return p


def _wait_for_scan(dlg: DuplicateFinderDialog, qtbot: QtBot, timeout: int = 3000) -> None:
    """Poll until the background scan completes (progress bar goes determinate)."""
    def _done():
        return dlg._progress.maximum() > 0

    qtbot.waitUntil(_done, timeout=timeout)


def test_dialog_shows_groups(tmp_path, qtbot):
    content = b"duplicate content"
    _write(tmp_path / "a.txt", content)
    _write(tmp_path / "b.txt", content)

    dlg = DuplicateFinderDialog(tmp_path)
    qtbot.addWidget(dlg)
    dlg.show()
    _wait_for_scan(dlg, qtbot)

    assert dlg._tree.topLevelItemCount() == 1
    for skipped in ("empty files", ".git", ".app"):
        assert skipped in dlg._status.text()
    group_item = dlg._tree.topLevelItem(0)
    assert group_item.childCount() == 2


def _click_delete(tmp_path, qtbot, monkeypatch, answer, trash):
    """Return the paths sent to the trash, the question, and the shown messages."""
    trashed: list[Path] = []
    asked: list[tuple] = []
    told: list[str] = []

    def fake_trash(path: str) -> None:
        trash(path)
        trashed.append(Path(path))

    monkeypatch.setattr("biome_fm.commands.trash_cmd._send2trash", fake_trash)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a) or answer)
    for kind in ("information", "warning"):
        monkeypatch.setattr(QMessageBox, kind, lambda *a, **k: told.append(a[2]))
    dlg = DuplicateFinderDialog(tmp_path)
    qtbot.addWidget(dlg)
    dlg.show()
    _wait_for_scan(dlg, qtbot)
    assert dlg._del_btn.isEnabled()
    dlg._del_btn.click()
    return trashed, asked, told


def test_delete_button_asks_and_keeps_the_first_file(tmp_path, qtbot, monkeypatch):
    for name in ("a.txt", "b.txt", "c.txt"):
        _write(tmp_path / name, b"same")
    trashed, asked, told = _click_delete(
        tmp_path, qtbot, monkeypatch, QMessageBox.StandardButton.Yes, lambda p: None
    )
    assert len(trashed) == 2
    text, _buttons, default = asked[0][2:]
    assert "2 files (8 B)" in text
    assert "first file of each group stays" in text
    assert default == QMessageBox.StandardButton.Cancel
    assert told == ["2 of 2 moved to the trash."]


def test_delete_button_answered_with_cancel_deletes_nothing(tmp_path, qtbot, monkeypatch):
    for name in ("a.txt", "b.txt"):
        _write(tmp_path / name, b"same")
    trashed, asked, told = _click_delete(
        tmp_path, qtbot, monkeypatch, QMessageBox.StandardButton.Cancel, lambda p: None
    )
    assert (trashed, len(asked), told) == ([], 1, [])
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.txt", "b.txt"]


def test_files_that_could_not_be_moved_are_named(tmp_path, qtbot, monkeypatch):
    for name in ("a.txt", "b.txt"):
        _write(tmp_path / name, b"same")

    def broken(path: str) -> None:
        raise PermissionError("no trash here")

    _, _, told = _click_delete(tmp_path, qtbot, monkeypatch, QMessageBox.StandardButton.Yes, broken)
    assert "0 of 1" in told[0]
    assert "no trash here" in told[0]


def test_cancel_on_close_no_crash(tmp_path, qtbot):
    _write(tmp_path / "a.txt", b"x")
    _write(tmp_path / "b.txt", b"x")

    dlg = DuplicateFinderDialog(tmp_path)
    qtbot.addWidget(dlg)
    dlg.show()
    dlg.close()  # should set cancel flag, join thread, and not crash
    assert dlg._cancel[0] is True
    assert not dlg._thread.is_alive()
