"""Runs the engine package over recordings and keeps what a comparison with engine1-fork needs.

    nice -n 10 uv run python -m tests.parity.run_package MODELS RESULTS
        [--census] [--only NAME]... [--mode gpu] [--kept REFERENCE [--without-models]] [--sources FOLDER]

MODELS is the folder that make_models.py makes. RESULTS gets a folder for each recording:

    result.json          what results.py reads: the engine's commit and models, what `prepare` made and said of the
                         file, the Recognition, or why the file was refused
    logprobs-main.npy    what the main model gave, to the bit
    logprobs-enhanced.npy    the same for the clearer copy of the recording, if the engine made one
    passes.json          the words after each step

With --kept, the models are not asked, and what they said stands in for them, from the reference's folder of results and
its `tree/work`. That spares nearly all of the time. `steps` does not count the models as compared then, nor the samples
of the clearer copy: `side_by_side.py` holds these against the reference's. Only what the second model reads for a doubt
was not kept: it is loaded when a pass asks for that. With --without-models too, such a recording counts as failed.

With --mode gpu the models hear on a GPU, which on_modal.py brings. Nothing of the reference stands in for them then.

With --sources, a folder that make_sources.py makes, `compare` can hold the texts of the captions against the
reference's too, in Yusuf Ali: that Source must be in it, and no other one is needed.

It can be stopped and started at any time: what is done is not done again. All results in a folder are of one commit of
the engine and one set of models; after a change to either, take another folder. A recording on which the engine fails
is tried again at the next start. Ends with 0 when all are done, and with 3 when some failed: the last line names them.

Before it begins it makes sure that those names are true: the engine is the one of this folder, its libraries are those
of uv.lock, every model is the file that models.json names, and no switch from somebody's shell reaches a library.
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
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any, get_args

import numpy as np
import projectq_engine
from projectq_contracts.recognition import MadeBy, Mode, Recognition
from projectq_engine import EngineError, Prepared, Source, Sources, prepare, render
from projectq_engine.listening.engine import VERSION
from projectq_engine.listening.listener import Listener
from projectq_engine.listening.models import Numbers, OnPart
from projectq_engine.listening.models.loaded import Loaded
from projectq_engine.listening.models.together import Asked
from projectq_engine.listening.recited import FIRST_WORDS
from projectq_engine.listening.sound import Samples, read
from projectq_engine.listening.words import Word
from projectq_engine.runtime.models import checked

from tests.parity.kept import Kept
from tests.parity.names import STEPS, Traced, traced
from tests.parity.prepared import LONGEST
from tests.parity.recordings import Recording, census, fast_set
from tests.parity.results import COPY_NUMBERS, KEPT, MAIN_NUMBERS, OWN
from tests.parity.run_engine1 import NOT_DONE, check_disk, write
from tests.parity.switches import start_clean

ROOT = Path(__file__).parents[2]
SOURCE = "yusuf_ali"
"""In which the reference's results are written."""
ENGINE = ("packages/engine/src", "packages/engine/pyproject.toml", "uv.lock")
"""What a result depends on."""


def build(root: Path, mode: Mode) -> str:
    """The commit of the engine, when that is the one which runs here."""
    if not Path(projectq_engine.__file__).resolve().is_relative_to(root.resolve() / ENGINE[0]):
        raise SystemExit(f"the engine that runs is {projectq_engine.__file__}, and not the one of {root}")
    if wrong := other_libraries(root / "uv.lock", mode):
        raise SystemExit(f"not the libraries of uv.lock (`make .venv` brings them): {', '.join(wrong)}")
    return commit(root)


def commit(root: Path, and_: Sequence[str] = ()) -> str:
    """The one that last changed the engine in this folder. and_: what else must be committed."""
    if changed := _git(root, "status", "--porcelain", "--", *ENGINE, *and_):
        raise SystemExit(f"commit these first, or nobody can say what made the results:\n{changed}")
    return _git(root, "log", "-1", "--abbrev=7", "--format=%h", "--", *ENGINE)


def _git(root: Path, *command: str) -> str:
    return subprocess.run(["git", "-C", root, *command], check=True, capture_output=True, text=True).stdout.strip()


def other_libraries(lock: Path, mode: Mode) -> list[str]:
    """Those installed in another version than the lockfile names."""
    build_of_torch = {"cpu": "+cpu", "gpu": "+cu"}[mode]
    locked: dict[str, set[str]] = {}
    for package in tomllib.loads(lock.read_text(encoding="utf-8"))["package"]:
        locked.setdefault(package["name"], set()).add(package.get("version", ""))
    wrong = []
    for installed in metadata.distributions():
        name = re.sub(r"[-_.]+", "-", installed.name).lower()
        allowed = locked.get(name, set())
        if (
            name == "torch"
        ):  # there is one for each mode (2.14.1+cpu and 2.14.1+cu126), and one without a name for a Mac
            allowed = {v for v in allowed if build_of_torch in v}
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
    recognition: Recognition
    numbers: Numbers
    """The main model's."""
    of_copy: Numbers | None
    """The same for the clearer copy, if one was made."""
    trace: list[tuple[str, list[Traced]]]
    """The words after each step, as the reference keeps them: those of the last round."""
    rounds: int


