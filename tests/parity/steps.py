"""How far do two engines go together on a recording, and where do they part?

A word that is wrong at the end was made wrong somewhere: by `prepare`, by the main model, or by one of the 45 steps
after it, each of which changes the words that the one before left. This goes through them in the order in which they
work, and names the first that differs. Whatever comes after it only follows from it.

An engine that is not finished gives no Recognition yet, and is followed as far as it goes. That is no pass: whatever
was not compared, for this or another reason, is named in the answer. Something that the new engine must have made and
that is not there is a difference.
"""

import json
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import zip_longest
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from tests.parity.compare import clock
from tests.parity.recordings import Recording
from tests.parity.results import MADE_BY, check_apart
from tests.parity.run_engine1 import why_not

Word = tuple[int, float, float, str]
"""Its number, when it begins and ends, and which step put it there."""

PREPARE, MAIN = "prepare", "main model"


@dataclass(frozen=True)
class Together:
    steps: int
    """How many are the same, up to the first that is not."""
    until: str = ""
    """The last of them."""
    parts_at: str = ""
    """The first that differs, and how. Empty: they go together in all that was compared."""
    not_compared: tuple[str, ...] = ()

    def __str__(self) -> str:
        said = f"the same for {self.steps} steps, up to {self.until}" if self.steps else "nothing the same"
        said += f"; then they part at {self.parts_at}" if self.parts_at else ""
        return said + "".join(f"; not compared: {what}" for what in self.not_compared)


@dataclass
class Followed:
    """The same for a list of recordings."""

    found: dict[str, Together] = field(default_factory=dict)
    absent: dict[str, str] = field(default_factory=dict)
    """Those without a new result, and why there should be one."""
    no_reference: dict[str, str] = field(default_factory=dict)
    left_out: int = 0
    """How many of the list nobody asked for."""

    @property
    def parted(self) -> int:
        return sum(bool(t.parts_at) for t in self.found.values()) + len(self.absent)

    @property
    def not_compared(self) -> list[str]:
        some = Counter(what for t in self.found.values() for what in t.not_compared)
        said = [f"{what} ({n} recordings)" for what, n in some.most_common()]
        said += [f"{len(self.no_reference)} recordings that the reference does not have"] if self.no_reference else []
        return said + ([f"{self.left_out} other recordings of the list"] if self.left_out else [])

    @property
    def answer(self) -> str:
        said = f"{len(self.found) - sum(bool(t.parts_at) for t in self.found.values())} recordings"
        if self.parted:
            missing = f", and {len(self.absent)} of them have no new result" if self.absent else ""
            return f"THEY PART on {self.parted} recordings{missing}. In what was compared, {said} are the same."
        if self.not_compared:
            lacking = "; ".join(self.not_compared)
            return f"NOT ALL COMPARED. {said} are the same in what was compared. NOT COMPARED: {lacking}"
        return f"THE SAME IN EVERY STEP, on {said}. The captions made of them are for `compare` to judge."

    def text(self) -> str:
        lines = [f"{name}: {found}" for name, found in self.found.items()]
        lines += [f"{name}: no new result: {why}" for name, why in self.absent.items()]
        lines += [f"{name}: not compared: {why}" for name, why in self.no_reference.items()]
        return "\n".join([*lines, "", self.answer]) + "\n"


def follow(recordings: Iterable[Recording], reference: Path, new: Path, left_out: int = 0) -> Followed:
    check_apart(reference, new)
    made, engines = Followed(left_out=left_out), Counter[str]()
    for name in (r.name for r in recordings):
        if why := why_not(reference / name):
            made.no_reference[name] = why
        elif not (new / name / "result.json").exists():
            made.absent[name] = f"{new / name / 'result.json'} is not there"
        else:
            other = _way(new / name)
            engines[other.made_by] += 1
            made.found[name] = together(_way(reference / name), other)
    if len(engines) > 1:
        raise ValueError(f"the new results are of several engines, and no answer about any: {dict(engines)}")
    return made


