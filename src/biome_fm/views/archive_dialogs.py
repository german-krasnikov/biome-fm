"""Questions and messages around Compress and Extract Here."""
from __future__ import annotations

import os
from pathlib import Path

from biome_fm.commands.archive_cmd import ExtractConflictError
from biome_fm.models.conflict_resolver import ConflictAction
from biome_fm.models.file_item import FileItem
from biome_fm.presenters.manager_presenter import ManagerPresenter
from biome_fm.qt import QMessageBox
from biome_fm.views.confirm_dialog import _format_paths

_ERRORS = (OSError, RuntimeError, ValueError)


def compress_with_question(
    manager: ManagerPresenter, items: list[FileItem], archive_path: Path, parent=None
) -> None:
    overwrite = os.path.lexists(archive_path)
    if overwrite and QMessageBox.question(
        parent, "Compress", f"'{archive_path.name}' already exists. Replace it?",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    ) != QMessageBox.StandardButton.Yes:
        return
    try:
        manager.compress(items, archive_path, overwrite=overwrite)
    except _ERRORS as exc:
        QMessageBox.warning(parent, "Compress", str(exc))


def ask_extract_conflict(names: list[str], parent=None) -> ConflictAction:
    """OVERWRITE, SKIP or CANCEL for the files that exist already."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle("Extract Here")
    noun = "file exists" if len(names) == 1 else "files exist"
    box.setText(f"{len(names)} {noun} already:\n\n" + "\n".join(_format_paths(names)))
    replace = box.addButton("Replace", QMessageBox.ButtonRole.DestructiveRole)
    skip = box.addButton("Skip", QMessageBox.ButtonRole.AcceptRole)
    cancel = box.addButton(QMessageBox.StandardButton.Cancel)
    box.setDefaultButton(cancel)
    box.setEscapeButton(cancel)
    box.exec()
    if box.clickedButton() is replace:
        return ConflictAction.OVERWRITE
    if box.clickedButton() is skip:
        return ConflictAction.SKIP
    return ConflictAction.CANCEL


def extract_with_question(manager: ManagerPresenter, item: FileItem, parent=None) -> None:
    try:
        try:
            manager.extract(item)
        except ExtractConflictError as conflict:
            action = ask_extract_conflict(conflict.names, parent)
            if action != ConflictAction.CANCEL:
                manager.extract(item, action)
    except _ERRORS as exc:
        manager._refresh_both()  # some files may have been extracted
        QMessageBox.warning(parent, "Extract Here", str(exc))
