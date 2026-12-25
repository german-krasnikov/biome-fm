"""Integration tests for TempPanel dialog."""
from __future__ import annotations

import os
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from PySide6.QtWidgets import QMessageBox

from biome_fm.presenters.temp_presenter import TempEntry


@pytest.fixture()
def fake_entries(tmp_path: Path):
    return [
        TempEntry(tmp_path / "old.tmp", 1024, 10.0),
        TempEntry(tmp_path / "new.tmp", 512, 1.0),
    ]


def test_panel_shows_entries(qtbot, fake_entries):
    from biome_fm.views.temp_panel import TempPanel

    with patch("biome_fm.views.temp_panel.list_temp_entries", return_value=fake_entries):
        panel = TempPanel()
        qtbot.addWidget(panel)

    assert panel._table.rowCount() == 2
    assert panel._table.item(0, 0).text() == "old.tmp"
    assert panel._table.item(1, 0).text() == "new.tmp"


def _click_delete_old(qtbot, monkeypatch, entries, answer) -> tuple[list[int], list[tuple]]:
    from biome_fm.views.temp_panel import TempPanel

    asked: list[tuple] = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a) or answer)
    with patch("biome_fm.views.temp_panel.list_temp_entries", return_value=entries):
        panel = TempPanel()
        qtbot.addWidget(panel)
        deleted: list[int] = []
        panel.deleted.connect(deleted.append)
        panel._btn_old.click()
    return deleted, asked


@pytest.fixture()
def old_and_new(fake_entries, tmp_path: Path) -> tuple[Path, Path]:
    old, new = tmp_path / "old.tmp", tmp_path / "new.tmp"
    old.write_text("x")
    new.write_text("y")
    ten_days_ago = time.time() - 10 * 86400
    os.utime(old, (ten_days_ago, ten_days_ago))
    return old, new


def test_delete_old_asks_and_deletes_only_old_entries(qtbot, monkeypatch, fake_entries, old_and_new):
    old, new = old_and_new
    deleted, asked = _click_delete_old(
        qtbot, monkeypatch, fake_entries, QMessageBox.StandardButton.Yes
    )
    assert deleted == [1]
    assert not old.exists()
    assert new.exists()
    assert "1 entry" in asked[0][2]
    assert asked[0][4] == QMessageBox.StandardButton.No  # the default button


def test_delete_old_answered_with_no_keeps_everything(qtbot, monkeypatch, fake_entries, old_and_new):
    old, _new = old_and_new
    deleted, asked = _click_delete_old(
        qtbot, monkeypatch, fake_entries, QMessageBox.StandardButton.No
    )
    assert len(asked) == 1
    assert deleted == []
    assert old.exists()


@pytest.mark.parametrize("answer", [
    QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No,
])
def test_delete_all_has_no_as_the_default(qtbot, monkeypatch, fake_entries, old_and_new, answer):
    from biome_fm.views.temp_panel import TempPanel

    asked: list[tuple] = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a) or answer)
    with patch("biome_fm.views.temp_panel.list_temp_entries", return_value=fake_entries):
        panel = TempPanel()
        qtbot.addWidget(panel)
        panel._btn_all.click()
    assert asked[0][4] == QMessageBox.StandardButton.No
    assert [p.exists() for p in old_and_new] == [answer == QMessageBox.StandardButton.No] * 2


def test_delete_old_with_nothing_old_says_so(qtbot, monkeypatch, fake_entries):
    told: list[tuple] = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: told.append(a))
    deleted, asked = _click_delete_old(
        qtbot, monkeypatch, fake_entries[1:], QMessageBox.StandardButton.Yes
    )
    assert (deleted, asked, len(told)) == ([], [], 1)
