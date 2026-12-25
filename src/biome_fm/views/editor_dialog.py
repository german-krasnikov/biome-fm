"""EditorDialog — built-in plain-text editor with Ctrl+S save (Feature #18)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent, QTextCursor, QTextDocument
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from biome_fm.presenters.editor_presenter import EditorPresenter
from biome_fm.views.editor_highlighter import PygmentsHighlighter


class _TextEdit(QPlainTextEdit):
    def toPlainText(self) -> str:
        """The original turns non-breaking spaces into spaces, which would change the file."""
        return self.document().toRawText().replace("\u2029", "\n")


class _FindBar(QWidget):
    def __init__(self, editor: QPlainTextEdit, parent: QWidget) -> None:
        super().__init__(parent)
        self._editor = editor
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.setSpacing(2)

        # find row
        find_row = QHBoxLayout()
        self._find_input = QLineEdit(placeholderText="Find…")
        self._find_input.returnPressed.connect(self._find_next)
        self._find_input.textChanged.connect(self._find_next)
        find_row.addWidget(QLabel("Find:"))
        find_row.addWidget(self._find_input)
        btn_prev = QPushButton("▲")
        btn_prev.setFixedWidth(28)
        btn_prev.clicked.connect(self._find_prev)
        btn_next = QPushButton("▼")
        btn_next.setFixedWidth(28)
        btn_next.clicked.connect(self._find_next)
        btn_close = QPushButton("✕")
        btn_close.setFixedWidth(28)
        btn_close.clicked.connect(self.hide)
        find_row.addWidget(btn_prev)
        find_row.addWidget(btn_next)
        find_row.addWidget(btn_close)
        lay.addLayout(find_row)

        # replace row (hidden by default)
        self._replace_row = QWidget()
        repl_lay = QHBoxLayout(self._replace_row)
        repl_lay.setContentsMargins(0, 0, 0, 0)
        self._repl_input = QLineEdit(placeholderText="Replace with…")
        repl_lay.addWidget(QLabel("Replace:"))
        repl_lay.addWidget(self._repl_input)
        btn_repl = QPushButton("Replace")
        btn_repl.clicked.connect(self._replace_one)
        btn_repl_all = QPushButton("All")
        btn_repl_all.clicked.connect(self._replace_all)
        repl_lay.addWidget(btn_repl)
        repl_lay.addWidget(btn_repl_all)
        lay.addWidget(self._replace_row)

        self.hide()

    def show_find(self) -> None:
        self._replace_row.hide()
        self.show()
        self._find_input.setFocus()
        self._find_input.selectAll()

    def show_replace(self) -> None:
        self._replace_row.show()
        self.show()
        self._find_input.setFocus()
        self._find_input.selectAll()

    def _find_next(self) -> None:
        term = self._find_input.text()
        if not term:
            return
        if not self._editor.find(term):
            cursor = self._editor.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.Start)
            self._editor.setTextCursor(cursor)
            self._editor.find(term)

    def _find_prev(self) -> None:
        term = self._find_input.text()
        if term:
            self._editor.find(term, QTextDocument.FindFlag.FindBackward)

    def _replace_one(self) -> None:
        if self._editor.isReadOnly():  # a cursor would still write
            return
        c = self._editor.textCursor()
        if c.hasSelection() and c.selectedText().lower() == self._find_input.text().lower():
            c.insertText(self._repl_input.text())
        self._find_next()

    def _replace_all(self) -> None:
        if self._editor.isReadOnly():
            return
        text = self._editor.toPlainText()
        new_text = text.replace(self._find_input.text(), self._repl_input.text())
        if new_text != text:
            c = self._editor.textCursor()
            c.select(QTextCursor.SelectionType.Document)
            c.insertText(new_text)


_EDITOR_INTERCEPT = {Qt.Key.Key_S, Qt.Key.Key_W, Qt.Key.Key_F, Qt.Key.Key_H, Qt.Key.Key_G}


class EditorDialog(QDialog):
    saved = Signal(Path)

    def __init__(self, path: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._path = path
        self.setWindowTitle(path.name)
        self.resize(900, 650)

        self._editor = _TextEdit()
        self._presenter = EditorPresenter(self._editor, path)
        self._presenter.load()
        self._editor.keyPressEvent = self._editor_key  # type: ignore[method-assign]

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._read_only_note = QLabel()
        self._read_only_note.setTextFormat(Qt.TextFormat.PlainText)
        self._read_only_note.setWordWrap(True)
        self._read_only_note.setMargin(6)
        self._read_only_note.hide()
        layout.addWidget(self._read_only_note)
        if self._presenter.read_only:
            self._editor.setReadOnly(True)
            self._read_only_note.setText(f"Read-only: {self._presenter.read_only}.")
            self._read_only_note.show()
        layout.addWidget(self._editor)

        self._find_bar = _FindBar(self._editor, self)
        layout.addWidget(self._find_bar)

        self._highlighter = PygmentsHighlighter(self._editor.document(), path.name)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.modifiers() == Qt.KeyboardModifier.ControlModifier:
            key = event.key()
            if key == Qt.Key.Key_S:
                self._save()
                return
            if key == Qt.Key.Key_W:
                self.close()
                return
            if key == Qt.Key.Key_F:
                self._find_bar.show_find()
                return
            if key == Qt.Key.Key_H:
                self._find_bar.show_replace()
                return
            if key == Qt.Key.Key_G:
                self._goto_line()
                return
        super().keyPressEvent(event)

    def _editor_key(self, event: QKeyEvent) -> None:
        if event.modifiers() == Qt.KeyboardModifier.ControlModifier and event.key() in _EDITOR_INTERCEPT:
            self.keyPressEvent(event)
        else:
            QPlainTextEdit.keyPressEvent(self._editor, event)

    def _save(self) -> bool:
        """Return False if nothing was saved."""
        if self._presenter.read_only:
            return False
        try:
            if self._presenter.changed_on_disk() and not self._confirm_overwrite():
                return False
            self._presenter.save()
        except (OSError, UnicodeError) as exc:
            QMessageBox.critical(self, "Save", f"'{self._path.name}' was not saved.\n\n{exc}")
            return False
        self.saved.emit(self._path)
        return True

    def _confirm_overwrite(self) -> bool:
        reply = QMessageBox.question(
            self,
            "File Changed",
            f"'{self._path.name}' was changed on disk after you opened it. Overwrite it?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return reply == QMessageBox.StandardButton.Yes

    def _confirm_discard(self) -> bool:
        if not self._presenter.is_modified():
            return True
        reply = QMessageBox.question(
            self,
            "Unsaved Changes",
            "Save changes before closing?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
        )
        if reply == QMessageBox.StandardButton.Save:
            return self._save()
        return reply != QMessageBox.StandardButton.Cancel

    def reject(self) -> None:
        if self._confirm_discard():
            super().reject()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self.reject()
        event.ignore() if self.isVisible() else event.accept()

    def _goto_line(self) -> None:
        from PySide6.QtWidgets import QInputDialog
        line, ok = QInputDialog.getInt(
            self, "Go to Line", "Line:", min=1, max=self._editor.blockCount()
        )
        if ok:
            cursor = self._editor.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.Start)
            cursor.movePosition(
                QTextCursor.MoveOperation.NextBlock,
                QTextCursor.MoveMode.MoveAnchor,
                line - 1,
            )
            self._editor.setTextCursor(cursor)
