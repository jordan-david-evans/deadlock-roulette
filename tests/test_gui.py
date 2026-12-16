"""Automated smoke test for the Deadlock Roulette Tkinter GUI."""

from __future__ import annotations

import os
import subprocess
import sys


def test_gui_selftest_launches_and_exits_cleanly() -> None:
    env = os.environ.copy()
    env["DEADLOCK_ROULETTE_GUI_SELFTEST"] = "1"
    proc = subprocess.run(
        [sys.executable, "-m", "deadlock_roulette.gui"],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert proc.returncode == 0, f"GUI self-test failed: {proc.stderr}"
