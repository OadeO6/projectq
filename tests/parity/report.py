"""What a comparison of many recordings comes to: may the new engine take the place of the reference?

Each structural difference needs a verdict, given after reading it against the sound and listening: `better`, `as good`
or `worse`. One that is worse, or not judged yet, or a recording without a result, and the answer is no. So it is when
the results of a side come from several builds, or the new ones lack texts or numbers of the main model that the
reference has, unless a run without those was asked for (`without`). Whatever was not compared, for this or any other
reason, stands in the answer itself, and what was left out because somebody asked for it makes the answer PASSES IN
PART.

The reference is engine1-fork, or an earlier run of the package: then the question is what a change to it did.
"""

import datetime
import tomllib
from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from tests.parity.compare import UNEXPLAINED, Difference, breaks, clock, compare, in_other_modes
from tests.parity.quran import arabic
from tests.parity.recordings import Recording
from tests.parity.results import MADE_BY, Result, check_apart, read
from tests.parity.run_engine1 import why_not

VERDICTS = Path(__file__).with_name("verdicts.toml")
ALLOWED = ("better", "as good", "worse")
PARTS = {"texts": "the texts", "main-model": "the main model's numbers"}
"""What a run may leave out, when it is asked to: the rendered texts, and the numbers of the main model, which has not
run when they were taken from engine1-fork's results."""
NEVER = "break, which engine1-fork does not write"
OTHER_MODES = "one side is of a GPU, and the other of a processor"
UNKNOWN = "one side does not say on which. If so, the second model may write other texts there."
TWO_KINDS = "the second model may write other texts there, whatever else was changed (docs/engine.md, `Repeatable`)."


@dataclass(frozen=True)
class Verdict:
    verdict: str
    by: str
    on: datetime.date
    why: str
    heard: tuple[float, float] | None = None
    """From when to when it was listened to, in seconds of the recording."""
    follows: str = ""
    """Instead of `heard`, for a figure about the whole recording: the difference that makes it another, by its id. That
    one was listened to, and nobody has to claim that they heard all of an hour."""

    def __post_init__(self) -> None:
        if self.verdict not in ALLOWED:
            raise ValueError(f"the verdict is one of {ALLOWED}")
        if type(self.on) is not datetime.date or self.on > datetime.date.today() or not self.by.strip():
            raise ValueError("a verdict says who gave it (`by`) and when (`on`, a date that has been)")
        if (self.heard is None) == (not self.follows):
            raise ValueError("a verdict says which seconds were listened to (`heard`), or what it `follows` from")
        if self.heard is not None and (len(self.heard) != 2 or not 0 <= self.heard[0] < self.heard[1] < float("inf")):
            raise ValueError("a verdict says which seconds were listened to (`heard`, from and to)")
        if len(self.why) < 25:
            raise ValueError("a verdict says in a sentence `why`")


@dataclass
class Makers:
    """What made the results of one side, and on which kinds of machine."""

    builds: Counter[str] = field(default_factory=Counter)
    models: Counter[str] = field(default_factory=Counter)
    machines: Counter[str] = field(default_factory=Counter)

    def add(self, result: Result) -> None:
        self.builds[result.build] += 1
        if result.recognition:
            how = result.recognition.made_by
            self.models[f"{how.models} on {how.mode}"] += 1
            self.machines.update([result.machine] if result.machine else [])

    @property
    def are_one(self) -> bool:
        """Results of several builds or sets of models are no answer about any."""
        return len(self.builds) == 1 and len(self.models) <= 1

    def __str__(self) -> str:
        made = f"build {_counted(self.builds)}; models {_counted(self.models)}"
        return made + (f"; heard on {_counted(self.machines)}" if self.machines else "")


