"""The reading model as a judge: how likely does it find given words in a stretch of sound, beside words that are known
to be in it? Of the short piece that a lost word leaves it writes something else, but it can still compare."""

from collections.abc import Sequence

from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.sound.flow import Interval
from projectq_engine.listening.words import Word

FILLER = "وَالْمُؤْمِنِينَ"
"""What it writes where nobody speaks."""


def room_after(known: Sequence[Word], end: float) -> Interval:
    """From these words on."""
    return max(0.0, known[0].start - 0.2), end


def room_before(start: float, known: Sequence[Word], recording: Recording) -> Interval:
    """Up to the end of these words."""
    return max(0.0, start), min(recording.length, known[-1].end + 0.1)


def after(
    known: Sequence[Word], end: float, texts: Sequence[str], recording: Recording, backwards: bool = False
) -> list[float]:
    """Of each text, right after these words."""
    return recording.asked.likely(
        *room_after(known, end), texts, recording.read_as(word.number for word in known), backwards
    )


def before(
    start: float, known: Sequence[Word], texts: Sequence[str], recording: Recording, backwards: bool = False
) -> list[float]:
    """Of each text, right before these words."""
    then = recording.read_as(word.number for word in known)
    both = [then, *(f"{text} {then}" for text in texts)]
    alone, *found = recording.asked.likely(*room_before(start, known, recording), both, "", backwards)
    return [likely - alone for likely in found]
