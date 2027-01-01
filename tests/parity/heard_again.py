"""Do the models that are asked about parts of a recording say here what they said for the reference?

    nice -n 19 uv run python -m tests.parity.heard_again REFERENCE MODELS --only NAME [--only NAME]...

The package goes through each recording with the reference's kept answers, as `run_package --kept` does. For every part
that a pass asks about, the model here is asked too, about the very same samples, and the two texts must be the same,
letter by letter. The third model gives numbers, and they must be the same to the bit. What was kept goes on to the
pass, so that a difference does not lead to other questions.

engine1-fork's reading model draws a text at random where it is not sure of its first one, and ours never does
(docs/engine.md, "Otherwise than in engine1-fork"). Where the kept text was drawn, the two differ, here as in any second
run of engine1-fork, and nothing kept tells which texts those are: 33 of 7,865.

It ends as `side_by_side` does: with 0 only when nothing differs and each model was asked something. What the second
model reads for a doubt was never kept, and is counted, not compared.
"""

import argparse
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from projectq_contracts.recognition import MadeBy
from projectq_engine.listening.engine import VERSION
from projectq_engine.listening.models import Numbers
from projectq_engine.listening.sound import Samples, part

from tests.parity.kept import Kept, NotKept
from tests.parity.recordings import fast_set
from tests.parity.run_package import Engine, sound_of
from tests.parity.side_by_side import Tally
from tests.parity.switches import start_clean

if TYPE_CHECKING:
    from projectq_engine.listening.models.reading import ReadingModel
    from projectq_engine.listening.models.second import SecondModel
    from projectq_engine.listening.models.third import ThirdModel


class Again(Kept):
    """The kept answers, each held against what the model says now."""

    def __init__(
        self,
        results: Path,
        name: str,
        sound: Samples,
        reading: "ReadingModel",
        second: "SecondModel",
        third: Callable[[], "ThirdModel"],
        tally: Tally,
    ) -> None:
        """third: it is large, and loaded only when a pass asks for it."""
        super().__init__(results, name, sound, None)
        self._name, self._samples, self._tally = name, sound, tally
        self._reading, self._second, self._third = reading, second, third

    def third(self, start: float, end: float) -> tuple[Numbers, float]:
        kept, (since, until) = self.of_third(start, end)
        now = self._third().hear(part(self._samples, since, until))
        same = kept.shape == now.shape and bool((kept == now).all())
        apart = float(abs(kept - now).max()) if kept.shape == now.shape else now.shape
        self._hold("the third model", "the same numbers", "the same numbers" if same else f"{apart} off", start, end)
        return kept, since

    def read(self, start: float, end: float, ways: int) -> str:
        kept = super().read(start, end, ways)
        now = self._reading.read(part(self._samples, start, end), ways)
        self._hold(f"the reading model, {ways} ways", kept, now, start, end)
        return kept

    def read_whole(self, start: float, end: float, ways: int) -> tuple[str, str]:
        kept = super().read_whole(start, end, ways)
        _, now = self._reading.read_whole(part(self._samples, start, end), ways)
        self._hold("the reading model, as a whole", kept[1], now, start, end)
        return kept

    def likely(
        self, start: float, end: float, texts: Sequence[str], after: str = "", backwards: bool = False
    ) -> list[float]:
        kept = super().likely(start, end, texts, after, backwards)
        sound = part(self._samples, start, end)
        now = self._reading.likely(sound[::-1].copy() if backwards else sound, texts, after)
        before, after_it = (" ".join(f"{one:.3f}" for one in likely) for likely in (kept, now))
        self._hold("the reading model, as a judge", before, after_it, start, end)
        return kept

    def read_by_second(self, start: float, end: float) -> str:
        now = self._second.read(part(self._samples, start, end))
        try:
            kept = super().read_by_second(start, end)
        except NotKept as e:
            self._tally.left_out("the second model", f"{self._name}: {e}")
            return now
        self._hold("the second model", kept, now, start, end)
        return kept

    def _hold(self, who: str, kept: str, now: str, start: float, end: float) -> None:
        self._tally.hold(who, kept, now, "", f"{self._name}, {start:.2f} to {end:.2f} s")


MADE_BY = MadeBy(engine=VERSION, build="any", models="any", mode="cpu")
"""Nothing is kept here of what the engine makes of the answers."""


class Listener(Engine):
    def __init__(self, models: Path, results: Path) -> None:
        super().__init__(models, MADE_BY, results)
        self.tally = Tally()

    def kept(self, results: Path, name: str, sound: Samples) -> Kept:
        models = self.models
        return Again(results, name, sound, models.reading, models.second, lambda: models.third, self.tally)


def main() -> int:
    args = argparse.ArgumentParser(prog="python -m tests.parity.heard_again")
    args.add_argument("reference", type=Path)
    args.add_argument("models", type=Path)
    args.add_argument("--only", action="append", required=True, metavar="NAME")
    a = args.parse_args()
    recordings = {recording.name: recording for recording in fast_set()}
    if unknown := set(a.only) - set(recordings):
        args.error(f"not in the fast set: {', '.join(sorted(unknown))}")
    listener = Listener(a.models, a.reference / "results")
    for name in a.only:
        print(name, flush=True)
        listener.listen(name, sound_of(recordings[name])[1])
    return listener.tally.answer()


if __name__ == "__main__":
    start_clean()
    sys.exit(main())
