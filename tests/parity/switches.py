"""Keeps the environment of somebody's shell away from the libraries of the engine."""

import os
import sys
from pathlib import Path

from tests.parity.run_engine1 import INHERITED

SWITCHES = (*INHERITED, "ATEN_", "DNNL_", "KMP_", "NPY_", "NUMBA_", "ONEDNN_", "OPENBLAS_", "ORT_")
"""The beginnings of what the libraries read from the environment. Some of it changes the numbers without a word."""
HARMLESS = ("NUMBA_CACHE_DIR",)
"""It says only where compiled code is kept."""


def start_clean() -> None:
    """Starts this program again without the switches that it was given: the libraries have read them already."""
    # Not `os.environ`: libraries set such names themselves while they are imported, and the engine sets one.
    given = os.fsdecode(Path("/proc/self/environ").read_bytes()).split("\0")
    environment = dict(line.split("=", 1) for line in given if "=" in line)
    if inherited := [name for name in environment if name.startswith(SWITCHES) and name not in HARMLESS]:
        print(f"started again without {', '.join(sorted(inherited))}", flush=True)
        environment = {name: value for name, value in environment.items() if name not in inherited}
        os.execve(sys.executable, [sys.executable, *sys.orig_argv[1:]], environment)
