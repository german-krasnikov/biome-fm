"""Shared test fixtures."""

import pytest


@pytest.fixture(scope="session")
def qapp_args():
    return ["biome-fm", "--test"]


@pytest.fixture(autouse=True)
def _release_modifier_keys():
    """A simulated Ctrl+F leaves Ctrl down for the next test in the process: Qt keeps the
    modifiers of the last key event, and a table then toggles a row instead of selecting it."""
    yield
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QWidget

    app = QApplication.instance()
    if isinstance(app, QApplication) and app.keyboardModifiers() != Qt.KeyboardModifier.NoModifier:
        QTest.keyRelease(QWidget(), Qt.Key.Key_Control, Qt.KeyboardModifier.NoModifier)
