"""Paths and helpers shared by the tests."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

SIMULATOR = Path(__file__).resolve().parents[1]
REPO = SIMULATOR.parent
FRAMES_HEX = REPO / "protocol/tests/data/frames.hex"


def zerodsp_bin() -> str | None:
    """Returns the path of the `zerodsp` CLI: `ZERODSP_BIN`, else the repository's build, else PATH. None if absent."""
    if path := os.environ.get("ZERODSP_BIN"):
        return path
    exe = "zerodsp.exe" if sys.platform == "win32" else "zerodsp"
    for build in ("debug", "release"):
        if (path := REPO / "target" / build / exe).is_file():
            return str(path)
    return shutil.which("zerodsp")


def env() -> dict[str, str]:
    """Returns the environment of a child Python that imports zerodsp and zerodsp_sim from this repository."""
    paths = [str(REPO / "protocol/python"), str(SIMULATOR), os.environ.get("PYTHONPATH", "")]
    return os.environ | {"PYTHONPATH": os.pathsep.join(filter(None, paths))}


def captured_frames() -> list[bytes]:
    """Returns every frame of protocol/tests/data/frames.hex."""
    lines = FRAMES_HEX.read_text().splitlines()
    return [bytes.fromhex(line) for line in lines if line and not line.startswith("#")]
