"""New File: ask for a name and create the file."""
from __future__ import annotations

from pathlib import Path

from biome_fm.commands.new_file_cmd import NewFileCmd
from biome_fm.qt import QInputDialog, QMessageBox


def ask_new_file(folder: Path, parent=None) -> None:
    name, ok = QInputDialog.getText(parent, "New File", "File name:")
    if not ok or not name.strip():
        return
    try:
        NewFileCmd(folder / name.strip()).execute()
    except OSError as exc:
        QMessageBox.warning(parent, "New File", str(exc))
