"""The engine's `prepare`, in a process of its own for each file: it opens what a stranger sent, may be stopped at any
moment, and sees nothing of what this worker knows. The other side is preparing_inside.py."""

import json
import os
import sys
from pathlib import Path
from threading import Event, Thread
from typing import Any

from projectq_workers.attempt import Stopped
from projectq_workers.fault import Fault
from projectq_workers.processes import begin, kill

_POLL = 0.1  # how soon a stop is noticed


def prepare(file: Path, sound: Path, track: Path, longest: int, stop: Event) -> dict[str, Any]:
    """What projectq_engine.Prepared holds, by name."""
    environment = {"PATH": os.environ["PATH"], "OPENBLAS_NUM_THREADS": "1"}  # no address and no token of ours
    process = begin([sys.executable, "-m", "projectq_workers.preparing_inside"], environment)
    asked = json.dumps({"file": str(file), "sound": str(sound), "track": str(track), "longest": longest})
    answer: list[tuple[str, str]] = []
    reader = Thread(target=lambda: answer.append(process.communicate(asked)), daemon=True)
    reader.start()
    while reader.is_alive():
        if stop.is_set():
            kill(process)
            reader.join()
            raise Stopped
        reader.join(_POLL)
    out, beside = answer[0] if answer else ("", "")
    try:
        said = json.loads(out)
    except ValueError:  # it was killed, or could not begin: the file is not to blame
        why = f"the process ended with {process.returncode}: {' | '.join(beside.splitlines()[-3:])}"
        raise Fault("prepare", "internal", True, why) from None
    if "code" in said:
        raise Fault("prepare", said["code"], said["retryable"], said["message"][:500])
    found: dict[str, Any] = said
    return found
