"""How far do two engines go together on a recording, and where do they part?

A word that is wrong at the end was made wrong somewhere: by `prepare`, by the main model, or by one of the 45 steps
after it, each of which changes the words that the one before left. This goes through them in the order in which they
work, and names the first that differs. Whatever comes after it only follows from it.
"""

import json
from dataclasses import dataclass
from itertools import zip_longest
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from tests.parity.compare import clock

Word = tuple[int, float, float, str]
"""Its number, when it begins and ends, and which step put it there."""


MAIN = "main model"


@dataclass(frozen=True)
class Together:
    steps: int
    """How many are the same, up to the first that is not."""
    until: str
    """The last of them."""
    parts_at: str = ""
    """The first that differs, and how. Empty: they go together as far as the new engine goes."""
    whole: bool = False
    """The new engine has gone all of the way, and nowhere otherwise."""
    without_numbers: bool = False
    """One of the two has not kept what the main model gave, so that was not compared."""

    def __str__(self) -> str:
        said = f"the same for {self.steps} steps, up to {self.until}" if self.steps else "nothing the same"
        said += f"; then they part at {self.parts_at}" if self.parts_at else ""
        return said + ("; the main model's numbers were not compared" if self.without_numbers else "")


def together(reference: Path, new: Path) -> Together:
    """Both are the folder of a recording."""
    one, other = _way(reference), _way(new)
    without = (MAIN in one) != (MAIN in other)
    for way in (one, other) if without else ():
        way.pop(MAIN, None)
    until = ""
    for done, (step, theirs) in enumerate(zip_longest(one, other)):
        if theirs is None:
            return Together(done, until, without_numbers=without)
        if step != theirs:
            return Together(done, until, f"{step or 'the end'}, where the new engine has {theirs}", False, without)
        if differs := _difference(one[step], other[step]):
            return Together(done, until, f"{step}: {differs}", False, without)
        until = step
    return Together(len(one), until, whole=True, without_numbers=without)


def _way(folder: Path) -> dict[str, Any]:
    """What each step made, in their order."""
    document = json.loads((folder / "result.json").read_text(encoding="utf-8"))
    if "json" in document:
        about, said = document["about"], document["json"]
        way: dict[str, Any] = {"prepare": about.get("sound") or said["error"]["code"]}
    else:
        way = {"prepare": document["sound"] or document["error"]}
    numbers, passes = folder / "logprobs-main.npy", folder / "passes.json"
    if numbers.exists():
        way[MAIN] = np.load(numbers, mmap_mode="r")
    trace = json.loads(passes.read_text(encoding="utf-8")).get("trace") if passes.exists() else None
    for step, words in trace or []:
        way[_once(step, way)] = [tuple(w) for w in words]
    return way


def _once(step: str, way: dict[str, Any]) -> str:
    return step if step not in way else _once(f"{step} again", way)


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
