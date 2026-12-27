"""Runs the engine package over recordings and keeps what a comparison with engine1-fork needs.

    nice -n 10 uv run python -m tests.parity.run_package MODELS RESULTS [--census] [--only NAME]...

MODELS is the folder that make_models.py makes. RESULTS gets a folder for each recording:

    result.json          what results.py reads: the engine's commit and models, what `prepare` made and said of the
                         file, the Recognition, or why the file was refused
    logprobs-main.npy    what the main model gave, to the bit

It can be stopped and started at any time: what is done is not done again. All results in a folder are of one commit of
the engine and one set of models; after a change to either, take another folder. A recording on which the engine fails
is tried again at the next start. Ends with 0 when all are done, and with 3 when some failed: the last line names them.

So far `listen` goes as far as the main model. There is no Recognition yet, and `compare` refuses such results;
`python -m tests.parity steps` compares as far as they go.
"""

import argparse
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any

import numpy as np
from projectq_engine import EngineError, prepare
from projectq_engine.listening import sound as listened
from projectq_engine.listening.models.main import MainModel

from tests.parity.prepared import LONGEST
from tests.parity.recordings import Recording, census, fast_set
from tests.parity.run_engine1 import NOT_DONE, check_disk, write

THREADS = 2
"""As the reference ran."""
ENGINE = ("packages/engine/src", "packages/engine/pyproject.toml", "uv.lock")
"""What a result depends on."""


def build(root: Path) -> str:
    """The commit that last changed the engine."""
    if changed := _git(root, "status", "--porcelain", "--", *ENGINE):
        raise SystemExit(f"commit these first, or nobody can say what made the results:\n{changed}")
    return _git(root, "log", "-1", "--abbrev=7", "--format=%h", "--", *ENGINE)


def _git(root: Path, *command: str) -> str:
    return subprocess.run(["git", "-C", root, *command], check=True, capture_output=True, text=True).stdout.strip()


def is_done(result: Path, made_by: dict[str, str]) -> bool:
    if not result.exists():
        return False
    document = json.loads(result.read_text(encoding="utf-8"))
    there = {name: document[name] for name in made_by}
    if there != made_by:
        raise SystemExit(f"{result} was made by {there}, and this is {made_by}: take another folder")
    return True


def one(engine: MainModel, file: Path, out: Path) -> dict[str, Any]:
    """What result.json holds beside who made it. Raises when the engine fails."""
    with tempfile.TemporaryDirectory() as folder:
        sound = Path(folder) / "sound"
        try:
            made = prepare(file, sound, Path(folder) / "track", LONGEST)
        except EngineError as refused:
            if refused.retryable:
                raise
            return {"recognition": None, "error": refused.code, "sound": None, "warnings": [], "texts": {}}
        np.save(out / "logprobs-main.npy", engine.hear(listened.read(sound)))
    heard = {"sound": made.sound_hash, "warnings": made.warnings}
    return {"recognition": None, "error": None, "texts": {}, **heard}


def run(recordings: list[Recording], models: Path, results: Path, made_by: dict[str, str]) -> list[str]:
    """The names of those that failed."""
    left = [r for r in recordings if not is_done(results / r.name / "result.json", made_by)]
    print(f"{len(recordings)} recordings, {len(left)} to run", flush=True)
    if not left:
        return []
    engine, failed = MainModel(models / "main", THREADS), []
    under_way = results / "under-way"
    for number, recording in enumerate(left, 1):
        check_disk(results)
        shutil.rmtree(under_way, ignore_errors=True)
        under_way.mkdir()
        began = time.monotonic()
        try:
            result = one(engine, recording.file, under_way)
        except Exception:
            failed.append(recording.name)
            print(f"{number}/{len(left)} {recording.name}: FAILED\n{traceback.format_exc()}", flush=True)
            continue
        write(under_way / "result.json", made_by | result)
        under_way.rename(results / recording.name)
        said = result["error"] or f"{time.monotonic() - began:.0f} s"
        print(f"{number}/{len(left)} {recording.name}: {said}", flush=True)
    return failed


def main() -> int:
    args = argparse.ArgumentParser(prog="python -m tests.parity.run_package")
    args.add_argument("models", type=Path)
    args.add_argument("results", type=Path)
    args.add_argument("--census", action="store_true")
    args.add_argument("--only", action="append", default=[], metavar="NAME")
    a = args.parse_args()
    recordings = [r for r in (census() if a.census else fast_set()) if not a.only or r.name in a.only]
    if unknown := set(a.only) - {r.name for r in recordings}:
        args.error(f"not in the list: {', '.join(sorted(unknown))}")
    models = hashlib.sha256((a.models / "models.json").read_bytes()).hexdigest()[:12]
    made_by = {"build": build(Path(__file__).parents[2]), "models": models}
    a.results.mkdir(parents=True, exist_ok=True)
    with (a.results / "lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit(f"another run is at work in {a.results}") from None
        lock.write(str(os.getpid()))
        lock.flush()
        failed = run(recordings, a.models, a.results, made_by)
    print(f"FAILED: {' '.join(failed)}" if failed else "ALL DONE", flush=True)
    return NOT_DONE if failed else 0


if __name__ == "__main__":
    sys.exit(main())
