"""The reading model: writes down the words of a stretch of sound.

A Whisper trained on recitation, small and quick. It hears words in long sung notes, in which the main model hears no
letters, but it knows the Quran by heart: it goes on with a verse that the reciter has left, and writes a usual phrase
where there is only noise. How sure it says it is does not tell the one from the other. So what it writes is taken only
where the words around it agree.
"""

from pathlib import Path

from faster_whisper import WhisperModel

from projectq_engine.listening.models import THREADS
from projectq_engine.listening.sound import Samples


class ReadingModel:
    def __init__(self, folder: Path) -> None:
        if not (folder / "tokenizer.json").exists():  # the library would take one from the network, or go without
            raise FileNotFoundError(f"{folder} has no tokenizer.json")
        self._model = WhisperModel(str(folder), device="cpu", compute_type="int8", cpu_threads=THREADS)

    def read(self, sound: Samples, ways: int) -> str:
        """ways: how many readings are followed at once, of which the most likely one is given."""
        parts, _ = self._model.transcribe(sound, language="ar", beam_size=ways, condition_on_previous_text=False)
        return " ".join(part.text for part in parts)
