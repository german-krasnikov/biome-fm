"""Smoke tests for scripts/release.sh — arg parsing only."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "release.sh"
ROOT = Path(__file__).parents[2]

# release.sh uses POSIX bash semantics (git rev-parse + cd with forward-slash paths).
# On Windows, git may return a Windows path (C:\\...) which bash mishandles in
# `cd "$ROOT"`, so the script exits 1 before reaching the args-parsing block we test.
_SKIP_WIN = pytest.mark.skipif(
    os.name == "nt", reason="release.sh requires POSIX bash environment (not Windows)"
)


@_SKIP_WIN
@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not found on this system")
def test_release_sh_rejects_missing_preflight_flag():
    result = subprocess.run(
        ["bash", SCRIPT.as_posix()],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
    )
    assert result.returncode == 2
    assert "--preflight" in result.stderr


@_SKIP_WIN
@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not found on this system")
def test_release_sh_rejects_wrong_flag():
    result = subprocess.run(
        ["bash", SCRIPT.as_posix(), "--publish"],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
    )
    assert result.returncode == 2
    assert "Usage" in result.stderr
