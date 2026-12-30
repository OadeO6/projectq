"""Runs the engine package over recordings and keeps what a comparison with engine1-fork needs.

    nice -n 10 uv run python -m tests.parity.run_package MODELS RESULTS
        [--census] [--only NAME]... [--kept REFERENCE [--without-models]]

MODELS is the folder that make_models.py makes. RESULTS gets a folder for each recording:

    result.json          what results.py reads: the engine's commit and models, what `prepare` made and said of the
                         file, the Recognition, or why the file was refused
    logprobs-main.npy    what the main model gave, to the bit
    logprobs-enhanced.npy    the same for the clearer copy of the recording, if the engine made one
    passes.json          the words after each step that the package has

With --kept, the models are not asked, and what they said stands in for them, from the reference's folder of results and
its `tree/work`. That spares nearly all of the time. `steps` does not count the models as compared then, nor the samples
of the clearer copy: `side_by_side.py` holds these against the reference's. Only what the second model reads for a doubt
was not kept: it is loaded when a pass asks for that. With --without-models too, such a recording counts as failed.

It can be stopped and started at any time: what is done is not done again. All results in a folder are of one commit of
the engine and one set of models; after a change to either, take another folder. A recording on which the engine fails
is tried again at the next start. Ends with 0 when all are done, and with 3 when some failed: the last line names them.

Before it begins it makes sure that those names are true: the engine is the one of this folder, its libraries are those
of uv.lock, every model is the file that models.json names, and no switch from somebody's shell reaches a library.

So far `listen` goes as far as its tenth pass. There is no Recognition yet, and `compare` refuses such results;
`python -m tests.parity steps` compares as far as they go.
"""

import argparse
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import traceback
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import cached_property
from importlib import metadata
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import projectq_engine
from projectq_engine import EngineError, Prepared, prepare
from projectq_engine.listening.decoding.heard import Tables
from projectq_engine.listening.failures import Failures
from projectq_engine.listening.models import Numbers
from projectq_engine.listening.models.together import Asked, Models
from projectq_engine.listening.recited import FIRST_WORDS, recited
from projectq_engine.listening.sound import Samples, read
from projectq_engine.listening.words import Word
from projectq_engine.listening.writing import Writing, spelled
from projectq_engine.quran import Quran
from projectq_engine.runtime.models import checked

if TYPE_CHECKING:
    from projectq_engine.listening.models.main import MainModel
    from projectq_engine.listening.models.reading import ReadingModel
    from projectq_engine.listening.models.second import SecondModel
    from projectq_engine.listening.models.third import ThirdModel

from tests.parity.kept import Kept
from tests.parity.names import STEPS, Traced, traced
from tests.parity.prepared import LONGEST
from tests.parity.recordings import Recording, census, fast_set
from tests.parity.results import COPY_NUMBERS, KEPT, MAIN_NUMBERS, OWN
from tests.parity.run_engine1 import NOT_DONE, check_disk, write
from tests.parity.switches import start_clean

ROOT = Path(__file__).parents[2]
ENGINE = ("packages/engine/src", "packages/engine/pyproject.toml", "uv.lock")
"""What a result depends on."""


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


@dataclass
class Listened:
    numbers: Numbers
    """The main model's."""
    of_copy: Numbers | None = None
    """The same for the clearer copy, if one was made."""
    trace: list[tuple[str, list[Traced]]] = field(default_factory=list)
    """The words after each step, as the reference keeps them."""


class Watched:
    """The models of one recording. It notes what the main one hears in a clearer copy."""

    def __init__(self, asked: Asked, into: Listened) -> None:
        self._into = into
        self.second, self.third, self.read_by_second = asked.second, asked.third, asked.read_by_second
        self.read, self.read_whole, self.likely = asked.read, asked.read_whole, asked.likely
        self._of_copy = asked.of_copy

    def of_copy(self, copy: Samples) -> Numbers:
        self._into.of_copy = self._of_copy(copy)
        return self._into.of_copy


