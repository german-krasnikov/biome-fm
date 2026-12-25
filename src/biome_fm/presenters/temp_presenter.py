"""Temp-file panel logic — pure Python, no Qt."""
from __future__ import annotations

import os
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass
class TempEntry:
    path: Path
    size: int
    age_days: float


def list_temp_entries(max_entries: int = 200) -> list[TempEntry]:
    """Scan the platform temp dir and return up to *max_entries* entries."""
    tmp = tempfile.gettempdir()
    now = time.time()
    entries: list[TempEntry] = []
    try:
        scan = list(os.scandir(tmp))
    except PermissionError:
        return []
    for entry in scan:
        if len(entries) >= max_entries:
            break
        try:
            stat = entry.stat(follow_symlinks=False)
            age = (now - stat.st_mtime) / 86400
            entries.append(TempEntry(Path(entry.path), stat.st_size, age))
        except OSError:
            continue
    return entries


def old_entries(entries: list[TempEntry], days: float = 7) -> list[TempEntry]:
    """Entries not changed for *days*. A folder counts only if nothing inside it is younger."""
    limit = time.time() - days * 86400
    return [e for e in entries if e.age_days > days and _is_older(e.path, limit)]


def _is_older(path: Path, limit: float) -> bool:
    def _fail(exc: OSError) -> None:
        raise exc

    try:
        if os.lstat(path).st_mtime >= limit:
            return False
        if path.is_symlink() or not path.is_dir():
            return True
        for folder, dirs, files in os.walk(path, onerror=_fail):
            if any(os.lstat(os.path.join(folder, n)).st_mtime >= limit for n in dirs + files):
                return False
    except OSError:
        return False  # unknown content is not old
    return True


def delete_entries(entries: list[TempEntry]) -> int:
    """Delete files/dirs in *entries*; return count successfully removed. Links are not followed."""
    count = 0
    for e in entries:
        try:
            if e.path.is_dir() and not e.path.is_symlink():
                shutil.rmtree(e.path)
            else:
                e.path.unlink()
            count += 1
        except OSError:
            continue
    return count
