"""NewFileCmd — create a file with optional content."""
from __future__ import annotations

import os
from pathlib import Path

from biome_fm.commands.base import Command


class NewFileCmd(Command):
    """Create a file at path with content. An existing file is refused."""

    def __init__(self, path: Path, content: bytes = b"") -> None:
        self._path = path
        self._content = content

    def execute(self) -> None:
        if os.path.lexists(self._path):
            raise FileExistsError(f"'{self._path.name}' already exists")
        try:
            with open(self._path, "xb") as fh:  # x: never empty an existing file
                fh.write(self._content)
        except FileExistsError:
            raise FileExistsError(f"'{self._path.name}' already exists") from None

    @property
    def description(self) -> str:
        return f"Create file '{self._path.name}'"
