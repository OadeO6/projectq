"""Runs the engine package over recordings and keeps what a comparison with engine1-fork needs.

    nice -n 10 uv run python -m tests.parity.run_package MODELS RESULTS
        [--census] [--only NAME]... [--numbers REFERENCE]

MODELS is the folder that make_models.py makes. RESULTS gets a folder for each recording:

    result.json          what results.py reads: the engine's commit and models, what `prepare` made and said of the
                         file, the Recognition, or why the file was refused
    logprobs-main.npy    what the main model gave, to the bit
    logprobs-enhanced.npy    the same for the clearer copy of the recording, if the engine made one
    passes.json          the words after each step that the package has

With --numbers, the main model is not run: its numbers are those in the reference's folder of results, also for the
clearer copy. It is two thirds of the time, and gives the same to the bit. `steps` does not count them as compared then,
nor the samples of the copy: `side_by_side.py` holds these against the reference's.

It can be stopped and started at any time: what is done is not done again. All results in a folder are of one commit of
the engine and one set of models; after a change to either, take another folder. A recording on which the engine fails
is tried again at the next start. Ends with 0 when all are done, and with 3 when some failed: the last line names them.

Before it begins it makes sure that those names are true: the engine is the one of this folder, its libraries are those
of uv.lock, every model is the file that models.json names, and no switch from somebody's shell reaches a library.

So far `listen` goes as far as the first words. There is no Recognition yet, and `compare` refuses such results;
`python -m tests.parity steps` compares as far as they go.
"""

import argparse
import fcntl
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import traceback
from collections.abc import Iterable
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any

import numpy as np
import projectq_engine
from projectq_engine import EngineError, prepare
from projectq_engine.listening.decoding.first import FirstWords
from projectq_engine.listening.decoding.heard import Tables
from projectq_engine.listening.models.main import MainModel, Numbers
from projectq_engine.listening.models.second import SecondModel
from projectq_engine.listening.sound import RATE, Samples, read
from projectq_engine.listening.sound.flow import Flow
from projectq_engine.listening.sound.measured import measured
from projectq_engine.listening.words import SEARCH, Word
from projectq_engine.listening.writing import ROW, Writing
from projectq_engine.quran import Quran
from projectq_engine.runtime.models import checked

from tests.parity.prepared import LONGEST
from tests.parity.recordings import Recording, census, fast_set
from tests.parity.results import COPY_NUMBERS, KEPT, MAIN_NUMBERS, OWN
from tests.parity.run_engine1 import INHERITED, NOT_DONE, check_disk, write

ROOT = Path(__file__).parents[2]
ENGINE = ("packages/engine/src", "packages/engine/pyproject.toml", "uv.lock")
"""What a result depends on."""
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


def build(root: Path) -> str:
    """The commit that last changed the engine, when that is the engine which runs here."""
    if not Path(projectq_engine.__file__).resolve().is_relative_to(root.resolve() / ENGINE[0]):
        raise SystemExit(f"the engine that runs is {projectq_engine.__file__}, and not the one of {root}")
    if wrong := other_libraries(root / "uv.lock"):
        raise SystemExit(f"not the libraries of uv.lock (`make .venv` brings them): {', '.join(wrong)}")
    if changed := _git(root, "status", "--porcelain", "--", *ENGINE):
        raise SystemExit(f"commit these first, or nobody can say what made the results:\n{changed}")
    return _git(root, "log", "-1", "--abbrev=7", "--format=%h", "--", *ENGINE)


def _git(root: Path, *command: str) -> str:
    return subprocess.run(["git", "-C", root, *command], check=True, capture_output=True, text=True).stdout.strip()


def other_libraries(lock: Path) -> list[str]:
    """Those installed in another version than the lockfile names."""
    locked: dict[str, set[str]] = {}
    for package in tomllib.loads(lock.read_text(encoding="utf-8"))["package"]:
        locked.setdefault(package["name"], set()).add(package.get("version", ""))
    wrong = []
    for installed in metadata.distributions():
        name = re.sub(r"[-_.]+", "-", installed.name).lower()
        # Of torch there are two: the build for processors only (2.14.1+cpu), and for a Mac the one without a name.
        allowed = {v for v in locked.get(name, ()) if "+" in v} or locked.get(name)
        if allowed and installed.version not in allowed:
            wrong.append(f"{name} {installed.version} for {' or '.join(sorted(allowed))}")
    return sorted(wrong)


def done(results: Path, made_by: dict[str, str]) -> set[str]:
    """The names of the recordings that have a result. All in the folder must be of this engine, also those that nobody
    asks for now."""
    found = set()
    for result in results.glob("*/result.json"):
        document = json.loads(result.read_text(encoding="utf-8"))
        there = {name: document.get(name) for name in made_by}
        if there != made_by:
            raise SystemExit(f"{result} was made by {there}, and this is {made_by}: take another folder")
        found.add(result.parent.name)
    return found


