"""Archive creation and extraction commands."""
from __future__ import annotations

import lzma
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import zipfile
import zlib
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from biome_fm.commands.base import Command
from biome_fm.models.conflict_resolver import ConflictAction
from biome_fm.operations.task import Cancelled
from biome_fm.utils.format import shorten_list
from biome_fm.utils.replace_file import replace_when_complete, temp_sibling


def _same_file(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


class ArchiveCmd(Command):
    """Create an archive from sources. An existing target is refused unless overwrite is set."""

    def __init__(
        self, sources: list[Path], archive_path: Path, fmt: str = "zip", overwrite: bool = False
    ) -> None:
        self._sources = sources
        self._archive_path = archive_path
        self._fmt = fmt
        self._overwrite = overwrite

    def execute(self) -> None:
        for name, count in Counter(src.name for src in self._sources).items():
            if count > 1:
                raise OSError(
                    f"{count} of the selected items are named '{name}': "
                    "extracting the archive would keep only one of them"
                )
        name = self._archive_path.name
        if os.path.lexists(self._archive_path):
            if not self._overwrite:
                raise FileExistsError(f"'{name}' already exists")
            if self._archive_path.is_dir():
                raise IsADirectoryError(f"Cannot replace '{name}': it is a folder")
            if any(_same_file(src, self._archive_path) for src in self._sources):
                raise OSError(f"Cannot replace '{name}': it is one of the items to compress")
        try:
            with replace_when_complete(self._archive_path) as tmp:
                self._write(tmp)
        except (zipfile.BadZipFile, tarfile.TarError, OSError, PermissionError) as e:
            raise RuntimeError(f"Archive creation failed: {e}") from e

    def _write(self, tmp: Path) -> None:
        def is_own(path: Path) -> bool:
            """The archive packs neither its temporary file nor the old version of itself."""
            return path.name == tmp.name or _same_file(path, self._archive_path)

        if self._fmt in ("tar.gz", "tar.bz2"):
            mode = "w:gz" if self._fmt == "tar.gz" else "w:bz2"
            with tarfile.open(tmp, mode) as tf:
                for src in self._sources:
                    tf.add(
                        src, arcname=src.name,
                        filter=lambda m, base=src.parent: None if is_own(base / m.name) else m,
                    )
        else:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
                for src in self._sources:
                    if src.is_dir():
                        self._add_folder(zf, src, src)
                        for f in src.rglob("*"):
                            if f.is_file() and not is_own(f):
                                zf.write(f, f.relative_to(src.parent))
                            elif f.is_dir() and not f.is_symlink():
                                self._add_folder(zf, f, src)
                    else:
                        zf.write(src, src.name)

    @staticmethod
    def _add_folder(zf: zipfile.ZipFile, folder: Path, src: Path) -> None:
        """An entry of its own keeps an empty folder."""
        info = zipfile.ZipInfo.from_file(
            folder, folder.relative_to(src.parent), strict_timestamps=False
        )
        zf.writestr(info, b"")

    @property
    def description(self) -> str:
        return f"Archive {len(self._sources)} item(s)"


_VALID_FMTS = frozenset({"zip", "tar.gz", "tar.bz2"})


class ProgressArchiveCmd(Command):
    """Archive with cancel + per-file progress callback."""

    def __init__(
        self,
        sources: list[Path],
        archive_path: Path,
        fmt: str,
        cancel: threading.Event,
        progress: Callable[..., None],
    ) -> None:
        self._sources = sources
        self._archive_path = archive_path
        self._fmt = fmt
        self._cancel = cancel
        self._progress = progress

    def execute(self) -> None:
        if self._fmt not in _VALID_FMTS:
            raise ValueError(f"Unknown archive format: {self._fmt!r}")
        files = self._collect_files()
        try:
            if self._fmt in ("tar.gz", "tar.bz2"):
                mode = "w:gz" if self._fmt == "tar.gz" else "w:bz2"
                with tarfile.open(self._archive_path, mode) as tf:
                    for i, (src, arcname) in enumerate(files):
                        if self._cancel.is_set():
                            raise Cancelled()
                        tf.add(src, arcname=arcname)
                        self._progress(i + 1, len(files), 0, 0, src.name)
            else:
                with zipfile.ZipFile(self._archive_path, "w", zipfile.ZIP_DEFLATED) as zf:
                    for i, (src, arcname) in enumerate(files):
                        if self._cancel.is_set():
                            raise Cancelled()
                        zf.write(src, arcname)
                        self._progress(i + 1, len(files), 0, 0, src.name)
        except Cancelled:
            self._archive_path.unlink(missing_ok=True)
            raise

    def _collect_files(self) -> list[tuple[Path, str]]:
        files: list[tuple[Path, str]] = []
        for src in self._sources:
            if src.is_dir():
                for f in src.rglob("*"):
                    if self._cancel.is_set():
                        raise Cancelled()
                    if f.is_file():
                        files.append((f, str(f.relative_to(src.parent))))
            else:
                files.append((src, src.name))
        return files

    @property
    def description(self) -> str:
        return f"Archive {len(self._sources)} item(s)"


class VerifyArchiveCmd(Command):
    """Test archive integrity. execute() returns '' on success, error on failure."""

    def __init__(self, archive_path: Path) -> None:
        self._path = archive_path

    def execute(self) -> str:  # type: ignore[override]
        suffix = "".join(self._path.suffixes).lstrip(".")
        try:
            if suffix == "zip":
                with zipfile.ZipFile(self._path) as z:
                    bad = z.testzip()
                    return f"Bad file: {bad}" if bad else ""
            elif suffix in ("tar", "tar.gz", "tar.bz2", "tar.xz", "tgz"):
                with tarfile.open(self._path) as t:
                    for member in t.getmembers():
                        if member.isfile():
                            t.extractfile(member)
                    return ""
            else:
                return f"Unsupported format: {suffix}"
        except (zipfile.BadZipFile, tarfile.TarError, OSError) as e:
            return str(e)

    @property
    def description(self) -> str:
        return f"Verify {self._path.name}"


class Encrypted7zCmd(Command):
    """Create AES-256 encrypted 7z via system 7z binary."""

    def __init__(self, sources: list[Path], archive_path: Path, password: str) -> None:
        self._sources = sources
        self._archive_path = archive_path
        self._password = password

    def execute(self) -> None:
        bin7z = shutil.which("7z") or shutil.which("7za")
        if bin7z is None:
            raise RuntimeError("7z binary not found. Install p7zip.")
        cmd = [bin7z, "a", "-p", "-mhe=on",
               str(self._archive_path)] + [str(s) for s in self._sources]
        try:
            result = subprocess.run(
                cmd,
                input=f"{self._password}\n{self._password}\n",
                capture_output=True, text=True, timeout=300,
            )
        except subprocess.TimeoutExpired:
            self._archive_path.unlink(missing_ok=True)
            raise RuntimeError("7z timed out after 300 seconds")
        if result.returncode != 0:
            raise RuntimeError(f"7z failed: {result.stderr.strip()}")

    @property
    def description(self) -> str:
        return f"Encrypted archive {self._archive_path.name}"


_ZIP_EXTS = frozenset((".zip", ".jar", ".whl"))


def _validate_zip_names(names: list[str], dest_dir: Path) -> None:
    """Raise ValueError if any ZIP entry would extract outside dest_dir."""
    dest_resolved = dest_dir.resolve()
    for name in names:
        target = (dest_dir / name).resolve()
        if not target.is_relative_to(dest_resolved):
            raise ValueError(f"Zip Slip detected: {name!r} would extract to {target}")


def _is_real_folder(path: Path) -> bool:
    return path.is_dir() and not path.is_symlink()


class ExtractConflictError(FileExistsError):
    """Files with the same names exist. Nothing was extracted."""

    def __init__(self, names: list[str]) -> None:
        super().__init__(f"{len(names)} file(s) already exist: {', '.join(names[:5])}")
        self.names = names


_EXTRACT_ERRORS = (
    zipfile.BadZipFile, tarfile.TarError, OSError, EOFError, zlib.error, lzma.LZMAError,
)


class ExtractCmd(Command):
    """Extract archive to dest_dir. Existing folders are merged.

    on_conflict decides about files that exist already: OVERWRITE, SKIP or CANCEL (raise
    ExtractConflictError before anything is changed).
    """

    def __init__(
        self, archive: Path, dest_dir: Path, on_conflict: ConflictAction = ConflictAction.CANCEL
    ) -> None:
        self._archive = archive
        self._dest_dir = dest_dir
        self._on_conflict = on_conflict

    def execute(self) -> None:
        tmp = temp_sibling(self._dest_dir / self._archive.name)  # inside dest_dir: same file system
        left_out: list[str] = []
        try:
            if self._on_conflict == ConflictAction.CANCEL:
                names = self._file_names()
                if not any(".." in n.split("/") for n in names):
                    self._refuse_conflicts(names)  # saves unpacking a big archive twice
            self._unpack(tmp)
            if self._on_conflict == ConflictAction.CANCEL:
                self._refuse_conflicts(
                    [str(p.relative_to(tmp)) for p in tmp.rglob("*") if p.is_symlink() or not p.is_dir()]
                )
            self._merge(tmp, self._dest_dir, left_out)
        except ExtractConflictError:
            raise
        except _EXTRACT_ERRORS as e:
            raise RuntimeError(f"Extraction failed: {e}") from e
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        if left_out:
            raise OSError(f"Extracted, except: {'; '.join(shorten_list(left_out, 20))}")

    def _is_zip(self) -> bool:
        return self._archive.name.lower().endswith(tuple(_ZIP_EXTS))

    def _file_names(self) -> list[str]:
        if self._is_zip():
            with zipfile.ZipFile(self._archive) as zf:
                return [i.filename.lstrip("/") for i in zf.infolist() if not i.is_dir()]
        with tarfile.open(self._archive) as tf:
            return [m.name.lstrip("/") for m in tf.getmembers() if not m.isdir()]

    def _refuse_conflicts(self, names: list[str]) -> None:
        taken = [
            n for n in dict.fromkeys(names)
            if os.path.lexists(self._dest_dir / n) and not _is_real_folder(self._dest_dir / n)
        ]
        if taken:
            raise ExtractConflictError(taken)

    def _unpack(self, folder: Path) -> None:
        folder.mkdir(parents=True)
        if self._is_zip():
            with zipfile.ZipFile(self._archive) as zf:
                _validate_zip_names(zf.namelist(), folder)
                zf.extractall(folder)
        else:
            with tarfile.open(self._archive) as tf:
                tf.extractall(folder, filter="data")
                while tf.fileobj.read(1 << 20):  # the checksum of a tar.gz comes after the last file
                    pass

    def _merge(self, folder: Path, target: Path, left_out: list[str]) -> None:
        """Move the entries of folder into target. Names that cannot take their place go to left_out."""
        for entry in sorted(folder.iterdir()):
            dst = target / entry.name
            name = str(dst.relative_to(self._dest_dir))
            try:
                reason = self._place(entry, dst, left_out)
            except OSError as exc:  # for example a locked file: go on with the others
                reason = exc.strerror or str(exc)
            if reason:
                left_out.append(f"'{name}' ({reason})")

    def _place(self, entry: Path, dst: Path, left_out: list[str]) -> str:
        """Move entry to dst. Return the reason if it cannot take that place."""
        if not os.path.lexists(dst):
            os.rename(entry, dst)
        elif _is_real_folder(entry):
            if not dst.is_dir():
                return "file with this name exists"
            if not dst.resolve().is_relative_to(self._dest_dir.resolve()):
                return "link to a folder outside exists"
            self._merge(entry, dst, left_out)
        elif _is_real_folder(dst):
            return "folder with this name exists"
        elif self._on_conflict == ConflictAction.OVERWRITE:
            if sys.platform == "win32" and dst.is_symlink():
                dst.unlink()  # os.replace cannot replace a link to a folder there; elsewhere it is atomic
            os.replace(entry, dst)
        return ""
