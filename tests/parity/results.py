"""What an engine gave for a recording, in the one form both are compared in: engine1-fork's through the conversion."""

import fcntl
import json
import os
import subprocess
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from projectq_contracts.recognition import Recognition
from projectq_workers.engine1.recognition import ABOUT_THE_FILE, recognition

MADE_BY = {"engine": "0", "build": "6948987", "models": "engine1-fork", "mode": "cpu"}


Texts = dict[str, tuple[tuple[str, str], ...]]


@dataclass(frozen=True)
class Result:
    recognition: Recognition | None
    """None when the engine refused the file: then `error` says why."""
    error: str | None
    sound: str | None
    """The sha256 of the samples that were listened to. A file that could not be decoded has none."""
    warnings: frozenset[str]
    texts: Texts = field(default_factory=dict)
    """By Source, for each caption: its Arabic and its translation."""
    logprobs: Mapping[str, Path] = field(default_factory=dict)
    """What the main model gave for the `main` sound, when it ran, and for the `enhanced` copy, when one was made."""
    copy_not_kept: bool = False
    """An enhanced copy was made, and what the main model gives for it was taken from engine1-fork's results."""
    build: str = MADE_BY["build"]
    """The commit of the engine that made it."""
    machine: str = ""
    """The kinds of its card and processor. Empty: nobody wrote it down."""

    def __post_init__(self) -> None:
        if (self.recognition is None) == (self.error is None):
            raise ValueError("a result is a recognition or an error, one of the two")
        if self.recognition and not self.sound:
            raise ValueError("a recognition without the hash of its sound")
        if not self.build or (self.recognition and self.recognition.made_by.build != self.build):
            raise ValueError(f"made by build {self.build!r}, and the recognition says something else")
        captions = len(self.recognition.captions) if self.recognition else 0
        if wrong := [source for source, texts in self.texts.items() if len(texts) != captions]:
            raise ValueError(f"{wrong}: not one text for each of the {captions} captions")

    @property
    def made_copy(self) -> bool:
        return "enhanced" in self.logprobs or self.copy_not_kept

    @property
    def of_engine1(self) -> bool:
        """Of the frozen engine1-fork, and not of the package."""
        return self.build == MADE_BY["build"]


MAIN_NUMBERS, COPY_NUMBERS = "logprobs-main.npy", "logprobs-enhanced.npy"
"""What the main model gave for a recording, and for its clearer copy, beside a result of either engine."""
OWN, KEPT = "its own", "of the reference"
"""Whose numbers of the main model a result of the package was made from."""


ROOT = Path(__file__).parents[2]
ENGINE = ("packages/engine/src", "packages/engine/pyproject.toml", "uv.lock")
"""What a result of the package depends on."""
SOURCE = "yusuf_ali"
"""In which the reference's results are written."""


def check_apart(reference: Path, new: Path) -> None:
    """A folder agrees with itself, whatever is in it."""
    if reference.resolve() == new.resolve():
        raise ValueError(f"{reference} is compared with itself")


def read(path: Path) -> Result:
    """`result.json` of a recording, as run_engine1.py writes it (`json`, `about`, and since 2027-01-01 `mode` and
    `machine`) or as a run of the package does:

    {"build": the engine's commit, "recognition": a Recognition | null, "error": a code | null, "sound": sha256 | null,
     "warnings": [codes], "texts": {source: [[arabic, translation], ...]}}

    and beside it, when the main model ran, logprobs-main.npy and logprobs-enhanced.npy.
    """
    document = json.loads(path.read_text(encoding="utf-8"))
    files = {"main": path.with_name(MAIN_NUMBERS), "enhanced": path.with_name(COPY_NUMBERS)}
    logprobs = {which: file for which, file in files.items() if file.exists()}
    if "json" in document:
        # The results of 2026-12-27 say neither: there was no other mode.
        mode, machine = document.get("mode", MADE_BY["mode"]), document.get("machine", "")
        return from_engine1(document["json"], document["about"].get("sound"), logprobs, mode, machine)
    heard = document["recognition"]
    return Result(
        None if heard is None else Recognition.model_validate_json(json.dumps(heard)),
        document["error"],
        document["sound"],
        frozenset(document["warnings"]),
        {source: tuple((ar, text) for ar, text in texts) for source, texts in document["texts"].items()},
        logprobs,
        document.get("numbers") == KEPT and document["copy"],
        document["build"],
        document.get("machine", ""),
    )


def from_engine1(
    result: dict[str, Any],
    sound: str | None,
    logprobs: Mapping[str, Path] | None = None,
    mode: str = MADE_BY["mode"],
    machine: str = "",
) -> Result:
    if "error" in result:
        return Result(None, result["error"]["code"], sound, frozenset())
    codes = {w["code"] for w in result["summary"]["warnings"]}
    texts = {result["translation"]["id"]: tuple((s["ar"], s["en"]) for s in result["segments"])}
    heard = recognition(result, MADE_BY | {"mode": mode})
    warnings = frozenset(codes & ABOUT_THE_FILE)
    return Result(heard, None, sound, warnings, texts, logprobs or {}, machine=machine)


def commit(root: Path, and_: Sequence[str] = ()) -> str:
    """The one that last changed the engine in this folder. and_: what else must be committed."""
    if changed := _git(root, "status", "--porcelain", "--", *ENGINE, *and_):
        raise SystemExit(f"commit these first, or nobody can say what made the results:\n{changed}")
    return _git(root, "log", "-1", "--abbrev=7", "--format=%h", "--", *ENGINE)


def _git(root: Path, *command: str) -> str:
    return subprocess.run(["git", "-C", root, *command], check=True, stdout=subprocess.PIPE, text=True).stdout.strip()


def done(results: Path, made_by: Mapping[str, str | None]) -> set[str]:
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


@contextmanager
def alone(results: Path) -> Iterator[None]:
    """One run at a time writes into a folder."""
    results.mkdir(parents=True, exist_ok=True)
    with (results / "lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit(f"another run is at work in {results}") from None
        lock.write(str(os.getpid()))
        lock.flush()
        yield