@dataclass(frozen=True)
class Way:
    """What an engine made of a recording: a value for each step, in their order."""

    steps: dict[str, Any]
    finished: bool
    """There is a Recognition, or the file was refused. Otherwise the engine goes only as far as this."""
    made_by: str
    is_reference: bool


def together(reference: Way, new: Way) -> Together:
    if not reference.is_reference:
        raise ValueError(f"made by {reference.made_by}: that is not the reference. Are the folders swapped?")
    one, other = reference.steps, dict(new.steps)
    not_compared = []
    if one[PREPARE] == other[PREPARE] and reference.finished and _was_heard(reference):
        if MAIN not in one:
            not_compared.append("the main model's numbers, which the reference did not keep")
            other.pop(MAIN, None)
        if one.keys() <= {PREPARE, MAIN}:
            not_compared.append("the words after each step, which the reference did not keep")
            other = {step: made for step, made in other.items() if step in one}
    until = ""
    for done, (step, theirs) in enumerate(zip_longest(one, other)):
        if theirs is None and not new.finished and step != MAIN:
            rest = f"{len(one) - done} of {len(one)} steps, from {step} on, which the new engine does not have yet"
            return Together(done, until, not_compared=(rest, *not_compared))
        if theirs != step:
            differs = f"{step or 'the end'}, where the new engine has {theirs or 'kept nothing'}"
            return Together(done, until, differs, tuple(not_compared))
        if differs := _difference(one[step], other[step]):
            return Together(done, until, f"{step}: {differs}", tuple(not_compared))
        until = step
    return Together(len(one), until, not_compared=tuple(not_compared))


def _was_heard(way: Way) -> bool:
    """A file that was refused has no way beyond `prepare`."""
    return not way.steps[PREPARE].startswith("refused")


def _way(folder: Path) -> Way:
    document = json.loads((folder / "result.json").read_text(encoding="utf-8"))
    is_reference = "json" in document
    if is_reference:
        said, sound = document["json"], document["about"].get("sound")
        error, finished = said["error"]["code"] if "error" in said else None, True
        made_by = f"{MADE_BY['models']} {MADE_BY['build']}"
    else:
        sound, error = document["sound"], document["error"]
        finished = bool(document["recognition"] or error)
        made_by = f"build {document['build']} with models {document['models']}"
    steps: dict[str, Any] = {PREPARE: f"refused as {error}" if error else sound}
    numbers, passes = folder / "logprobs-main.npy", folder / "passes.json"
    if numbers.exists():
        steps[MAIN] = np.load(numbers, mmap_mode="r")
    trace = json.loads(passes.read_text(encoding="utf-8")).get("trace") if passes.exists() else None
    for step, words in trace or []:
        steps[_once(step, steps)] = [tuple(w) for w in words]
    return Way(steps, finished, made_by, is_reference)


def _once(step: str, steps: dict[str, Any]) -> str:
    return step if step not in steps else _once(f"{step} again", steps)


def _difference(before: Any, now: Any) -> str:
    """Empty when they are the same."""
    if isinstance(before, np.ndarray):
        return _numbers(before, now)
    if isinstance(before, list):
        return _words(before, now)
    return "" if before == now else f"{before}, now {now}"


def _numbers(before: NDArray[np.float32], now: NDArray[np.float32]) -> str:
    if before.shape != now.shape or before.dtype != now.dtype:
        return f"{before.dtype} {before.shape}, now {now.dtype} {now.shape}"
    rows = np.flatnonzero((np.asarray(before) != np.asarray(now)).any(1))
    if not len(rows):
        return ""
    most = float(np.abs(np.asarray(before[rows], np.float64) - now[rows]).max())
    return f"{len(rows)} of {len(before)} rows differ, by up to {most:.2g}, the first at {clock(int(rows[0]) * 20)}"


def _words(before: list[Word], now: list[Word]) -> str:
    gone, came = [w for w in before if w not in now], [w for w in now if w not in before]
    if not gone and not came:
        return "" if before == now else "the same words in another order"
    first = min(w[1] for w in gone + came)
    return (
        f"{len(gone)} words gone, {len(came)} new, the first at {clock(round(first * 1000))}: {gone[:3]} -> {came[:3]}"
    )
