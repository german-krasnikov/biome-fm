"""EditorPresenter — logic for the built-in text editor (Feature #18)."""
from __future__ import annotations

import codecs
import contextlib
import os
import shutil
import tempfile
from pathlib import Path
from typing import Protocol

_BOMS = [
    (codecs.BOM_UTF8, "utf-8"),
    (codecs.BOM_UTF16_LE, "utf-16-le"),
    (codecs.BOM_UTF16_BE, "utf-16-be"),
]


class _EditorView(Protocol):
    def toPlainText(self) -> str: ...
    def setPlainText(self, text: str) -> None: ...


class EditorPresenter:
    """Loads one file and saves it without changing anything but the text.

    read_only is empty for an editable file, else the reason why it cannot be saved.
    """

    def __init__(self, view: _EditorView, path: Path) -> None:
        self._view = view
        self._path = path
        self.read_only = ""
        self._bom, self._encoding, self._newline = b"", "utf-8", "\n"
        self._data: bytes | None = None  # content on disk when last read or written, None = no file
        try:
            self._data = self._read()
            text = self._decode(self._data or b"")
        except OSError as exc:
            self.read_only = str(exc)
            text = ""
        self._saved_text = text

    def _read(self) -> bytes | None:
        try:
            return self._path.read_bytes()
        except FileNotFoundError:
            if self._path.parent.is_dir():
                return None
            raise

    def _decode(self, data: bytes) -> str:
        for bom, encoding in _BOMS:
            if data.startswith(bom):
                self._bom, self._encoding = bom, encoding
                break
        body = data[len(self._bom):]
        try:
            text = body.decode(self._encoding)
        except UnicodeDecodeError:
            self.read_only = "this is not UTF-8 or UTF-16 text"
            text = body.decode(self._encoding, errors="replace")
        if "\0" in text:
            self.read_only = "this looks like a binary file"
        crlf = text.count("\r\n")
        counts = {"\n": text.count("\n") - crlf, "\r\n": crlf, "\r": text.count("\r") - crlf}
        self._newline = max(counts, key=lambda kind: counts[kind])
        return text.replace("\r\n", "\n").replace("\r", "\n")

    def load(self) -> None:
        """Show the file. A text that the view cannot hold unchanged must not be saved."""
        self._view.setPlainText(self._saved_text)
        if not self.read_only and self._text() != self._saved_text:
            self.read_only = "it contains characters that the editor would change"

    def _text(self) -> str:
        text = self._view.toPlainText()
        # Shift+Enter makes a line separator. It is a line end, unless the file uses the character.
        return text if "\u2028" in self._saved_text else text.replace("\u2028", "\n")

    def changed_on_disk(self) -> bool:
        return self._read() != self._data

    def save(self) -> None:
        if self.read_only:
            raise OSError(f"'{self._path.name}' is read-only: {self.read_only}")
        text = self._text()
        if text == self._saved_text and self._data is not None:
            data = self._data
        else:
            data = self._bom + text.replace("\n", self._newline).encode(self._encoding)
        self._write(data)
        self._data = data
        self._saved_text = text

    def _write(self, data: bytes) -> None:
        """Write in place: links, permissions and extended attributes stay as they are."""
        target = Path(os.path.realpath(self._path))
        if not target.exists():
            with open(target, "xb") as fh:
                fh.write(data)
            return
        with open(target, "r+b"):
            pass  # a file that cannot be written fails here, untouched
        fd, name = tempfile.mkstemp(dir=target.parent, prefix=".biome_bak_", suffix=".tmp")
        os.close(fd)
        backup = Path(name)
        try:
            shutil.copy2(target, backup)
        except BaseException:
            backup.unlink(missing_ok=True)
            raise
        try:
            with open(target, "r+b") as fh:
                fh.write(data)
                fh.truncate()
                fh.flush()
                os.fsync(fh.fileno())
        except BaseException as exc:
            self._restore(backup, target, exc)
            raise
        with contextlib.suppress(OSError):
            backup.unlink()

    @staticmethod
    def _restore(backup: Path, target: Path, cause: BaseException) -> None:
        try:
            shutil.copyfile(backup, target)
        except OSError:
            raise OSError(f"{cause}. The old version is in '{backup}'") from cause
        backup.unlink()

    def is_modified(self) -> bool:
        return not self.read_only and self._text() != self._saved_text