@dataclass(frozen=True)
class Listened:
    numbers: Numbers
    """The main model's."""
    of_copy: Numbers | None
    """The same for the clearer copy, if one was made."""
    words: list[Word]
    """The first words."""


class Engine:
    """As much of `listen` as there is."""

    def __init__(self, models: Path, kept: Path | None) -> None:
        """kept: the reference's results, for the main model's numbers."""
        quran = Quran(models / "quran.txt")
        writing = Writing(quran, models / "main/vocab.json", models / "spelling.json")
        self._tables, self._kept = Tables(quran, writing), kept
        self._main = None if kept else MainModel(models / "main")
        self._second = SecondModel(models / "second", writing.symbols)

    def listen(self, name: str, sound: Samples) -> Listened:
        of_copy: list[Numbers] = []

        def hear_copy(copy: Samples) -> Numbers:
            of_copy.append(self._hear(name, COPY_NUMBERS, copy))
            return of_copy[-1]

        numbers = self._hear(name, MAIN_NUMBERS, sound)
        first = FirstWords(self._tables, hear_copy)
        words = first.find(sound, numbers, Flow(measured(sound)), lambda: self._second.hear(sound, len(numbers)))
        return Listened(numbers, of_copy[0] if of_copy else None, words)

    def _hear(self, name: str, kept: str, sound: Samples) -> Numbers:
        if self._main:
            return self._main.hear(sound)
        assert self._kept
        return kept_numbers(self._kept / name / kept, sound)


def kept_numbers(file: Path, sound: Samples) -> Numbers:
    """What the reference's main model gave for this sound. That it is the same sound nobody knows here, but for its
    length."""
    numbers: Numbers = np.load(file)
    if len(numbers) != (rows := math.ceil(len(sound) / RATE / ROW)):
        raise ValueError(f"{file} has {len(numbers)} rows, and this sound needs {rows}: it is of another one")
    return numbers


def traced(words: Iterable[Word]) -> list[tuple[int, float, float, str]]:
    """As the reference keeps the words after a step."""
    return sorted((w.number, round(w.start, 2), round(w.end, 2), "q" if w.by == SEARCH else w.by) for w in words)


def one(engine: Engine, recording: Recording, out: Path, keep_numbers: bool) -> dict[str, Any]:
    """What result.json holds beside who made it. Raises when the engine fails."""
    with tempfile.TemporaryDirectory() as folder:
        sound = Path(folder) / "sound"
        try:
            made = prepare(recording.file, sound, Path(folder) / "track", LONGEST)
        except EngineError as refused:
            if refused.retryable:
                raise
            nothing: dict[str, Any] = {"recognition": None, "sound": None, "warnings": [], "texts": {}, "copy": False}
            return nothing | {"error": refused.code}
        listened = engine.listen(recording.name, read(sound))
    if keep_numbers:
        np.save(out / MAIN_NUMBERS, listened.numbers)
        if listened.of_copy is not None:
            np.save(out / COPY_NUMBERS, listened.of_copy)
    (out / "passes.json").write_text(json.dumps({"trace": [["decode", traced(listened.words)]]}))
    heard = {"sound": made.sound_hash, "warnings": made.warnings, "copy": listened.of_copy is not None}
    return {"recognition": None, "error": None, "texts": {}, **heard}


def run(
    recordings: list[Recording], models: Path, results: Path, made_by: dict[str, str], kept: Path | None = None
) -> list[str]:
    """The names of those that failed. kept: see Engine."""
    made_by = made_by | {"numbers": KEPT if kept else OWN}
    under_way = results / "under-way"
    shutil.rmtree(under_way, ignore_errors=True)  # of a run that was ended
    there = done(results, made_by)
    left = [r for r in recordings if r.name not in there]
    print(f"{len(recordings)} recordings, {len(left)} to run", flush=True)
    if not left:
        return []
    engine, failed = Engine(models, kept), []
    for number, recording in enumerate(left, 1):
        check_disk(results)
        shutil.rmtree(under_way, ignore_errors=True)
        under_way.mkdir()
        began = time.monotonic()
        try:
            result = one(engine, recording, under_way, keep_numbers=not kept)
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
    args.add_argument("--numbers", type=Path, metavar="REFERENCE")
    a = args.parse_args()
    recordings = [r for r in (census() if a.census else fast_set()) if not a.only or r.name in a.only]
    if unknown := set(a.only) - {r.name for r in recordings}:
        args.error(f"not in the list: {', '.join(sorted(unknown))}")
    made_by = {"build": build(ROOT), "models": checked(a.models)}
    a.results.mkdir(parents=True, exist_ok=True)
    with (a.results / "lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit(f"another run is at work in {a.results}") from None
        lock.write(str(os.getpid()))
        lock.flush()
        failed = run(recordings, a.models, a.results, made_by, a.numbers)
    print(f"FAILED: {' '.join(failed)}" if failed else "ALL DONE", flush=True)
    return NOT_DONE if failed else 0


if __name__ == "__main__":
    start_clean()
    sys.exit(main())
