"""Smoke tests for scripts/release.sh — arg parsing only."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "release.sh"
ROOT = Path(__file__).parents[2]


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not found on this system")
def test_release_sh_rejects_missing_preflight_flag():
    result = subprocess.run(
        ["bash", str(SCRIPT)],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
    )
    assert result.returncode == 2
    assert "--preflight" in result.stderr


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not found on this system")
def test_release_sh_rejects_wrong_flag():
    result = subprocess.run(
        ["bash", str(SCRIPT), "--publish"],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
    )
    assert result.returncode == 2
    assert "Usage" in result.stderr
