"""PanePresenter — Qt-free directory navigation logic."""

from __future__ import annotations

import contextlib
import datetime
import fnmatch
import queue
import shutil
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor as _TPE
from pathlib import Path
from typing import Protocol

from biome_fm.models.dir_state_store import DirStateStore
from biome_fm.models.file_item import FileItem
from biome_fm.models.frecency_store import FrecencyStore
from biome_fm.models.vfs import LocalVFS, ReadableVFS, VFSProtocol  # VFSProtocol kept for compat
from biome_fm.utils.format import format_size as _format_size
from biome_fm.utils.nat_sort import nat_key as _nat_key

_NAV_POOL = _TPE(max_workers=2, thread_name_prefix="nav")

_ARCHIVE_SUFFIXES = {".zip", ".tar"}
_ARCHIVE_DOUBLE = {(".tar", ".gz"), (".tar", ".bz2"), (".tar", ".xz")}
_VIRTUAL_PATH = Path("//virtual")


def _is_archive(path: Path) -> bool:
    s = path.suffixes
    if len(s) >= 2 and tuple(s[-2:]) in _ARCHIVE_DOUBLE:
        return True
    return bool(s) and s[-1] in _ARCHIVE_SUFFIXES


class PaneViewProtocol(Protocol):
    def set_items(self, items: list[FileItem], **kwargs: object) -> None: ...
    def set_path(self, path: Path) -> None: ...
    def show_error(self, message: str) -> None: ...
    def set_status(self, text: str) -> None: ...
    def set_marked(self, paths: set[Path]) -> None: ...
    def current_cursor_item(self) -> FileItem | None: ...
    def advance_cursor(self) -> None: ...
    def retreat_cursor(self) -> None: ...
    def set_filter_visible(self, visible: bool) -> None: ...
    def set_nav_history(self, paths: list[Path]) -> None: ...
    def select_item(self, name: str) -> None: ...
    def set_dir_size(self, path: Path, size: int) -> None: ...


class RichPaneViewProtocol(PaneViewProtocol, Protocol):
    """Extended view contract — implemented by full PaneView widget."""
    def set_back_history(self, paths: list[Path]) -> None: ...
    def set_forward_history(self, paths: list[Path]) -> None: ...
    def set_sort_preset(self, col: int, ascending: bool) -> None: ...
    def set_show_only_marked(self, enabled: bool) -> None: ...
    def get_view_state(self) -> object: ...
    def set_view_state(self, state: object) -> None: ...


def _sort(items: list[FileItem]) -> list[FileItem]:
    # ponytail: sort here for unit testability; DirSortFilterProxy also sorts for column-click UX
    dirs = sorted((i for i in items if i.is_dir), key=lambda i: _nat_key(i.name))
    files = sorted((i for i in items if not i.is_dir), key=lambda i: _nat_key(i.name))
    return dirs + files


