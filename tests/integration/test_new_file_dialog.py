"""New File: an existing name is refused with a message."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QInputDialog, QMessageBox


def _ask(monkeypatch, folder: Path, name: str, ok: bool = True) -> list[str]:
    from biome_fm.views.new_file_dialog import ask_new_file

    told: list[str] = []
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: (name, ok))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: told.append(a[2]))
    ask_new_file(folder)
    return told


def test_new_name_creates_an_empty_file(qapp, monkeypatch, tmp_path: Path) -> None:
    assert _ask(monkeypatch, tmp_path, " a.txt ") == []
    assert (tmp_path / "a.txt").read_bytes() == b""


def test_existing_name_shows_a_message_and_keeps_the_file(qapp, monkeypatch, tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("precious")
    assert _ask(monkeypatch, tmp_path, "a.txt") == ["'a.txt' already exists"]
    assert (tmp_path / "a.txt").read_text() == "precious"


def test_cancel_creates_nothing(qapp, monkeypatch, tmp_path: Path) -> None:
    assert _ask(monkeypatch, tmp_path, "a.txt", ok=False) == []
    assert list(tmp_path.iterdir()) == []
