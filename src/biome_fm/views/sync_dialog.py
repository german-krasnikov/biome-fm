"""SyncDialog — show directory diff and let the user sync."""
from __future__ import annotations

import fnmatch
from pathlib import Path

from PySide6.QtWidgets import QTableWidget, QTableWidgetItem

from biome_fm.models.vfs_router import is_remote_path
from biome_fm.presenters.compare_presenter import CompareEntry, CompareStatus
from biome_fm.presenters.sync_presenter import (
    SyncResult,
    folders_overlap,
    preview_sync,
    sync_question,
)
from biome_fm.qt import (
    QCheckBox,
    QColor,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    Qt,
    QVBoxLayout,
    Signal,
)
from biome_fm.utils.format import shorten_list

_STATUS_LABEL = {
    CompareStatus.EQUAL: "Equal",
    CompareStatus.LEFT_ONLY: "Left only",
    CompareStatus.RIGHT_ONLY: "Right only",
    CompareStatus.NEWER_LEFT: "Newer left",
    CompareStatus.NEWER_RIGHT: "Newer right",
    CompareStatus.DIFF_SIZE: "Diff size",
}

_STATUS_COLOR = {
    CompareStatus.LEFT_ONLY: "#4caf50",
    CompareStatus.NEWER_LEFT: "#ff9800",
    CompareStatus.RIGHT_ONLY: "#2196f3",
    CompareStatus.NEWER_RIGHT: "#ff9800",
    CompareStatus.DIFF_SIZE: "#9c27b0",
    CompareStatus.EQUAL: "#757575",
}


def _fmt_size(item) -> str:
    return item.size_str if item is not None else ""


