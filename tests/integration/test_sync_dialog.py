"""Integration tests for SyncDialog."""
import os
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from biome_fm.models.file_item import FileItem
from biome_fm.presenters.compare_presenter import CompareEntry, CompareStatus
from biome_fm.presenters.sync_presenter import SyncResult
from biome_fm.views.sync_dialog import SyncDialog

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

LEFT_ROOT = Path("/left")
RIGHT_ROOT = Path("/right")


def _entry(name: str, status: CompareStatus, left=None, right=None) -> CompareEntry:
    return CompareEntry(name=name, status=status, left=left, right=right)


def _item(name: str, root: Path) -> FileItem:
    return FileItem(name=name, path=root / name, is_dir=False, size=512, modified=1.0)


@pytest.fixture
def entries():
    return [
        _entry("a.txt", CompareStatus.LEFT_ONLY, left=_item("a.txt", LEFT_ROOT)),
        _entry("b.txt", CompareStatus.RIGHT_ONLY, right=_item("b.txt", RIGHT_ROOT)),
        _entry("c.txt", CompareStatus.EQUAL,
               left=_item("c.txt", LEFT_ROOT), right=_item("c.txt", RIGHT_ROOT)),
    ]


def test_dialog_shows_entries(qtbot, entries):
    dlg = SyncDialog(entries, LEFT_ROOT, RIGHT_ROOT)
    qtbot.addWidget(dlg)
    assert dlg._table.rowCount() == 3


def test_sync_button_emits(qtbot, entries, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    dlg = SyncDialog(entries, LEFT_ROOT, RIGHT_ROOT)
    qtbot.addWidget(dlg)
    with qtbot.waitSignal(dlg.sync_requested, timeout=1000) as blocker:
        dlg._btn_ltr.click()
    checked_entries, direction, mirror = blocker.args
    assert direction == "left_to_right"
    assert mirror is False
    # only non-EQUAL rows are pre-checked
    assert all(e.status != CompareStatus.EQUAL for e in checked_entries)


@pytest.mark.parametrize("answer", [
    QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.Cancel,
])
def test_sync_asks_once_before_anything_happens(qtbot, entries, monkeypatch, answer):
    asked: list[tuple] = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a) or answer)
    dlg = SyncDialog(entries, LEFT_ROOT, RIGHT_ROOT)
    qtbot.addWidget(dlg)
    emitted: list[tuple] = []
    dlg.sync_requested.connect(lambda *a: emitted.append(a))
    dlg._mirror_chk.setChecked(True)
    dlg._btn_ltr.click()
    assert len(asked) == 1
    text, _buttons, default = asked[0][2:]
    assert "Items to copy: 1" in text
    assert "Items to move to the trash: 1" in text
    assert default == QMessageBox.StandardButton.Cancel
    assert len(emitted) == (1 if answer == QMessageBox.StandardButton.Yes else 0)


def test_sync_with_nothing_to_do_says_so(qtbot, entries, monkeypatch):
    told: list[tuple] = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: pytest.fail("asked"))
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: told.append(a))
    dlg = SyncDialog(entries[2:], LEFT_ROOT, RIGHT_ROOT)  # only the equal file
    qtbot.addWidget(dlg)
    dlg.sync_requested.connect(lambda *a: pytest.fail("synchronized"))
    dlg._btn_ltr.click()
    assert "Nothing to do" in told[0][2]


def test_the_warning_matches_what_happens(qtbot, entries):
    local = SyncDialog(entries, LEFT_ROOT, RIGHT_ROOT)
    remote = SyncDialog(entries, LEFT_ROOT, Path("sftp://u@h/dir"))
    for dlg in (local, remote):
        qtbot.addWidget(dlg)
    assert "trash" in local._mirror_warning.text()
    assert "for good" not in local._mirror_warning.text()
    assert "deleted for good" in remote._mirror_warning.text()


def test_failures_are_named_in_one_message(qtbot, entries, monkeypatch):
    told: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: told.append(a[2]))
    dlg = SyncDialog(entries, LEFT_ROOT, RIGHT_ROOT)
    qtbot.addWidget(dlg)
    dlg.show_failures(SyncResult())
    dlg.show_failures(SyncResult(["a.txt (disk full)", "b.txt (no trash here)"]))
    assert len(told) == 1
    assert "Nothing was deleted" not in told[0]
    assert "a.txt (disk full)" in told[0]
    assert "b.txt (no trash here)" in told[0]


def test_new_entries_replace_the_old_ones(qtbot, entries):
    dlg = SyncDialog(entries, LEFT_ROOT, RIGHT_ROOT)
    qtbot.addWidget(dlg)
    dlg.set_entries(entries[2:])
    assert dlg._table.rowCount() == 1
    assert dlg._checked_entries() == []


def test_the_message_says_that_nothing_was_deleted(qtbot, entries, monkeypatch):
    told: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: told.append(a[2]))
    dlg = SyncDialog(entries, LEFT_ROOT, RIGHT_ROOT)
    qtbot.addWidget(dlg)
    dlg.show_failures(SyncResult(["a.txt (disk full)"], nothing_deleted=True))
    assert "Nothing was deleted, because not everything could be copied" in told[0]


@pytest.mark.parametrize("button", ["_btn_ltr", "_btn_rtl", "_btn_newer"])
def test_overlapping_folders_are_refused_before_the_question(
    qtbot, entries, monkeypatch, tmp_path, button
):
    told: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: told.append(a[2]))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: pytest.fail("asked"))
    (tmp_path / "sub").mkdir()
    dlg = SyncDialog(entries, tmp_path, tmp_path / "sub")
    qtbot.addWidget(dlg)
    dlg.sync_requested.connect(lambda *a: pytest.fail("synchronized"))
    getattr(dlg, button).click()
    assert "one folder lies inside the other" in told[0]


def test_unticked_items_stay_unticked_after_a_new_comparison(qtbot, entries):
    dlg = SyncDialog(entries, LEFT_ROOT, RIGHT_ROOT)
    qtbot.addWidget(dlg)
    dlg._table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)  # a.txt
    # c.txt was equal, so nobody unticked it. Now it differs.
    changed = _entry("c.txt", CompareStatus.NEWER_LEFT, left=entries[2].left, right=entries[2].right)
    dlg.set_entries([changed, entries[1], entries[0]])
    assert [e.name for e in dlg._checked_entries()] == ["c.txt", "b.txt"]
