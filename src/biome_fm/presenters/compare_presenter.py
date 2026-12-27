"""ComparePresenter — Qt-free directory comparison logic."""

from __future__ import annotations

import difflib
import hashlib
import os
import subprocess
import threading
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from biome_fm.models.file_item import FileItem

_MTIME_TOLERANCE = 1.0  # seconds

_SORT_ORDER: dict[CompareStatus, int] = {}  # populated after enum definition


class CompareStatus(Enum):
    EQUAL = "equal"
    LEFT_ONLY = "left_only"
    RIGHT_ONLY = "right_only"
    NEWER_LEFT = "newer_left"
    NEWER_RIGHT = "newer_right"
    DIFF_SIZE = "diff_size"


_SORT_ORDER.update({
    CompareStatus.LEFT_ONLY: 0,
    CompareStatus.RIGHT_ONLY: 1,
    CompareStatus.NEWER_LEFT: 2,
    CompareStatus.NEWER_RIGHT: 3,
    CompareStatus.DIFF_SIZE: 4,
    CompareStatus.EQUAL: 5,
})


@dataclass(frozen=True, slots=True)
class CompareEntry:
    name: str
    status: CompareStatus
    left: FileItem | None = None
    right: FileItem | None = None


def _compare_files(lf: FileItem, rf: FileItem) -> CompareStatus:
    if lf.size != rf.size:
        return CompareStatus.DIFF_SIZE
    diff = lf.modified - rf.modified
    if abs(diff) < _MTIME_TOLERANCE:
        return CompareStatus.EQUAL
    return CompareStatus.NEWER_LEFT if diff > 0 else CompareStatus.NEWER_RIGHT