class SyncDialog(QDialog):
    sync_requested = Signal(list, str, bool)  # (list[CompareEntry], direction, mirror)

    def __init__(
        self,
        entries: list[CompareEntry],
        left_root: Path,
        right_root: Path,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._entries = entries
        self._left_root = left_root
        self._right_root = right_root
        self.setWindowTitle("Synchronize Directories")
        self.resize(700, 450)
        self._setup_ui()
        self._populate()

    def _exclude_patterns(self) -> list[str]:
        raw = self._exclude_edit.text().strip()
        return [p.strip() for p in raw.split(",") if p.strip()] if raw else []

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)

        excl_row = QHBoxLayout()
        excl_row.addWidget(QLabel("Exclude:"))
        self._exclude_edit = QLineEdit()
        self._exclude_edit.setPlaceholderText("e.g. *.log, node_modules, .git")
        excl_row.addWidget(self._exclude_edit)
        layout.addLayout(excl_row)

        subdirs_row = QHBoxLayout()
        self._subdirs_chk = QCheckBox("Include subdirectories")
        subdirs_row.addWidget(self._subdirs_chk)
        subdirs_row.addStretch()
        layout.addLayout(subdirs_row)

        mirror_row = QHBoxLayout()
        self._mirror_chk = QCheckBox("Delete files not in source (mirror)")
        mirror_row.addWidget(self._mirror_chk)
        warning = "⚠ Items that exist only in the destination go to the trash"
        if is_remote_path(self._left_root) or is_remote_path(self._right_root):
            warning += ". On a remote server they are deleted for good"
        self._mirror_warning = QLabel(warning)
        self._mirror_warning.setStyleSheet("color: #e53935;")
        self._mirror_warning.setVisible(False)
        mirror_row.addWidget(self._mirror_warning)
        mirror_row.addStretch()
        self._mirror_chk.toggled.connect(self._mirror_warning.setVisible)
        layout.addLayout(mirror_row)

        self._table = QTableWidget(0, 5)
        self._table.setHorizontalHeaderLabels(["✓", "Name", "Status", "Left Size", "Right Size"])
        self._table.verticalHeader().setVisible(False)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self._table)

        btn_row = QHBoxLayout()
        for label, tip, direction in [
            ("Preview →", "Preview left → right", "left_to_right"),
            ("Preview ←", "Preview right → left", "right_to_left"),
            ("Preview Newer", "Preview newer wins", "newer_wins"),
        ]:
            b = QPushButton(label)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, d=direction: self._show_preview(d))
            btn_row.addWidget(b)

        btn_row.addStretch()

        self._btn_ltr = QPushButton("Sync →")
        self._btn_ltr.setToolTip("Copy left → right")
        self._btn_ltr.clicked.connect(lambda: self._emit("left_to_right"))
        btn_row.addWidget(self._btn_ltr)

        self._btn_rtl = QPushButton("← Sync")
        self._btn_rtl.setToolTip("Copy right → left")
        self._btn_rtl.clicked.connect(lambda: self._emit("right_to_left"))
        btn_row.addWidget(self._btn_rtl)

        self._btn_newer = QPushButton("Sync Newer")
        self._btn_newer.setToolTip("Copy newer file to the other side")
        self._btn_newer.clicked.connect(lambda: self._emit("newer_wins"))
        btn_row.addWidget(self._btn_newer)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.reject)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

    def _show_preview(self, direction: str = "newer_wins") -> None:
        """Show planned ops for given direction in a modal dialog."""
        entries = self._checked_entries()
        ops = preview_sync(entries, direction, self._left_root, self._right_root, exclude=self._exclude_patterns(), mirror=self._mirror_chk.isChecked())
        labels = {"left_to_right": "→", "right_to_left": "←", "newer_wins": "Newer"}

        dlg = QDialog(self)
        dlg.setWindowTitle(f"Sync Preview ({labels.get(direction, direction)})")
        dlg.resize(500, 300)
        vl = QVBoxLayout(dlg)
        vl.addWidget(QLabel(f"{len(ops)} operation(s) planned:"))
        lst = QListWidget()
        for op in ops:
            lst.addItem(f"[{op.action}]  {op.src.name}  ({op.size:,} bytes)")
        if not ops:
            lst.addItem("Nothing to do — all files are in sync.")
        vl.addWidget(lst)
        ok = QPushButton("OK")
        ok.clicked.connect(dlg.accept)
        vl.addWidget(ok)
        dlg.exec()

    def set_entries(self, entries: list[CompareEntry]) -> None:
        """Show a new comparison. What the user unticked stays unticked."""
        ticked = self._checked_entries()
        unticked = {
            e.name for e in self._entries if e.status != CompareStatus.EQUAL and e not in ticked
        }
        self._entries = entries
        self._populate()
        for row, entry in enumerate(entries):
            if entry.name in unticked:
                self._table.item(row, 0).setCheckState(Qt.CheckState.Unchecked)

    def _populate(self) -> None:
        self._table.setRowCount(len(self._entries))
        for row, entry in enumerate(self._entries):
            # checkbox item
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            is_equal = entry.status == CompareStatus.EQUAL
            default = Qt.CheckState.Unchecked if is_equal else Qt.CheckState.Checked
            chk.setCheckState(default)
            self._table.setItem(row, 0, chk)

            self._table.setItem(row, 1, QTableWidgetItem(entry.name))

            status_item = QTableWidgetItem(_STATUS_LABEL[entry.status])
            color = _STATUS_COLOR.get(entry.status, "#757575")
            status_item.setForeground(QColor(color))
            self._table.setItem(row, 2, status_item)

            self._table.setItem(row, 3, QTableWidgetItem(_fmt_size(entry.left)))
            self._table.setItem(row, 4, QTableWidgetItem(_fmt_size(entry.right)))

        self._table.resizeColumnsToContents()

    def _checked_entries(self) -> list[CompareEntry]:
        result = []
        for row in range(self._table.rowCount()):
            chk = self._table.item(row, 0)
            if chk and chk.checkState() == Qt.CheckState.Checked:
                result.append(self._entries[row])
        return result

    def _emit(self, direction: str) -> None:
        if folders_overlap(self._left_root, self._right_root):
            QMessageBox.warning(
                self, "Synchronize",
                "Nothing was synchronized: both sides show the same folder, "
                "or one folder lies inside the other.",
            )
            return
        excl = self._exclude_patterns()
        entries = [
            e for e in self._checked_entries()
            if not excl or not any(fnmatch.fnmatch(e.name, p) for p in excl)
        ]
        mirror = self._mirror_chk.isChecked()
        ops = preview_sync(entries, direction, self._left_root, self._right_root, mirror=mirror)
        if not ops:
            QMessageBox.information(self, "Synchronize", "Nothing to do.")
            return
        if QMessageBox.question(
            self, "Synchronize", f"{sync_question(ops)}\n\nContinue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) == QMessageBox.StandardButton.Yes:
            self.sync_requested.emit(entries, direction, mirror)

    def show_failures(self, result: SyncResult) -> None:
        if not result.failed:
            return
        n = len(result.failed)
        text = f"{n} {'item was' if n == 1 else 'items were'} not synchronized completely:\n\n"
        text += "\n".join(shorten_list(result.failed, 20))
        if result.nothing_deleted:
            text += "\n\nNothing was deleted, because not everything could be copied."
        QMessageBox.warning(self, "Synchronize", text)
