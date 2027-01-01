"""How far do two engines go together on a recording, and where do they part?

A word that is wrong at the end was made wrong somewhere: by `prepare`, by the main model, by a clearer copy of the
recording, or by one of the 45 steps after them, each of which changes the words that the one before left. This goes
through them in the order in which they work, and names the first that differs. Whatever comes after it only follows
from it.

Something that the new engine must have made and that is not there is a difference, the last steps too. Whatever was not
compared is named in the answer, and that is no pass.

The reference is engine1-fork, or an earlier run of the package.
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
from projectq_workers.engine1.recognition import ABOUT_THE_FILE

from tests.parity.compare import clock
from tests.parity.names import Traced, apart
from tests.parity.recordings import Recording
from tests.parity.results import COPY_NUMBERS, KEPT, MADE_BY, MAIN_NUMBERS, check_apart
from tests.parity.run_engine1 import why_not

PREPARE, MAIN, COPY, ROUNDS = "prepare", "main model", "clearer copy", "rounds"
"""The steps before the words: what `prepare` made and told of the file, the main model's numbers for it and for the
clearer copy of a recording that was hard to hear, and how often the recording was searched for words."""
BEFORE_WORDS = {PREPARE, MAIN, COPY, ROUNDS}
TAKEN = "what the models said, which was taken from engine1-fork's results"
OF_COPY = "the samples of the clearer copy and the main model's numbers for it"
UNKNOWN_ROUNDS = "whether both searched equally often, once or twice, which one side does not say"
OTHER_MODES = "the main model's numbers, of a GPU on one side and of a processor on the other"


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
    def _until(self) -> str:
        """How far those go together that part nowhere."""
        until = Counter(t.until or "nothing" for t in self.found.values() if not t.parts_at)
        return ", ".join(f"{n} up to {step}" for step, n in until.most_common())

    @property
    def answer(self) -> str:
        said = f"{len(self.found) - sum(bool(t.parts_at) for t in self.found.values())} recordings"
        said += f" ({self._until})" if self._until else ""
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
    made, engines = Followed(left_out=left_out), (Counter[str](), Counter[str]())
    for name in (r.name for r in recordings):
        ours = _is_of_the_package(reference / name)
        if ours and (new / name / "result.json").exists() and not _is_of_the_package(new / name):
            raise ValueError(f"{new / name} is of engine1-fork, and its reference is not. Are the folders swapped?")
        if not ours and (why := why_not(reference / name)):
            made.no_reference[name] = why
        elif not (new / name / "result.json").exists():
            made.absent[name] = f"{new / name / 'result.json'} is not there"
        else:
            one, other = _way(reference / name), _way(new / name)
            for side, way in zip(engines, (one, other), strict=True):
                side[way.made_by] += 1
            made.found[name] = together(one, other)
    for which, side in zip(("reference's", "new"), engines, strict=True):
        if len(side) > 1:
            raise ValueError(f"the {which} results are of several engines, and no answer about any: {dict(side)}")
    return made


@dataclass(frozen=True)
class Way:
    """What an engine made of a recording: a value for each step, in their order."""

    steps: dict[str, Any]
    made_by: str
    mode: str
    numbers_kept: bool = False
    """The engine did not run the main model, but took the numbers that engine1-fork's results have."""
    rounds_known: bool = True
    """False for a result of engine1-fork that does not say whether it searched once or twice. Ours says it, but for the
    earliest."""