class Watched:
    """The models of one recording. It notes what the main one hears, in it and in a clearer copy."""

    def __init__(self, asked: Asked) -> None:
        self._asked = asked
        self.second, self.third, self.read_by_second = asked.second, asked.third, asked.read_by_second
        self.read, self.read_whole, self.likely = asked.read, asked.read_whole, asked.likely
        self.heard: list[Numbers] = []

    def main(self, on_part: OnPart) -> Numbers:
        return self._noted(self._asked.main(on_part))

    def of_copy(self, copy: Samples) -> Numbers:
        return self._noted(self._asked.of_copy(copy))

    def _noted(self, numbers: Numbers) -> Numbers:
        self.heard.append(numbers)
        return numbers


class Engine:
    """The package's own `listen`, with a look at each step, and with kept answers in the place of the models if they
    are given."""

    def __init__(self, models: Path, made_by: MadeBy, kept: Path | None = None, without_models: bool = False) -> None:
        """made_by: with the mode in which the models hear. kept: the reference's results, for what the models said."""
        self._kept, self._without_models = kept, without_models
        self._listener = Listener(models, made_by)
        self.models = Loaded(models, self._listener.writing.symbols, made_by.mode)

    def listen(self, name: str, sound: Samples) -> Listened:
        """Raises when any part fails, also where the package itself would go on without it."""
        asked = Watched(self.kept(self._kept, name, sound) if self._kept else self.models.on(sound))
        trace: list[tuple[str, list[Traced]]] = []
        rounds = 0

        def watch(step: str, words: Sequence[Word]) -> None:
            nonlocal rounds
            if step == FIRST_WORDS:
                rounds += 1
                trace.clear()  # of a first round nothing is kept, as in the reference
            trace.append((STEPS[step], traced(words)))

        recognition = self._listener.listen(sound, asked, lambda stage, part: None, watch)
        if any(note.code == "correction_failed" for note in recognition.notes):
            raise RuntimeError("a part failed, and the package would go on without it: the log says which")
        main, *copy = asked.heard
        return Listened(recognition, main, copy[0] if copy else None, trace, rounds)

    def kept(self, results: Path, name: str, sound: Samples) -> Kept:
        return Kept(results, name, sound, None if self._without_models else self._read_by_second)

    def _read_by_second(self, sound: Samples) -> str:
        return self.models.second.read(sound)


def sound_of(recording: Recording) -> tuple[Prepared, Samples]:
    """What `prepare` says of the file, and the sound that it makes."""
    with tempfile.TemporaryDirectory() as folder:
        sound = Path(folder) / "sound"
        return prepare(recording.file, sound, Path(folder) / "track", LONGEST), read(sound)


def one(
    engine: Engine, recording: Recording, out: Path, keep_numbers: bool, source: Source | None = None
) -> dict[str, Any]:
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
    recognition, texts = listened.recognition, {}
    if source:
        captions = render(recognition, source).captions
        texts[SOURCE] = [(caption.arabic, caption.text) for caption in captions]
    return {
        "recognition": json.loads(recognition.to_json()),
        "error": None,
        "sound": made.sound_hash,
        "warnings": made.warnings,
        "texts": texts,
        "copy": listened.of_copy is not None,
        "rounds": listened.rounds,
    }


def run(
    recordings: list[Recording],
    models: Path,
    results: Path,
    made_by: dict[str, str],
    kept: Path | None = None,
    without_models: bool = False,
    source: Source | None = None,
) -> list[str]:
    """The names of those that failed. made_by: the engine's build, models and mode. kept, without_models: see Engine.
    source: for the texts of the captions."""
    engine_is = MadeBy.model_validate({"engine": VERSION} | made_by)
    made_by = made_by | {"numbers": KEPT if kept else OWN, "source": SOURCE if source else "none"}
    under_way = results / "under-way"
    shutil.rmtree(under_way, ignore_errors=True)  # of a run that was ended
    there = done(results, made_by)
    left = [r for r in recordings if r.name not in there]
    print(f"{len(recordings)} recordings, {len(left)} to run", flush=True)
    if not left:
        return []
    engine, failed = Engine(models, engine_is, kept, without_models), []
    for number, recording in enumerate(left, 1):
        check_disk(results)
        shutil.rmtree(under_way, ignore_errors=True)
        under_way.mkdir()
        began = time.monotonic()
        try:
            result = one(engine, recording, under_way, not kept, source)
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
    args.add_argument("--sources", type=Path, metavar="FOLDER")
    args.add_argument("--mode", choices=get_args(Mode), default="cpu")
    a = args.parse_args()
    if a.without_models and not a.kept:
        args.error("--without-models needs --kept: somebody must have heard the recordings")
    if a.mode == "gpu" and a.kept:
        args.error("--mode gpu hears with our own models: --kept is for the CPU")
    recordings = [r for r in (census() if a.census else fast_set()) if not a.only or r.name in a.only]
    if unknown := set(a.only) - {r.name for r in recordings}:
        args.error(f"not in the list: {', '.join(sorted(unknown))}")
    made_by = {"build": build(ROOT, a.mode), "models": checked(a.models), "mode": a.mode}
    a.results.mkdir(parents=True, exist_ok=True)
    with (a.results / "lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit(f"another run is at work in {a.results}") from None
        lock.write(str(os.getpid()))
        lock.flush()
        source = Sources(a.sources)[SOURCE] if a.sources else None
        failed = run(recordings, a.models, a.results, made_by, a.kept, a.without_models, source)
    print(f"FAILED: {' '.join(failed)}" if failed else "ALL DONE", flush=True)
    return NOT_DONE if failed else 0


if __name__ == "__main__":
    start_clean()
    sys.exit(main())
