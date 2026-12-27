"""Shared test fixtures."""

import pytest


@pytest.fixture(scope="session")
def qapp_args():
    return ["biome-fm", "--test"]


def _can_symlink(tmp_path_factory) -> bool:
    """Return True if the current user can create symlinks."""
    p = tmp_path_factory.mktemp("sym") / "probe"
    try:
        p.symlink_to("target")
        p.unlink()
        return True
    except (OSError, NotImplementedError):
        return False


@pytest.fixture(scope="session")
def symlink_capable(tmp_path_factory):
    """Skip the test if symlinks cannot be created on this OS/user combination."""
    if not _can_symlink(tmp_path_factory):
        pytest.skip("symlinks not available (Windows without Developer Mode or admin)")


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
