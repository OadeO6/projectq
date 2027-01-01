"""Is there a new attack between two words, where no pause can be seen?

In a recording that was compressed, a vowel that dies away and is taken up again never becomes silent. But the level
dips, and the next word begins sharply in the high notes.
"""

import numpy as np
from numpy.typing import NDArray
from scipy import signal

from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.sound import RATE, Samples
from projectq_engine.listening.sound.measured import STEP
from projectq_engine.listening.words import Word

_GAP, _DIP, _RISE = 0.55, 5.0, 14.0
"""Seconds between the words, decibels of the dip below both sides, and of the rise."""
_PARTICLE = 3
"""Letters. So short a word (`and`, `in`, `from`) never ends a caption."""
_WINDOW, _HOP, _HIGH = 512, 160, (2000, 5000)
"""Samples of one frame and to the next, and the notes that are measured, in hertz."""
_SIXTY_MS = 6


def attacks_again(word: Word, after: Word, recording: Recording) -> bool:
    if after.start - word.end < _GAP or any(recording.quran.is_formula(one.number) for one in (word, after)):
        return False
    if len(recording.writing.letters(word.number)) <= _PARTICLE:
        return False
    # Rounded as in engine1-fork, so 13.95 dB are enough.
    return round(_rise(after, recording.sound), 1) >= _RISE and round(_dip(word, after, recording), 1) >= _DIP


def _rise(word: Word, sound: Samples) -> float:
    """The most that the high notes rise in 60 ms, about when the word begins."""
    count, begins = (len(sound) - _WINDOW) // _HOP + 1, int(word.start / STEP)
    first, last = max(0, begins - 60), min(count, begins + 12)
    if last - first < 20:
        return 0.0
    start = max(first, begins - 15)
    level = _high_level(sound, start, last)
    return max((float(b - a) for a, b in zip(level, level[_SIXTY_MS:], strict=False)), default=0.0)


def _high_level(sound: Samples, first: int, end: int) -> NDArray[np.float32]:
    """Decibels, of these frames of 10 ms."""
    part = sound[first * _HOP : (end - 1) * _HOP + _WINDOW]
    notes, _, power = signal.spectrogram(part, RATE, nperseg=_WINDOW, noverlap=_WINDOW - _HOP, mode="psd")
    high = (notes >= _HIGH[0]) & (notes <= _HIGH[1])
    level: NDArray[np.float32] = 10 * np.log10(power[high].sum(0) + 1e-12)
    return level


def _dip(word: Word, after: Word, recording: Recording) -> float:
    """Decibels from the lowest point between the words up to the less loud of the peaks on both sides."""
    level = recording.flow.level
    first = int(max(0, word.end - 0.35) / STEP)
    end = int(min(len(level) * STEP, after.start + 0.12) / STEP)
    if end - first < 8:
        return 0.0
    at = first + int(np.argmin(level[first:end]))
    lowest = float(level[at])
    before = float(level[max(0, at - 60) : max(1, at - 3)].max()) if at > 3 else lowest
    behind = float(level[at + 3 : at + 40].max()) if at + 3 < len(level) else lowest
    return min(before, behind) - lowest
