"""Which captions may be wrong, by what speaks for them.

The limits mark 64 in 100 of the wrong captions of recordings that the engine was not made on, and 1 in 100 of the right
ones.
"""

from collections.abc import Sequence

import numpy as np

from projectq_engine.listening.models import Numbers
from projectq_engine.listening.passes.openings import is_letters
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.words import Word

_WEAK = 2.0
"""Standard deviations by which the letters fit their sound better than other letters of the Quran."""
_AROUND = 0.1
"""Seconds on both sides of the caption that are looked at too."""
_SHORT = 0.8
"""Seconds. The search leaves so short a piece of a phrase that stands in several places."""
_FASTEST = 10.0
"""Letters in a second. Nobody recites faster."""


class Doubts:
    def __init__(self, recording: Recording) -> None:
        self._recording = recording
        # Rounded here and below as in engine1-fork, where the limits were found.
        self._numbers: Numbers = recording.beside_formulas.astype(np.float16).astype(np.float32)

    def about(self, words: Sequence[Word]) -> list[str]:
        """The caption with these words."""
        quran, writing = self._recording.quran, self._recording.writing
        numbers = [word.number for word in words]
        if quran.is_formula(numbers[0]):
            return []
        start, end, letters = words[0].start, words[-1].end, writing.letters_of(numbers)
        said_by_name = any(is_letters(number, quran) for number in numbers)
        fits = self._recording.spots.between(self._numbers, start - _AROUND, end + _AROUND, letters).stands_out
        found = []
        if not said_by_name and round(fits, 2) < _WEAK:
            found.append("weak_sound")
        if round(end - start, 2) < _SHORT and self._stand_elsewhere(numbers):
            found.append("short_lookalike")
        if not said_by_name and round(len(letters) / max(0.2, end - start), 2) > _FASTEST:
            found.append("too_fast")
        return found

    def _stand_elsewhere(self, numbers: Sequence[int]) -> bool:
        """Letter for letter."""
        same = self._recording.writing.same_letters
        return any(
            first != numbers[0] and all(same(first + n, number) for n, number in enumerate(numbers))
            for first in range(self._recording.quran.count - len(numbers) + 1)
        )
