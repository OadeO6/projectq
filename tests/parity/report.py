"""What a comparison of many recordings comes to: may the new engine take the place of the reference?

Each structural difference needs a verdict, given after reading it against the sound and listening: `better`, `as good`
or `worse`. One that is worse, or not judged yet, or a recording without a result, and the answer is no. So it is when
the new results hold no texts, or not what the main model gave: a run without them says so by name (`without`), and
the report repeats it beside the answer.
"""

import tomllib
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from tests.parity.compare import Difference, clock, compare
from tests.parity.quran import arabic
from tests.parity.recordings import Recording
from tests.parity.results import read

VERDICTS = Path(__file__).with_name("verdicts.toml")
ALLOWED = ("better", "as good", "worse")
PARTS = ("texts", "main-model")
"""What a run may leave out, and must then say: the rendered texts, and the numbers of the main model, which has not
run when they were taken from the reference."""


@dataclass(frozen=True)
class Verdict:
    verdict: str
    why: str


@dataclass
class Report:
    compared: dict[Recording, list[Difference]] = field(default_factory=dict)
    absent: list[tuple[Recording, str]] = field(default_factory=list)
    without: Collection[str] = ()
    verdicts: Mapping[str, Mapping[str, Verdict]] = field(default_factory=dict)

    def verdict(self, recording: Recording, difference: Difference) -> str:
        given = self.verdicts.get(recording.name, {}).get(difference.id)
        return given.verdict if given else "not judged"

    def structural(self, verdict: str) -> list[tuple[Recording, Difference]]:
        every = ((r, d) for r, found in self.compared.items() for d in found if d.kind == "structural")
        return [(r, d) for r, d in every if self.verdict(r, d) == verdict]

    @property
    def passes(self) -> bool:
        return bool(self.compared) and not (self.absent or self.structural("worse") or self.structural("not judged"))

    def text(self) -> str:
        kinds = [{d.kind for d in found} for found in self.compared.values()]
        structural = sum("structural" in k for k in kinds)
        timing = sum(k == {"timing"} for k in kinds)
        lines = [
            f"{len(kinds)} recordings compared: {sum(not k for k in kinds)} the same, {timing} timing only, "
            f"{structural} structural; {len(self.absent)} with something missing",
            ("PASSES" if self.passes else "DOES NOT PASS")
            + "".join(f", NOT COMPARED: {part}" for part in self.without),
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
        return "\n".join(lines) + "\n"

    def _lines(self, recording: Recording, d: Difference) -> list[str]:
        given = self.verdicts.get(recording.name, {}).get(d.id)
        return [
            f"  {d.id}  {clock(d.start)} to {clock(d.end)}  {d.what}",
            *_readable("reference:", d.reference),
            *_readable("new:", d.new),
            *([f"      because:   {given.why}"] if given else []),
        ]


def report(
    recordings: Iterable[Recording],
    reference: Path,
    new: Path,
    verdicts: Path = VERDICTS,
    without: Collection[str] = (),
) -> Report:
    made = Report(verdicts=read_verdicts(verdicts), without=sorted(without))
    for recording in recordings:
        files = [folder / recording.name / "result.json" for folder in (reference, new)]
        if missing := [str(f) for f in files if not f.exists()]:
            made.absent.append((recording, " and ".join(missing)))
            continue
        one, other = map(read, files)
        made.compared[recording] = compare(one, other)
        if other.recognition:  # a refusal has neither
            if "texts" not in without and (sources := one.texts.keys() - other.texts.keys()):
                made.absent.append((recording, f"the texts of {', '.join(sorted(sources))}"))
            if "main-model" not in without and one.logprobs and not other.logprobs:
                made.absent.append((recording, "what the main model gave"))
    return made


def read_verdicts(path: Path) -> dict[str, dict[str, Verdict]]:
    """One table a recording, and in it one a difference, by the id the report shows:

    [video-2981cb0b.1f3a9c2e]
    verdict = "as good"
    why = "what is heard there, and why the new caption serves a viewer no less"
    """
    if not path.exists():
        return {}
    found: dict[str, dict[str, Verdict]] = {}
    for recording, given in tomllib.loads(path.read_text(encoding="utf-8")).items():
        found[recording] = {id_: Verdict(**v) for id_, v in given.items()}
        if wrong := [id_ for id_, v in found[recording].items() if v.verdict not in ALLOWED or not v.why.strip()]:
            raise ValueError(f"{recording}: {wrong} needs a `why` and one of {ALLOWED}")
    return found


def _by_recording(some: list[tuple[Recording, Difference]]) -> list[tuple[Recording, list[Difference]]]:
    gathered: dict[Recording, list[Difference]] = {}
    for recording, difference in some:
        gathered.setdefault(recording, []).append(difference)
    return list(gathered.items())


def _readable(side: str, shown: str) -> list[str]:
    """A caption a line, with its Arabic."""
    captions = shown.split(" | ") if shown else ["nothing"]
    lines = ["   ".join(filter(None, (caption, arabic(caption)))) for caption in captions]
    return [f"      {side if n == 0 else '':10} {line}" for n, line in enumerate(lines)]


def _short(d: Difference) -> str:
    return f"{d.what}: {d.reference} -> {d.new}"
