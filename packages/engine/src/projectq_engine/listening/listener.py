"""`listen`, from what the models say to a Recognition."""

from functools import partial
from pathlib import Path

from projectq_contracts.recognition import MadeBy, Recognition

from projectq_engine.listening.captions.captioned import captioned
from projectq_engine.listening.captions.phrasing import Phrasing
from projectq_engine.listening.decoding.heard import Tables
from projectq_engine.listening.failures import Failures
from projectq_engine.listening.models.together import Asked
from projectq_engine.listening.passes.order import Watch
from projectq_engine.listening.recited import OnProgress, recited
from projectq_engine.listening.recognised import recognised
from projectq_engine.listening.sound import Samples
from projectq_engine.listening.writing import Writing, spelled
from projectq_engine.quran import Quran


class Listener:
    """What the engine knows of the Quran, read once, and the way from a sound to its captions."""

    def __init__(self, models: Path, made_by: MadeBy) -> None:
        """models: the folder, of which the tables are read here and not the models themselves (`models/loaded.py`)."""
        self._quran, self._made_by = Quran(models / "quran.txt"), made_by
        self.writing = Writing(self._quran, models / "main/vocab.json", models / "spelling.json")
        self._tables = Tables(self._quran, self.writing, spelled(self._quran, models / "read_as.json"))
        tables = (models / name for name in ("words.json", "bound.json", "cuts.npz"))
        self._phrasing = Phrasing(self._quran, *tables)

    def listen(
        self, sound: Samples, asked: Asked, on_progress: OnProgress, watch: Watch = lambda step, words: None
    ) -> Recognition:
        """asked: the models, or whoever answers for them. on_progress: is told the stages `acoustic`, `decode`,
        `passes` and `captions`, in this order. After the passes it may begin with `decode` again, for verses that only
        they have found."""
        on_progress("acoustic", 0.0)
        numbers = asked.main(partial(on_progress, "acoustic"))
        failures = Failures()
        passages, recording = recited(sound, numbers, asked, self._tables, failures, on_progress, watch)
        on_progress("captions", None)
        found = captioned(passages, recording, self._phrasing, failures)
        return recognised(found, recording.length, self._quran, self._made_by)