def together(reference: Way, new: Way) -> Together:
    one, other = dict(reference.steps), dict(new.steps)
    not_compared = []
    if _was_heard(reference):
        taken = reference.numbers_kept or new.numbers_kept
        if other_numbers := taken or reference.mode != new.mode:
            not_compared.append(TAKEN if taken else OTHER_MODES)
            one.pop(MAIN, None)
            other.pop(MAIN, None)
        elif MAIN not in one:
            not_compared.append("the main model's numbers, which the reference did not keep")
            other.pop(MAIN, None)
        neither_kept = isinstance(one.get(COPY), str) and isinstance(other.get(COPY), str)
        if COPY in one and COPY in other and (other_numbers or neither_kept):
            not_compared.append(OF_COPY)  # but that both made one is
            one[COPY] = other[COPY]
        if ROUNDS not in one or not new.rounds_known:
            not_compared.append(UNKNOWN_ROUNDS)
            one.pop(ROUNDS, None)
            other.pop(ROUNDS, None)
        if reference.steps.keys() <= BEFORE_WORDS:
            not_compared.append("the words after each step, which the reference did not keep")
            other = {step: made for step, made in other.items() if step in one or step == COPY}
    until = ""
    for done, (step, theirs) in enumerate(zip_longest(one, other)):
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
    if "json" in document:
        said, sound = document["json"], document["about"].get("sound")
        mode = document.get("mode", MADE_BY["mode"])
        error = said["error"]["code"] if "error" in said else None
        # What its reading model read stays on the machine of Modal.
        rounds = _rounds(folder, document["about"]) if mode == MADE_BY["mode"] else None
        told = ABOUT_THE_FILE & {warning["code"] for warning in said.get("summary", {}).get("warnings", [])}
        made_by = f"{MADE_BY['models']} {MADE_BY['build']} on {mode}"
    else:
        sound, error, told, rounds = (document.get(name) for name in ("sound", "error", "warnings", "rounds"))
        if not error and not document["recognition"]:
            raise ValueError(f"{folder} has no Recognition: run it again with the finished engine, into another folder")
        mode = document.get("mode", "cpu")  # until 2027-01-01 there was no other, and nothing said so
        made_by = f"build {document['build']} with models {document['models']} on {mode}"
        if "copy" not in document:
            raise ValueError(
                f"{folder} does not say whether a clearer copy was made: run it again, into another folder"
            )
    steps: dict[str, Any] = {PREPARE: f"refused as {error}" if error else " ".join([str(sound), *sorted(told or [])])}
    passes = folder / "passes.json"
    for step, numbers in ((MAIN, folder / MAIN_NUMBERS), (COPY, folder / COPY_NUMBERS)):
        if numbers.exists():
            steps[step] = np.load(numbers, mmap_mode="r")
    if document.get("copy") and COPY not in steps:
        steps[COPY] = "made, and its numbers not kept"
    if rounds and not error:
        steps[ROUNDS] = rounds
    trace = json.loads(passes.read_text(encoding="utf-8")).get("trace") if passes.exists() else None
    for step, words in trace or []:
        steps[_once(step, steps)] = [tuple(w) for w in words]
    rounds_known = rounds is not None or "json" not in document
    return Way(steps, made_by, mode, document.get("numbers") == KEPT, rounds_known)


def _rounds(folder: Path, about: dict[str, Any]) -> int | None:
    """Of the reference: 1 when it never read the sound that its words left over. Else it may have searched again or
    not, which it did not keep."""
    read = folder.parents[1] / "tree/work/whisper_verses" / f"{about.get('key')}.json"
    return None if read.exists() and json.loads(read.read_text(encoding="utf-8")) else 1


def _is_of_the_package(folder: Path) -> bool:
    result = folder / "result.json"
    return result.exists() and "recognition" in json.loads(result.read_text(encoding="utf-8"))


def _once(step: str, steps: dict[str, Any]) -> str:
    return step if step not in steps else _once(f"{step} again", steps)


def _difference(before: Any, now: Any) -> str:
    """Empty when they are the same."""
    if isinstance(before, np.ndarray) and isinstance(now, np.ndarray):
        return _numbers(before, now)
    if isinstance(before, np.ndarray) or isinstance(now, np.ndarray):  # the other is a text: they were not kept
        before, now = ("numbers" if isinstance(one, np.ndarray) else one for one in (before, now))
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


def _words(before: list[Traced], now: list[Traced]) -> str:
    differ = apart(before, now)
    if differ is None:
        return ""
    gone, came = differ
    if not gone and not came:
        return "the same words in another order"
    first = min(w[1] for w in gone + came)
    return (
        f"{len(gone)} words gone, {len(came)} new, the first at {clock(round(first * 1000))}: {gone[:3]} -> {came[:3]}"
    )
