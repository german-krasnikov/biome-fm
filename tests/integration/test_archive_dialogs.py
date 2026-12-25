"""Compress and Extract Here ask before they replace files."""
from __future__ import annotations

import zipfile
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QMessageBox

from biome_fm.models.file_item import FileItem
from biome_fm.models.vfs_router import VFSRouter
from biome_fm.presenters.manager_presenter import ManagerPresenter

YES, NO = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No


@pytest.fixture()
def manager(tmp_path: Path) -> ManagerPresenter:
    pane = MagicMock()
    pane.current_path = tmp_path
    return ManagerPresenter(pane, pane, VFSRouter())


@pytest.fixture()
def told(monkeypatch) -> list[str]:
    messages: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: messages.append(a[2]))
    return messages


def _item(path: Path) -> FileItem:
    return FileItem(name=path.name, path=path, is_dir=False, size=0, modified=0.0)


def _zip(path: Path, files: dict[str, str]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    return path


@pytest.mark.parametrize("answer", [YES, NO])
def test_compress_asks_before_it_replaces(qapp, monkeypatch, manager, told, tmp_path, answer) -> None:
    from biome_fm.views.archive_dialogs import compress_with_question

    asked: list[tuple] = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a) or answer)
    src = tmp_path / "a.txt"
    src.write_text("a")
    archive = tmp_path / "out.zip"
    archive.write_bytes(b"old")
    compress_with_question(manager, [_item(src)], archive)
    assert "'out.zip' already exists" in asked[0][2]
    assert asked[0][4] == NO  # the default button
    assert told == []
    assert (archive.read_bytes() == b"old") is (answer == NO)
    assert zipfile.is_zipfile(archive) is (answer == YES)


def test_compress_to_a_new_name_does_not_ask(qapp, monkeypatch, manager, told, tmp_path) -> None:
    from biome_fm.views.archive_dialogs import compress_with_question

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: pytest.fail("asked"))
    src = tmp_path / "a.txt"
    src.write_text("a")
    compress_with_question(manager, [_item(src)], tmp_path / "out.zip")
    assert zipfile.is_zipfile(tmp_path / "out.zip")


def test_a_failed_compress_shows_a_message(qapp, manager, told, tmp_path) -> None:
    from biome_fm.views.archive_dialogs import compress_with_question

    compress_with_question(manager, [_item(tmp_path / "missing")], tmp_path / "out.zip")
    assert "Archive creation failed" in told[0]
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(("button", "a_text", "extracted"), [
    ("Replace", "new", True),
    ("Skip", "old", True),
    ("Cancel", "old", False),
])
def test_extract_asks_about_existing_files(
    qapp, monkeypatch, manager, told, tmp_path, button, a_text, extracted
) -> None:
    from biome_fm.views.archive_dialogs import extract_with_question

    names = [f"{i}.txt" for i in range(7)]
    archive = _zip(tmp_path / "x.zip", dict.fromkeys([*names, "other.txt"], "new"))
    for name in names:
        (tmp_path / name).write_text("old")
    boxes: list[tuple[str, str]] = []

    def answer(box: QMessageBox) -> None:
        boxes.append((box.text(), box.defaultButton().text().replace("&", "")))
        next(b for b in box.buttons() if b.text().replace("&", "") == button).click()

    monkeypatch.setattr(QMessageBox, "exec", answer)
    extract_with_question(manager, _item(archive))
    text, default = boxes[0]
    assert len(boxes) == 1
    assert default == "Cancel"
    assert "7 files exist" in text
    assert "4.txt" in text and "5.txt" not in text and "2 more" in text
    assert (tmp_path / "0.txt").read_text() == a_text
    assert (tmp_path / "other.txt").exists() is extracted
    assert told == []


def test_extract_without_conflicts_does_not_ask(qapp, monkeypatch, manager, told, tmp_path) -> None:
    from biome_fm.views.archive_dialogs import extract_with_question

    monkeypatch.setattr(QMessageBox, "exec", lambda box: pytest.fail("asked"))
    extract_with_question(manager, _item(_zip(tmp_path / "x.zip", {"a.txt": "new"})))
    assert (tmp_path / "a.txt").read_text() == "new"


def test_a_damaged_archive_shows_a_message(qapp, manager, told, tmp_path) -> None:
    from biome_fm.views.archive_dialogs import extract_with_question

    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"no archive")
    extract_with_question(manager, _item(bad))
    assert "Extraction failed" in told[0]
    assert [p.name for p in tmp_path.iterdir()] == ["bad.zip"]
