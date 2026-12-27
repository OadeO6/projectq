"""What a comparison of many recordings comes to: may the new engine take the place of the reference?

Each structural difference needs a verdict, given after reading it against the sound and listening: `better`, `as good`
or `worse`. One that is worse, or not judged yet, or a recording without a result, and the answer is no. So it is when
the new results come from several builds, hold no texts, or not what the main model gave, unless a run without those was
asked for (`without`). Whatever was not compared, for this or any other reason, stands in the answer itself, and what
was left out because somebody asked for it makes the answer PASSES IN PART.
"""

import datetime
import tomllib
from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from tests.parity.compare import Difference, clock, compare
from tests.parity.quran import arabic
from tests.parity.recordings import Recording
from tests.parity.results import MADE_BY, Result, read
from tests.parity.run_engine1 import why_not

VERDICTS = Path(__file__).with_name("verdicts.toml")
ALLOWED = ("better", "as good", "worse")
PARTS = {"texts": "the texts", "main-model": "the main model's numbers"}
"""What a run may leave out, when it is asked to: the rendered texts, and the numbers of the main model, which has not
run when they were taken from the reference."""
NOT_YET = "what render says beside the texts (review, repeats, surahs, percent)"
"""engine1-fork's results have it and the conversion drops it. To be compared as soon as render is moved."""
NEVER = "break, which engine1-fork does not write"


@dataclass(frozen=True)
class Verdict:
    verdict: str
    by: str
    on: datetime.date
    heard: tuple[float, float]
    """From when to when it was listened to, in seconds of the recording."""
    why: str

    def __post_init__(self) -> None:
        if self.verdict not in ALLOWED:
            raise ValueError(f"the verdict is one of {ALLOWED}")
        if type(self.on) is not datetime.date or self.on > datetime.date.today() or not self.by.strip():
            raise ValueError("a verdict says who gave it (`by`) and when (`on`, a date that has been)")
        if len(self.heard) != 2 or not 0 <= self.heard[0] < self.heard[1] < float("inf"):
            raise ValueError("a verdict says which seconds were listened to (`heard`, from and to)")
        if len(self.why) < 25:
            raise ValueError("a verdict says in a sentence `why`")


@dataclass
class Report:
    compared: dict[Recording, list[Difference]] = field(default_factory=dict)
    absent: list[tuple[Recording, str]] = field(default_factory=list)
    builds: Counter[str] = field(default_factory=Counter)
    models: Counter[str] = field(default_factory=Counter)
    """What made the new results. More than one build or set of models, and they are no answer about any."""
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
        return len(self.builds) == 1 and len(self.models) <= 1 and not unsettled

    @property
    def answer(self) -> str:
        said = ("PASSES IN PART" if self.left_out else "PASSES") if self.passes else "DOES NOT PASS"
        return f"{said}. NOT COMPARED: {'; '.join(self.left_out + self.not_compared)}"

    def text(self) -> str:
        kinds = [{d.kind for d in found} for found in self.compared.values()]
        structural = sum("structural" in k for k in kinds)
        timing = sum(k == {"timing"} for k in kinds)
        lines = [
            f"{len(kinds)} recordings compared: {sum(not k for k in kinds)} the same, {timing} timing only, "
            f"{structural} structural; {len(self.absent)} with something missing",
            f"reference: build {MADE_BY['build']}",
            f"new: build {_counted(self.builds)}; models {_counted(self.models)}",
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
        return "\n".join([*lines, "", self.answer]) + "\n"

    def _lines(self, recording: Recording, d: Difference) -> list[str]:
        lines = [
            f"  {d.id}  {clock(d.start)} to {clock(d.end)}  {d.what}",
            *_readable("reference:", d.reference),
            *_readable("new:", d.new),
        ]
        if v := self.verdicts.get(recording.name, {}).get(d.id):
            lines.append(f"      because:   {v.why} ({v.by}, {v.on}, heard {v.heard[0]:g} to {v.heard[1]:g} s)")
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
    if reference.resolve() == new.resolve():
        raise ValueError(f"{reference} is compared with itself")
    made = Report(verdicts=read_verdicts(verdicts), not_compared=[NOT_YET, NEVER])
    made.left_out += [PARTS[part] for part in sorted(without)]
    made.left_out += [f"{left_out} other recordings of the list"] if left_out else []
    no_numbers = 0
    for recording in recordings:
        files = [folder / recording.name / "result.json" for folder in (reference, new)]
        if missing := [str(f) for f in files if not f.exists()]:
            made.absent.append((recording, " and ".join(missing)))
            continue
        one, other = map(read, files)
        if one.build != MADE_BY["build"]:
            raise ValueError(f"{files[0]} is of build {one.build}: that is not the reference. Are the folders swapped?")
        if why := why_not(files[0].parent):
            made.absent.append((recording, f"a reference that counts ({why})"))
        if "main-model" in without:
            one, other = _without_main(one), _without_main(other)
        if one.recognition and other.recognition:  # a refusal has neither texts nor numbers
            if "texts" not in without and (sources := one.texts.keys() - other.texts.keys()):
                made.absent.append((recording, f"the texts of {', '.join(sorted(sources))}"))
            if "main" in one.logprobs and "main" not in other.logprobs:
                made.absent.append((recording, PARTS["main-model"]))
            no_numbers += "main-model" not in without and "main" not in one.logprobs
        made.builds[other.build] += 1
        if other.recognition:
            how = other.recognition.made_by
            made.models[f"{how.models} on {how.mode}"] += 1
            if how.mode != "cpu":
                made.absent.append((recording, "a result made on the CPU, as the reference was"))
        made.compared[recording] = compare(one, other)
        _check_heard(recording, made, max(r.recognition.duration if r.recognition else 0 for r in (one, other)))
    made.not_compared += [f"{PARTS['main-model']} of {no_numbers} recordings"] if no_numbers else []
    return made


def _counted(some: Counter[str]) -> str:
    return " AND ".join(f"{what} ({n})" for what, n in some.most_common()) or "none"


def _without_main(result: Result) -> Result:
    return replace(result, logprobs={which: file for which, file in result.logprobs.items() if which != "main"})


def _check_heard(recording: Recording, made: Report, length: int) -> None:
    """Whoever gave a verdict has listened to all of the place, and to nothing that is not there."""
    for d in made.compared[recording]:
        given = made.verdicts.get(recording.name, {}).get(d.id)
        if not given or not length:  # two refusals: there is nothing to listen to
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
