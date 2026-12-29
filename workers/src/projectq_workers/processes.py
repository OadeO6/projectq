"""Processes of ours that do the heavy or the dangerous part, and end when they are told to, or when we end."""

import os
import signal
import subprocess
from collections.abc import Mapping
from pathlib import Path

Process = subprocess.Popen[str]


def begin(command: list[str], environment: Mapping[str, str], cwd: Path | None = None) -> Process:
    """Killed when the thread that started it ends, and so it never outlives the worker. That it is the thread, and not
    the program, is how Linux does it: whoever calls must stay."""
    return subprocess.Popen(
        ["setpriv", "--pdeathsig", "KILL", *command],
        cwd=cwd,
        env=environment,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",  # what it prints beside its answers may be anything
        start_new_session=True,  # it starts others: they are killed with it
    )


def worked(process: Process) -> float | None:
    """Seconds of processor time that it has had, with those it started and that have ended. None: it is not there."""
    try:
        said = Path(f"/proc/{process.pid}/stat").read_text()
    except OSError:
        return None
    fields = said.rsplit(")", 1)[1].split()  # its name stands before that, and may hold anything
    return sum(map(int, fields[11:15])) / os.sysconf("SC_CLK_TCK")


def kill(process: Process) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()