@dataclass
class Report:
    compared: dict[Recording, list[Difference]] = field(default_factory=dict)
    absent: list[tuple[Recording, str]] = field(default_factory=list)
    reference: Makers = field(default_factory=Makers)
    new: Makers = field(default_factory=Makers)
    breaks: dict[Recording, list[float]] = field(default_factory=dict)
    """Where `break` is another, and by how much: compare.py says why that is no difference to judge."""
    other_machines: int = 0
    """How many recordings the two runs heard on two kinds of machine."""
    unknown_machines: int = 0
    """And of how many one of the two does not say on which."""
    left_out: list[str] = field(default_factory=list)
    """Not compared because somebody asked for it."""
    not_compared: list[str] = field(default_factory=list)
    """Not compared because there is nothing to compare it with."""
    verdicts: Mapping[str, Mapping[str, Verdict]] = field(default_factory=dict)

    def verdict(self, recording: Recording, difference: Difference) -> str:
        given = self.verdicts.get(recording.name, {}).get(difference.id)
        return given.verdict if given else "not judged"

    def structural(self, verdict: str) -> list[tuple[Recording, Difference]]:
        every = ((r, d) for r, found in self.compared.items() for d in found if d.kind == "structural")
        return [(r, d) for r, d in every if self.verdict(r, d) == verdict]

    @property
    def passes(self) -> bool:
        unsettled = self.absent or self.structural("worse") or self.structural("not judged")
        return self.reference.are_one and self.new.are_one and not unsettled

    @property
    def answer(self) -> str:
        said = ("PASSES IN PART" if self.left_out else "PASSES") if self.passes else "DOES NOT PASS"
        if lacking := "; ".join(self.left_out + self.not_compared):
            return f"{said}. NOT COMPARED: {lacking}"
        return f"{said}. Everything was compared." if self.passes else f"{said}."

    def text(self) -> str:
        kinds = [{d.kind for d in found} for found in self.compared.values()]
        structural = sum("structural" in k for k in kinds)
        timing = sum(k == {"timing"} for k in kinds)
        lines = [
            f"{len(kinds)} recordings compared: {sum(not k for k in kinds)} the same, {timing} timing only, "
            f"{structural} structural; {len(self.absent)} with something missing",
            f"reference: {self.reference}",
            f"new: {self.new}",
        ]
        lines += [f"  missing: {r.name}: {what}" for r, what in self.absent]
        for verdict in ("worse", "not judged", "as good", "better"):
            if some := self.structural(verdict):
                lines += ["", f"{verdict.upper()}: {len(some)}"]
                for recording, found in _by_recording(some):
                    lines.append(f"{recording.name}   {recording.kind}   {recording.file}")
                    lines += [line for d in found for line in self._lines(recording, d)]
        moved = {r: [d for d in found if d.kind == "timing"] for r, found in self.compared.items()}
        if any(moved.values()):
            lines += ["", "TIMING ONLY, ends that moved a little:"]
            lines += [f"  {r.name}: {len(found)}, such as {_short(found[0])}" for r, found in moved.items() if found]
        if self.other_machines:
            lines += ["", f"{self.other_machines} recordings were heard on two kinds of machine: {TWO_KINDS}"]
        if self.unknown_machines:
            lines += ["", f"{self.unknown_machines} recordings may have been heard on two kinds of machine: {UNKNOWN}"]
        if apart := [by for found in self.breaks.values() for by in found]:
            where = f"{len(apart)} words of {len(self.breaks)} recordings, by up to {max(apart):.2g}"
            lines += ["", f"`break` is another for {where}. No caption shows it."]
        return "\n".join([*lines, "", self.answer]) + "\n"

    def _lines(self, recording: Recording, d: Difference) -> list[str]:
        lines = [
            f"  {d.id}  {clock(d.start)} to {clock(d.end)}  {d.what}",
            *_readable("reference:", d.reference),
            *_readable("new:", d.new),
        ]
        if v := self.verdicts.get(recording.name, {}).get(d.id):
            how = f"heard {v.heard[0]:g} to {v.heard[1]:g} s" if v.heard else f"follows from {v.follows}"
            lines.append(f"      because:   {v.why} ({v.by}, {v.on}, {how})")
        return lines


