"""python -m projectq_workers.preparing_inside: one question on stdin, one answer on stdout. Started by preparing.py.

It imports the engine and nothing else of ours, so that it begins quickly.
"""

import json
import sys
from dataclasses import asdict
from pathlib import Path

from projectq_engine import EngineError, prepare


def main() -> None:
    asked = json.load(sys.stdin)
    file, sound, track = (Path(asked[name]) for name in ("file", "sound", "track"))
    try:
        answer = asdict(prepare(file, sound, track, asked["longest"]))
    except EngineError as error:
        answer = {"code": error.code, "message": error.message, "retryable": error.retryable}
    json.dump(answer, sys.stdout)


if __name__ == "__main__":
    main()