class ComparePresenter:
    """Compares two directories. No Qt dependency."""

    def __init__(self, left_items: list[FileItem], right_items: list[FileItem]) -> None:
        self._left = {i.name: i for i in left_items}
        self._right = {i.name: i for i in right_items}
        self._result: list[CompareEntry] | None = None

    def compare(self) -> list[CompareEntry]:
        names = self._left.keys() | self._right.keys()
        entries = []
        for name in names:
            lf, rf = self._left.get(name), self._right.get(name)
            if lf is None:
                status = CompareStatus.RIGHT_ONLY
            elif rf is None:
                status = CompareStatus.LEFT_ONLY
            elif lf.is_dir and rf.is_dir:
                status = CompareStatus.EQUAL
            elif lf.is_dir != rf.is_dir:
                status = CompareStatus.DIFF_SIZE
            else:
                status = _compare_files(lf, rf)
            entries.append(CompareEntry(name=name, status=status, left=lf, right=rf))

        entries.sort(key=lambda e: (_SORT_ORDER[e.status], e.name.lower()))
        self._result = entries
        return entries

    def content_compare(self, left: Path, right: Path) -> list[CompareEntry]:
        """Compare dirs by file content (sha256 for <10 MB, size+mtime fallback)."""
        _MAX = 10 * 1024 * 1024

        def _digest(p: Path) -> str | None:
            try:
                if p.stat().st_size > _MAX:
                    return None
                return hashlib.sha256(p.read_bytes()).hexdigest()
            except OSError:
                return None

        lfiles = {f.name: f for f in left.iterdir() if f.is_file()}
        rfiles = {f.name: f for f in right.iterdir() if f.is_file()}
        entries: list[CompareEntry] = []
        for name in lfiles.keys() | rfiles.keys():
            lp, rp = lfiles.get(name), rfiles.get(name)
            if lp is None:
                st = rp.stat()  # type: ignore[union-attr]
                li, ri = None, FileItem(name=name, path=rp, is_dir=False, size=st.st_size, modified=st.st_mtime)  # type: ignore[arg-type]
                status = CompareStatus.RIGHT_ONLY
            elif rp is None:
                st = lp.stat()
                li, ri = FileItem(name=name, path=lp, is_dir=False, size=st.st_size, modified=st.st_mtime), None
                status = CompareStatus.LEFT_ONLY
            else:
                lst, rst = lp.stat(), rp.stat()
                li = FileItem(name=name, path=lp, is_dir=False, size=lst.st_size, modified=lst.st_mtime)
                ri = FileItem(name=name, path=rp, is_dir=False, size=rst.st_size, modified=rst.st_mtime)
                ld, rd = _digest(lp), _digest(rp)
                if ld is not None and rd is not None:
                    status = CompareStatus.EQUAL if ld == rd else CompareStatus.DIFF_SIZE
                else:
                    status = _compare_files(li, ri)
            entries.append(CompareEntry(name=name, status=status, left=li, right=ri))
        entries.sort(key=lambda e: (_SORT_ORDER[e.status], e.name.lower()))
        return entries

    def compare_recursive(
        self,
        left_root: Path,
        right_root: Path,
        cancel: threading.Event | None = None,
    ) -> list[CompareEntry]:
        """Walk both trees; return CompareEntry per file with relative path as name."""
        def _walk(root: Path) -> dict[str, FileItem]:
            result: dict[str, FileItem] = {}
            for dirpath, _dirs, files in os.walk(root):
                if cancel and cancel.is_set():
                    break
                dp = Path(dirpath)
                for fname in files:
                    p = dp / fname
                    try:
                        st = p.stat()
                        rel = p.relative_to(root).as_posix()
                        result[rel] = FileItem(
                            name=fname, path=p, is_dir=False,
                            size=st.st_size, modified=st.st_mtime,
                        )
                    except OSError:
                        pass
            return result

        lfiles = _walk(left_root)
        rfiles = _walk(right_root)
        entries: list[CompareEntry] = []
        for rel in lfiles.keys() | rfiles.keys():
            lf, rf = lfiles.get(rel), rfiles.get(rel)
            if lf is None:
                status = CompareStatus.RIGHT_ONLY
            elif rf is None:
                status = CompareStatus.LEFT_ONLY
            else:
                status = _compare_files(lf, rf)
            entries.append(CompareEntry(name=rel, status=status, left=lf, right=rf))
        entries.sort(key=lambda e: (_SORT_ORDER[e.status], e.name.lower()))
        return entries

    @staticmethod
    def compare_dirs(left_path: Path, right_path: Path) -> dict[str, str]:
        """Compare two dirs by name/size/mtime. Returns filename → status string."""
        left_files = {f.name: f for f in left_path.iterdir() if f.is_file()}
        right_files = {f.name: f for f in right_path.iterdir() if f.is_file()}
        result: dict[str, str] = {}
        for name in left_files.keys() | right_files.keys():
            lf, rf = left_files.get(name), right_files.get(name)
            if lf is None:
                result[name] = "right_only"
            elif rf is None:
                result[name] = "left_only"
            else:
                ls, rs = lf.stat(), rf.stat()
                if ls.st_size != rs.st_size or abs(ls.st_mtime - rs.st_mtime) > _MTIME_TOLERANCE:
                    result[name] = "differs"
                else:
                    result[name] = "same"
        return result

    @staticmethod
    def content_diff(entry: CompareEntry, context_lines: int = 3) -> str:
        """Return unified diff string for two files. Returns '' if equal/binary/missing side."""
        if entry.left is None or entry.right is None:
            return ""
        _MAX = 512 * 1024
        try:
            lb = entry.left.path.read_bytes()
            rb = entry.right.path.read_bytes()
        except OSError:
            return ""
        for data in (lb[:8192], rb[:8192]):
            if b"\x00" in data:
                return "(binary files differ)"
        la = lb[:_MAX].decode("utf-8", errors="replace").splitlines(keepends=True)
        ra = rb[:_MAX].decode("utf-8", errors="replace").splitlines(keepends=True)
        lines = list(difflib.unified_diff(
            la, ra,
            fromfile=str(entry.left.path),
            tofile=str(entry.right.path),
            n=context_lines,
        ))
        return "".join(lines)

    @property
    def summary(self) -> str:
        if self._result is None:
            self.compare()
        counts = Counter(e.status for e in self._result)  # type: ignore[union-attr]
        labels = {
            CompareStatus.EQUAL: "equal",
            CompareStatus.LEFT_ONLY: "left only",
            CompareStatus.RIGHT_ONLY: "right only",
            CompareStatus.NEWER_LEFT: "newer left",
            CompareStatus.NEWER_RIGHT: "newer right",
            CompareStatus.DIFF_SIZE: "diff size",
        }
        parts = [f"{counts[s]} {labels[s]}" for s in CompareStatus if counts[s]]
        return ", ".join(parts)


_CHUNK = 256 * 1024


def content_compare_async(
    left: Path,
    right: Path,
    cancel: threading.Event,
    progress: Callable[[int, int], None] | None = None,
) -> bool:
    """Chunked SHA256 compare with cancel support. Returns True if identical."""
    try:
        ls, rs = left.stat().st_size, right.stat().st_size
    except OSError:
        return False
    if ls != rs:
        return False
    total = ls + rs
    done = 0
    lh, rh = hashlib.sha256(), hashlib.sha256()
    try:
        with open(left, "rb") as lf, open(right, "rb") as rf:
            while True:
                if cancel.is_set():
                    return False
                lc, rc = lf.read(_CHUNK), rf.read(_CHUNK)
                if not lc and not rc:
                    break
                lh.update(lc)
                rh.update(rc)
                done += len(lc) + len(rc)
                if progress is not None:
                    progress(done, total)
    except OSError:
        return False
    return lh.digest() == rh.digest()


_DIFF_CANDIDATES = ["code --diff", "meld", "opendiff"]


def launch_external_diff(left: Path, right: Path, tool: str | None = None) -> None:
    """Launch an external diff tool (fire-and-forget)."""
    if tool:
        subprocess.Popen([*tool.split(), str(left), str(right)])
        return
    for candidate in _DIFF_CANDIDATES:
        parts = candidate.split()
        try:
            subprocess.Popen([*parts, str(left), str(right)])
            return
        except FileNotFoundError:
            continue
    raise RuntimeError("No diff tool found")
