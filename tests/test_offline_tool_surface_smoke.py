"""Run the broad tool smoke in an isolated, zero-Provider process."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
SMOKE = ROOT / "scripts" / "testing" / "offline_tool_surface_smoke.py"


def test_offline_tool_surface_smoke(tmp_path_factory) -> None:
    env = os.environ.copy()
    env.update({
        "TMPDIR": str(tmp_path_factory.getbasetemp()),
        "API_BASE": "http://127.0.0.1:9",
        "API_KEY": "offline-tool-surface-no-provider",
        "GOLDEN_LIVE_SMOKE": "0",
    })

    completed = subprocess.run(
        [sys.executable, str(SMOKE)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        # Preserve the existing finite budget. The admitted component path
        # keeps the original authored cases; its current duration is unmeasured
        # until the complete candidate enters concentrated validation.
        timeout=180,
        check=False,
    )

    output = f"{completed.stdout}\n{completed.stderr}"
    assert completed.returncode == 0, output
    # Four general write/edit cases and two export_output alias cases retired
    # with the approved P5 scope (33dcecfc -> 0663c866). Exact read bytes and
    # CSV values now live in retained reader/export_data programs, not passes
    # for the six removed capabilities.
    assert "PASS: 98" in output
    assert "FAIL: 0" in output