def report(
    recordings: Iterable[Recording],
    reference: Path,
    new: Path,
    verdicts: Path = VERDICTS,
    without: Collection[str] = (),
    left_out: int = 0,
) -> Report:
    """`left_out`: how many recordings of the list are not among these."""
    check_apart(reference, new)
    made = Report(verdicts=read_verdicts(verdicts))
    made.left_out += [PARTS[part] for part in sorted(without)]
    made.left_out += [f"{left_out} other recordings of the list"] if left_out else []
    no_texts, no_numbers, copies, other_modes, other_machines, unknown_machines = Counter[str](), 0, 0, 0, 0, 0
    for recording in recordings:
        files = [folder / recording.name / "result.json" for folder in (reference, new)]
        if missing := [str(f) for f in files if not f.exists()]:
            made.absent.append((recording, " and ".join(missing)))
            continue
        one, other = map(read, files)
        if other.of_engine1 and not one.of_engine1:
            raise ValueError(f"{files[1]} is of engine1-fork, and {files[0]} is not. Are the folders swapped?")
        if one.of_engine1 and (why := why_not(files[0].parent)):
            made.absent.append((recording, f"a reference that counts ({why})"))
        if "main-model" in without:
            one, other = _without_main(one), _without_main(other)
        if one.recognition and other.recognition:  # a refusal has neither texts nor numbers
            if "texts" not in without and (sources := one.texts.keys() - other.texts.keys()):
                made.absent.append((recording, f"the texts of {', '.join(sorted(sources))}"))
            if "main" in one.logprobs and "main" not in other.logprobs:
                made.absent.append((recording, PARTS["main-model"]))
            if "texts" not in without:
                no_texts.update(other.texts.keys() - one.texts.keys() or ([] if one.texts else ["any Source"]))
            if in_other_modes(one, other):
                other_modes += 1
            elif "main-model" not in without and "main" not in one.logprobs:
                no_numbers += 1
            copies += one.made_copy and other.made_copy and (one.copy_not_kept or other.copy_not_kept)
            if one.machine or not one.of_engine1:
                unknown_machines += not (one.machine and other.machine)
                other_machines += bool(one.machine and other.machine) and one.machine != other.machine
        made.reference.add(one)
        made.new.add(other)
        if not one.of_engine1 and (apart := breaks(one, other)):
            made.breaks[recording] = apart
        made.compared[recording] = compare(one, other)
        _check_heard(recording, made, max(r.recognition.duration if r.recognition else 0 for r in (one, other)))
    made.not_compared += [NEVER] if MADE_BY["build"] in made.reference.builds else []
    made.not_compared += [f"the texts in {source} of {n} recordings" for source, n in sorted(no_texts.items())]
    made.not_compared += [f"{PARTS['main-model']} of {no_numbers} recordings"] if no_numbers else []
    made.not_compared += [f"{PARTS['main-model']} of {other_modes} recordings: {OTHER_MODES}"] if other_modes else []
    made.not_compared += (
        [f"the enhanced copies of {copies} recordings, but that both engines made one"] if copies else []
    )
    made.other_machines, made.unknown_machines = other_machines, unknown_machines
    return made


def _counted(some: Counter[str]) -> str:
    return " AND ".join(f"{what} ({n})" for what, n in some.most_common()) or "none"


def _without_main(result: Result) -> Result:
    return replace(result, logprobs={which: file for which, file in result.logprobs.items() if which != "main"})


def _check_heard(recording: Recording, made: Report, length: int) -> None:
    """Whoever gave a verdict has listened to all of the place, and to nothing that is not there."""
    verdicts = made.verdicts.get(recording.name, {})
    listened_to = {d.id for d in made.compared[recording] if d.id in verdicts and verdicts[d.id].heard}
    for d in made.compared[recording]:
        given = verdicts.get(d.id)
        if not given:
            continue
        if given.heard is None:
            if d.what != UNEXPLAINED:
                raise ValueError(f"{recording.name}.{d.id} has a place of its own: that is what has to be `heard`")
            if given.follows not in listened_to:
                raise ValueError(f"{recording.name}.{d.id} follows from {given.follows}, which nobody listened to")
            continue
        if not length:  # two refusals: there is nothing to listen to
            continue
        start, end = (round(1000 * t) for t in given.heard)
        if not (start <= d.start and min(d.end, length) <= end <= length):
            place = f"{clock(d.start)} to {clock(min(d.end, length))} of {clock(length)}"
            raise ValueError(f"{recording.name}.{d.id} is at {place}: that is what has to be `heard`")


def read_verdicts(path: Path) -> dict[str, dict[str, Verdict]]:
    """One table a recording, and in it one a difference, by the id the report shows:

    [video-2981cb0b.1f3a9c2e]
    verdict = "as good"
    by = "who listened"
    on = 2026-12-28
    heard = [12.5, 19.0]
    why = "what is heard there, and why the new caption serves a viewer no less"
    """
    if not path.exists():
        return {}
    listed: dict[str, dict[str, dict[str, Any]]] = tomllib.loads(path.read_text(encoding="utf-8"))
    found: dict[str, dict[str, Verdict]] = {}
    for recording, given in listed.items():
        for id_, v in given.items():
            try:
                found.setdefault(recording, {})[id_] = Verdict(**v)
            except (TypeError, ValueError) as e:
                raise ValueError(f"{recording}.{id_}: {e}") from e
    return found


def _by_recording(some: list[tuple[Recording, Difference]]) -> list[tuple[Recording, list[Difference]]]:
    gathered: dict[Recording, list[Difference]] = {}
    for recording, difference in some:
        gathered.setdefault(recording, []).append(difference)
    return list(gathered.items())


def _readable(side: str, shown: str) -> list[str]:
    """A caption a line, with the Arabic of its words."""
    captions = shown.split(" | ") if shown else ["nothing"]
    lines = ["   ".join(filter(None, (caption, arabic(caption)))) for caption in captions]
    return [f"      {side if n == 0 else '':10} {line}" for n, line in enumerate(lines)]


def _short(d: Difference) -> str:
    return f"{d.what}: {d.reference} -> {d.new}"