class Engine:
    """As much of `listen` as there is."""

    def __init__(self, models: Path, kept: Path | None, without_models: bool = False) -> None:
        """kept: the reference's results, for what the models said."""
        self._models, self._kept, self._without_models = models, kept, without_models
        quran = Quran(models / "quran.txt")
        self._writing = Writing(quran, models / "main/vocab.json", models / "spelling.json")
        self._tables = Tables(quran, self._writing, spelled(quran, models / "read_as.json"))

    # Each is imported when it is asked: with --kept nobody needs their libraries, which are large.

    @cached_property
    def _main(self) -> "MainModel":
        from projectq_engine.listening.models.main import MainModel

        return MainModel(self._models / "main")

    @cached_property
    def _second(self) -> "SecondModel":
        from projectq_engine.listening.models.second import SecondModel

        return SecondModel(self._models / "second", self._writing.symbols)

    @cached_property
    def _third(self) -> "ThirdModel":
        from projectq_engine.listening.models.third import ThirdModel

        return ThirdModel(self._models / "third", self._writing.symbols)

    @cached_property
    def _reading(self) -> "ReadingModel":
        from projectq_engine.listening.models.reading import ReadingModel

        return ReadingModel(self._models / "reading")

    def listen(self, name: str, sound: Samples) -> Listened:
        """Raises when any part fails, also where the package itself would go on without it."""
        asked: Asked
        if self._kept:
            kept = self.kept(self._kept, name, sound)
            asked, made = kept, Listened(kept.main())
        else:
            made = Listened(self._main.hear(sound))
            asked = Models(sound, len(made.numbers), self._main, self._second, self._third, self._reading)

        def watch(step: str, words: Sequence[Word]) -> None:
            if step == FIRST_WORDS:
                made.trace.clear()  # of a first round nothing is kept, as in the reference
            made.trace.append((STEPS[step], traced(words)))

        failures = Failures()
        recited(sound, made.numbers, Watched(asked, made), self._tables, failures, watch)
        if failures.of:
            raise RuntimeError(f"failed, and the package would go on without: {', '.join(failures.of)}")
        return made

    def kept(self, results: Path, name: str, sound: Samples) -> Kept:
        return Kept(results, name, sound, None if self._without_models else self._read_by_second)

    def _read_by_second(self, sound: Samples) -> str:
        return self._second.read(sound)


def sound_of(recording: Recording) -> tuple[Prepared, Samples]:
    """What `prepare` says of the file, and the sound that it makes."""
    with tempfile.TemporaryDirectory() as folder:
        sound = Path(folder) / "sound"
        return prepare(recording.file, sound, Path(folder) / "track", LONGEST), read(sound)


def one(engine: Engine, recording: Recording, out: Path, keep_numbers: bool) -> dict[str, Any]:
    """What result.json holds beside who made it. Raises when the engine fails."""
    try:
        made, sound = sound_of(recording)
    except EngineError as refused:
        if refused.retryable:
            raise
        nothing: dict[str, Any] = {"recognition": None, "sound": None, "warnings": [], "texts": {}, "copy": False}
        return nothing | {"error": refused.code}
    listened = engine.listen(recording.name, sound)
    if keep_numbers:
        np.save(out / MAIN_NUMBERS, listened.numbers)
        if listened.of_copy is not None:
            np.save(out / COPY_NUMBERS, listened.of_copy)
    (out / "passes.json").write_text(json.dumps({"trace": listened.trace}))
    heard = {"sound": made.sound_hash, "warnings": made.warnings, "copy": listened.of_copy is not None}
    return {"recognition": None, "error": None, "texts": {}, **heard}


def run(
    recordings: list[Recording],
    models: Path,
    results: Path,
    made_by: dict[str, str],
    kept: Path | None = None,
    without_models: bool = False,
) -> list[str]:
    """The names of those that failed. kept, without_models: see Engine."""
    made_by = made_by | {"numbers": KEPT if kept else OWN}
    under_way = results / "under-way"
    shutil.rmtree(under_way, ignore_errors=True)  # of a run that was ended
    there = done(results, made_by)
    left = [r for r in recordings if r.name not in there]
    print(f"{len(recordings)} recordings, {len(left)} to run", flush=True)
    if not left:
        return []
    engine, failed = Engine(models, kept, without_models), []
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
    args.add_argument("--kept", type=Path, metavar="REFERENCE")
    args.add_argument("--without-models", action="store_true")
    a = args.parse_args()
    if a.without_models and not a.kept:
        args.error("--without-models needs --kept: somebody must have heard the recordings")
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
        failed = run(recordings, a.models, a.results, made_by, a.kept, a.without_models)
    print(f"FAILED: {' '.join(failed)}" if failed else "ALL DONE", flush=True)
    return NOT_DONE if failed else 0


if __name__ == "__main__":
    start_clean()
    sys.exit(main())
