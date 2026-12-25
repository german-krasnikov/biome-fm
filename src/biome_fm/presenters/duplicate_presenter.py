"""Duplicate file finder — pure Python, no Qt."""
from __future__ import annotations

import filecmp
import hashlib
import os
import stat
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from biome_fm.commands.trash_cmd import TrashCmd


@dataclass
class DupGroup:
    hash: str
    paths: list[Path]
    size: int


@dataclass
class TrashResult:
    moved: list[Path] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # "path (reason)"


_CLOSED_FOLDERS = {".git", ".hg", ".svn"}
_PACKAGES = (".app", ".framework", ".bundle", ".photoslibrary")


def _is_closed(folder: str) -> bool:
    """Version-control folders and macOS packages break if single files go missing."""
    name = folder.lower()
    return name in _CLOSED_FOLDERS or name.endswith(_PACKAGES)


def find_duplicates(root: Path | list[Path], cancel: list[bool]) -> list[DupGroup]:
    """Group files under *root* (or multiple roots) by content hash. Returns groups with 2+ files.

    Symlinks and empty files are ignored, and hard links of one file count once: removing them
    frees nothing. Folders that must stay complete are not entered (_is_closed).
    """
    roots = [root] if isinstance(root, Path) else list(root)
    by_size: dict[int, list[Path]] = defaultdict(list)
    seen: set[tuple[int, int]] = set()
    for r in roots:
        for dirpath, dirs, files in os.walk(r):
            if cancel[0]:
                return []
            dirs[:] = [d for d in dirs if not _is_closed(d)]
            for f in files:
                p = Path(dirpath) / f
                try:
                    st = p.lstat()
                except OSError:
                    continue
                if not stat.S_ISREG(st.st_mode) or not st.st_size or (st.st_dev, st.st_ino) in seen:
                    continue
                seen.add((st.st_dev, st.st_ino))
                by_size[st.st_size].append(p)

    # Stage 2: partial hash (4 KB) — filters out ~90% of full reads
    by_partial: dict[tuple[int, str], list[Path]] = defaultdict(list)
    for sz, paths in by_size.items():
        if len(paths) < 2:
            continue
        if cancel[0]:
            return []
        for p in paths:
            h = _partial_hash(p)
            if h:
                by_partial[(sz, h)].append(p)

    # Stage 3: full hash only on partial-hash matches
    by_hash: dict[str, list[Path]] = defaultdict(list)
    sizes: dict[str, int] = {}
    for (sz, _), paths in by_partial.items():
        if len(paths) < 2:
            continue
        if cancel[0]:
            return []
        for p in paths:
            h = _file_hash(p)
            if h:
                by_hash[h].append(p)
                sizes[h] = sz

    return [DupGroup(hash=h, paths=ps, size=sizes[h])
            for h, ps in by_hash.items() if len(ps) >= 2]


def trash_duplicates(groups: list[DupGroup]) -> TrashResult:
    """Move every file but the first of each group to the trash, after a last check of each one."""
    result = TrashResult()
    for group in groups:
        kept = group.paths[0]
        for path in group.paths[1:]:
            try:
                reason = _why_keep(kept, path)
                if not reason:
                    TrashCmd([path]).execute()
            except Exception as exc:  # the trash backends raise their own error types
                reason = str(exc) or type(exc).__name__
            if reason:
                result.skipped.append(f"{path} ({reason})")
            else:
                result.moved.append(path)
    return result


def _why_keep(kept: Path, path: Path) -> str:
    """Reason not to delete path, empty if it is a real second copy of kept."""
    if kept.is_symlink() or not kept.is_file():
        return f"the kept file is gone: {kept}"
    if path.is_symlink() or not path.is_file():
        return "no longer a file"
    if os.path.samefile(kept, path):
        return "the same file as the kept one"
    filecmp.clear_cache()  # it would trust an unchanged size and time
    if not filecmp.cmp(kept, path, shallow=False):
        return "no longer equal to the kept file"
    return ""


def _file_hash(p: Path) -> str | None:
    h = hashlib.md5(usedforsecurity=False)
    try:
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def _partial_hash(p: Path, n: int = 4096) -> str | None:
    """Hash only the first *n* bytes of *p*."""
    try:
        with open(p, "rb") as f:
            return hashlib.md5(f.read(n), usedforsecurity=False).hexdigest()
    except OSError:
        return None