class PanePresenter:
    # (col, ascending): Name↑ → Name↓ → Size↓ → Modified↓ → Ext↑
    _SORT_PRESETS = ((0, True), (0, False), (1, False), (2, False), (3, True))
    def __init__(
        self,
        view: PaneViewProtocol,
        vfs: ReadableVFS,
        home: Path | None = None,
        opener: Callable[[Path], None] | None = None,
        store: DirStateStore | None = None,
        frecency: FrecencyStore | None = None,
    ) -> None:
        self._view = view
        self._vfs = vfs
        self._home = home or Path.home()
        self._opener = opener
        self._cwd: Path | None = None
        self._free_space: str = ""
        self._back: list[Path] = []
        self._forward: list[Path] = []
        self._items: list[FileItem] = []
        self._marks: set[str] = set()
        self._nav_history: list[Path] = []
        self._virtual_activate: Callable[[FileItem], None] | None = None
        self._size_cancel: list[bool] = [False]
        self._flat_cancel: list[bool] = [False]
        self._flat_queue: queue.SimpleQueue[list[FileItem] | None] = queue.SimpleQueue()
        self._flat_root: Path | None = None
        self._dir_size_result: int | None = None
        self._dir_view_state: dict[Path, object] = {}
        self._store = store
        self._frecency = frecency
        self._persistent_marks: OrderedDict[Path, set[str]] = OrderedDict()
        self._size_queue: queue.SimpleQueue[tuple[Path, int]] = queue.SimpleQueue()
        self._cwd_mtime: float = 0.0
        self._sort_preset: int = 0
        self._sticky_marks_enabled: bool = False
        self._connections: list[tuple[object, object]] = []
        self._nav_cancel: list[bool] = [False]
        self._nav_queue: queue.SimpleQueue[
            tuple[Path, list[FileItem] | OSError, str | None, bool]
        ] = queue.SimpleQueue()
        self._nav_pending: Path | None = None
        self._nav_future: object = None  # Future from last submit (for testing)
        self._prev_cwd: Path | None = None  # for rollback on OSError in drain_nav

    def _track(self, signal: object, slot: object) -> object:
        """Connect signal→slot and track for cleanup."""
        signal.connect(slot)  # type: ignore[attr-defined]
        self._connections.append((signal, slot))
        return slot

    def cleanup(self) -> None:
        """Disconnect tracked signals and cancel background threads."""
        self._size_cancel[0] = True
        self._flat_cancel[0] = True
        self._nav_cancel[0] = True
        for signal, slot in self._connections:
            with contextlib.suppress(RuntimeError):
                signal.disconnect(slot)  # type: ignore[attr-defined]
        self._connections.clear()

    @property
    def current_path(self) -> Path:
        if self._cwd is None:
            raise RuntimeError("navigate_to() not called yet")
        return self._cwd

    @property
    def can_go_back(self) -> bool:
        return bool(self._back)

    @property
    def can_go_forward(self) -> bool:
        return bool(self._forward)

    @property
    def back_stack(self) -> list[Path]:
        """Back history, most recent first."""
        return list(reversed(self._back))

    @property
    def forward_stack(self) -> list[Path]:
        """Forward history, most recent first."""
        return list(reversed(self._forward))

    @property
    def vfs(self) -> VFSProtocol:
        return self._vfs

    @property
    def marks(self) -> set[Path]:
        return {Path(s) for s in self._marks}

    @property
    def marked_items(self) -> list[FileItem]:
        return [i for i in self._items if str(i.path) in self._marks]

    @property
    def nav_history(self) -> list[Path]:
        return list(self._nav_history)

    def _is_virtual(self) -> bool:
        return self._cwd == _VIRTUAL_PATH

    def _push_nav_state_to_view(self) -> None:
        if hasattr(self._view, "set_back_history"):
            self._view.set_back_history(self.back_stack)
            self._view.set_forward_history(self.forward_stack)

    def _push_history(self, path: Path) -> None:
        if path in self._nav_history:
            self._nav_history.remove(path)
        self._nav_history.insert(0, path)
        self._nav_history = self._nav_history[:60]
        self._view.set_nav_history(self._nav_history[:30])

    def current_item(self) -> FileItem | None:
        return self._view.current_cursor_item()

    def navigate_to(self, path: Path, *, initial_cursor: str | None = None) -> None:
        old = self._cwd
        self._cwd_mtime = 0.0  # force reload on explicit navigation
        if self._navigate_no_history(path, initial_cursor=initial_cursor):
            if old is not None:
                self._back.append(old)
            self._forward.clear()
            if self._frecency is not None:
                self._frecency.record(path)
            self._push_nav_state_to_view()

    def navigate_virtual(self, items: list[FileItem], label: str = "Search Results", *, on_activate: Callable[[FileItem], None] | None = None) -> None:
        if self._cwd is not None:
            self._back.append(self._cwd)
        self._forward.clear()
        self._marks.clear()
        self._items = list(items)
        self._cwd = _VIRTUAL_PATH
        self._virtual_activate = on_activate
        self._view.set_path(Path(f"//{label}"))
        self._view.set_items(self._items)
        self._view.set_marked(set())
        self._view.set_status(f"{len(items)} items")

    def go_up(self) -> None:
        if self._cwd is None:
            return
        parent = self._cwd.parent
        if parent != self._cwd:
            prev_name = self._cwd.name
            self.navigate_to(parent, initial_cursor=prev_name or None)

    def go_home(self) -> None:
        self.navigate_to(self._home)

    def go_root(self) -> None:
        if self._cwd is None:
            return
        self.navigate_to(Path(self._cwd.anchor))

    def refresh(self) -> None:
        if self._cwd is None:
            return
        try:
            current_mtime = self._cwd.stat().st_mtime
        except OSError:
            current_mtime = 0.0
        if current_mtime == self._cwd_mtime and current_mtime != 0.0:
            return  # skip — directory unchanged
        self._cwd_mtime = current_mtime
        cur = self._view.current_cursor_item()
        self._navigate_no_history(self._cwd, initial_cursor=cur.name if cur else None)

    def go_back(self) -> None:
        if not self._back:
            return
        if self._cwd is not None:
            self._forward.append(self._cwd)
        self._navigate_no_history(self._back.pop())
        self._virtual_activate = None
        self._push_nav_state_to_view()

    def go_forward(self) -> None:
        if not self._forward:
            return
        if self._cwd is not None:
            self._back.append(self._cwd)
        self._navigate_no_history(self._forward.pop())
        self._push_nav_state_to_view()

    def on_item_activated(self, item: FileItem) -> None:
        if self._is_virtual() and self._virtual_activate is not None:
            self._virtual_activate(item)
            return
        if item.name == "..":
            self.go_up()
        elif item.is_dir or _is_archive(item.path):
            self.navigate_to(item.path)
        elif self._opener is not None:
            if item.path.exists():
                self._opener(item.path)
            else:
                self._view.set_status(f"Cannot open '{item.name}' — extract it first")

    def toggle_mark(self) -> None:
        """Mark cursor item + advance cursor (TC Space behavior)."""
        item = self._view.current_cursor_item()
        if item is None or item.name == "..":
            return
        self._marks ^= {str(item.path)}
        self._push_marks()
        self._view.advance_cursor()

    def toggle_mark_up(self) -> None:
        """Mark cursor item + retreat cursor (Shift+Space TC behavior)."""
        item = self._view.current_cursor_item()
        if item is None or item.name == "..":
            return
        self._marks ^= {str(item.path)}
        self._push_marks()
        self._view.retreat_cursor()

    def toggle_mark_at(self, item: FileItem) -> None:
        """Toggle mark on specific item without advancing cursor (Cmd+Click)."""
        if item.name == "..":
            return
        self._marks ^= {str(item.path)}
        self._push_marks()

    def select_all(self) -> None:
        self._marks = {str(i.path) for i in self._items}
        self._push_marks()

    def deselect_all(self) -> None:
        self._marks.clear()
        self._push_marks()

    def invert_selection(self) -> None:
        self._marks = {str(i.path) for i in self._items} - self._marks
        self._push_marks()

    def select_by_pattern(self, pattern: str) -> None:
        self._marks |= {str(i.path) for i in self._items if i.name != ".." and fnmatch.fnmatch(i.name, pattern)}
        self._push_marks()

    def deselect_by_pattern(self, pattern: str) -> None:
        self._marks -= {str(i.path) for i in self._items if fnmatch.fnmatch(i.name, pattern)}
        self._push_marks()

    def cycle_sort(self) -> None:
        """F247: cycle Name↑ → Name↓ → Size↓ → Modified↓ → Ext↑ and notify view."""
        self._sort_preset = (self._sort_preset + 1) % len(self._SORT_PRESETS)
        col, asc = self._SORT_PRESETS[self._sort_preset]
        with contextlib.suppress(AttributeError):
            self._view.set_sort_preset(col, asc)

    def select_same_ext(self) -> None:
        """F287: mark all items sharing the cursor item's file extension."""
        cur = self._view.current_cursor_item()
        if not cur:
            return
        ext = Path(cur.name).suffix.lower()
        self._marks = {str(i.path) for i in self._items if i.name != ".." and Path(i.name).suffix.lower() == ext}
        self._push_marks()

    def select_same_size_group(self) -> None:
        """F287: mark all files within ±10% size of cursor item."""
        cur = self._view.current_cursor_item()
        if not cur or cur.is_dir:
            return
        lo, hi = cur.size * 0.9, cur.size * 1.1
        self._marks = {str(i.path) for i in self._items if not i.is_dir and lo <= i.size <= hi}
        self._push_marks()

    def select_same_date(self) -> None:
        """F287: mark all items with the same calendar date as cursor item."""
        cur = self._view.current_cursor_item()
        if not cur:
            return
        day = datetime.date.fromtimestamp(cur.modified)
        self._marks = {str(i.path) for i in self._items
                       if i.name != ".." and datetime.date.fromtimestamp(i.modified) == day}
        self._push_marks()

    def select_where(self, pred: Callable[[FileItem], bool]) -> None:
        """Add items matching pred to the current mark set."""
        self._marks |= {str(i.path) for i in self._items if pred(i)}
        self._push_marks()

    def calculate_all_dir_sizes(self) -> None:
        """Spawn background threads to compute sizes for all dirs in current listing."""
        dirs = [i for i in self._items if i.is_dir and i.name != ".."]
        if not dirs:
            return
        self._size_cancel[0] = True
        cancel: list[bool] = [False]
        self._size_cancel = cancel

        def _run_one(item: FileItem) -> None:
            from biome_fm.utils.dir_size import calc_tree_size
            size = calc_tree_size([item.path], cancel)
            if size >= 0 and not cancel[0]:
                self._size_queue.put((item.path, size))

        from biome_fm.utils.dir_size import _POOL
        for d in dirs:
            _POOL.submit(_run_one, d)

    def drain_sizes(self) -> None:
        """Drain queued dir-size results — call from main thread via QTimer."""
        while not self._size_queue.empty():
            try:
                path, size = self._size_queue.get_nowait()
                self._view.set_dir_size(path, size)
            except Exception:
                break

    def mark_range(self, anchor: Path, target: Path) -> None:
        """Mark all items between anchor and target paths (inclusive)."""
        try:
            ai = next(i for i, item in enumerate(self._items) if item.path == anchor)
            ti = next(i for i, item in enumerate(self._items) if item.path == target)
        except StopIteration:
            return
        lo, hi = min(ai, ti), max(ai, ti)
        self._marks |= {str(self._items[i].path) for i in range(lo, hi + 1) if self._items[i].name != ".."}
        self._push_marks()

    def _start_dir_size_calc(self) -> None:
        """Start background dir size calculation for marked dirs."""
        dirs = [i.path for i in self._items if str(i.path) in self._marks and i.is_dir]
        if not dirs:
            self._dir_size_result = None
            return
        self._size_cancel[0] = True  # cancel previous
        cancel: list[bool] = [False]
        self._size_cancel = cancel

        def _run() -> None:
            from biome_fm.utils.dir_size import calc_tree_size
            result = calc_tree_size(dirs, cancel)
            if not cancel[0] and result >= 0:
                self._dir_size_result = result

        from biome_fm.utils.dir_size import _POOL
        _POOL.submit(_run)

    def toggle_sticky_marks(self) -> None:
        """Toggle show-only-marked filter (F284). View opts in via set_show_only_marked."""
        self._sticky_marks_enabled = not getattr(self, "_sticky_marks_enabled", False)
        with contextlib.suppress(AttributeError):
            self._view.set_show_only_marked(self._sticky_marks_enabled)

    def _push_marks(self) -> None:
        self._view.set_marked({Path(s) for s in self._marks})
        self._start_dir_size_calc()
        self._update_status()

    def _update_free_space(self) -> None:
        self._free_space = ""
        if self._is_virtual():
            return
        if self._cwd:
            with contextlib.suppress(OSError):
                self._free_space = f"Free: {_format_size(shutil.disk_usage(self._cwd).free)}"

    def _update_status(self) -> None:
        total = len(self._items)
        parts = [f"{total} items"]
        if self._marks:
            size = sum(i.size for i in self._items if str(i.path) in self._marks and not i.is_dir)
            parts.append(f"{len(self._marks)} marked ({_format_size(size)})")
        if self._dir_size_result is not None:
            parts.append(f"Dirs: {_format_size(self._dir_size_result)}")
        if self._free_space:
            parts.append(self._free_space)
        self._view.set_status(" | ".join(parts))

    def toggle_flat_view(self) -> None:
        """Submit os.walk to background thread; drain_flat() delivers results."""
        if self._is_virtual():
            self.go_back()
            return
        if self._cwd is None:
            return
        self._flat_cancel[0] = True          # cancel any in-progress walk
        cancel: list[bool] = [False]
        self._flat_cancel = cancel
        root = self._cwd
        self._flat_root = root
        self._view.set_status("Scanning...")

        def _walk() -> None:
            import os
            items: list[FileItem] = []
            for dirpath, dirs, files in os.walk(root):
                if cancel[0]:
                    self._flat_queue.put(None)
                    return
                dirs[:] = [d for d in sorted(dirs) if not d.startswith(".")]
                dp = Path(dirpath)
                for f in sorted(files):
                    if f.startswith("."):
                        continue
                    if cancel[0]:
                        break  # skip remaining files; outer loop re-checks cancel
                    p = dp / f
                    try:
                        st = p.stat()
                        rel = str(p.relative_to(root))
                        items.append(FileItem(name=rel, path=p, is_dir=False,
                                             size=st.st_size, modified=st.st_mtime))
                    except OSError:
                        pass
            self._flat_queue.put(None if cancel[0] else items)

        from biome_fm.utils.dir_size import _POOL
        _POOL.submit(_walk)

    def drain_flat(self) -> None:
        """Drain flat-walk results — called from main thread via QTimer."""
        result: list[FileItem] | None = None
        while True:
            try:
                item = self._flat_queue.get_nowait()
            except queue.Empty:
                break
            if item is not None:
                result = item
        if result is not None and self._cwd == self._flat_root:
            assert self._flat_root is not None
            self.navigate_virtual(result, label=f"Flat: {self._flat_root.name}")

    def _navigate_no_history(self, path: Path, *, initial_cursor: str | None = None) -> bool:
        same_dir = (path == self._cwd)

        # SYNC: save view state before leaving current dir
        if not same_dir and self._cwd is not None:
            get_state = getattr(self._view, "get_view_state", None)
            if get_state:
                state = get_state()
                self._dir_view_state[self._cwd] = state
                if self._store is not None:
                    self._store.save(self._cwd, state)

        # SYNC: save/clear/restore marks
        if not same_dir:
            if self._cwd is not None and self._marks:
                self._persistent_marks[self._cwd] = set(self._marks)
                self._persistent_marks.move_to_end(self._cwd)
                while len(self._persistent_marks) > 20:
                    self._persistent_marks.popitem(last=False)
            self._marks.clear()
            if path in self._persistent_marks:
                self._marks = set(self._persistent_marks[path])
                self._persistent_marks.move_to_end(path)
            self._dir_size_result = None

        # SYNC: immediate UI feedback + optimistic _cwd (browser-style)
        self._view.set_path(path)
        self._view.set_status("Loading...")
        self._push_history(path)
        self._prev_cwd = self._cwd  # stash for rollback on OSError in drain
        self._cwd = path

        # ASYNC: cancel previous in-flight nav, submit new one
        self._nav_cancel[0] = True
        cancel: list[bool] = [False]
        self._nav_cancel = cancel
        self._nav_pending = path

        def _load() -> None:
            try:
                items = self._vfs.listdir(path)
                if not cancel[0]:
                    self._nav_queue.put((path, items, initial_cursor, same_dir))
            except OSError as exc:
                if not cancel[0]:
                    self._nav_queue.put((path, exc, initial_cursor, same_dir))

        self._nav_future = _NAV_POOL.submit(_load)
        return True

    def drain_nav(self) -> None:
        """Drain async listdir results — called from main thread via QTimer."""
        while True:
            try:
                path, result, cursor, same_dir = self._nav_queue.get_nowait()
            except queue.Empty:
                return
            if path == self._nav_pending:
                break  # found the result for the current navigation

        if isinstance(result, OSError):
            self._cwd = self._prev_cwd  # rollback optimistic _cwd
            if self._prev_cwd is not None:
                self._view.set_path(self._prev_cwd)
            self._view.show_error(str(result))
            return

        raw: list[FileItem] = result
        self._items = _sort(raw)
        items = list(self._items)
        if path.parent != path:
            dotdot = FileItem(name="..", path=path.parent, is_dir=True, size=0, modified=0.0)
            items = [dotdot, *items]

        # _cwd already set optimistically in sync phase; confirm here
        self._view.set_items(items, preserve_scroll=same_dir)

        saved = self._dir_view_state.get(path)
        if saved is None and self._store is not None:
            saved = self._store.load(path)
        set_state = getattr(self._view, "set_view_state", None)
        if saved is not None and set_state:
            set_state(saved)

        self._view.set_marked({Path(s) for s in self._marks})
        target = (
            cursor if cursor and any(i.name == cursor for i in items)
            else (items[0].name if items else "..")
        )
        self._view.select_item(target)
        self._update_free_space()
        self._update_status()

        try:
            self._cwd_mtime = path.stat().st_mtime
        except OSError:
            self._cwd_mtime = 0.0

        if isinstance(self._vfs, LocalVFS):
            self.calculate_all_dir_sizes()
