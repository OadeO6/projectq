"""The passages that the letters of the whole recording show, whatever the search found."""

from collections.abc import Sequence
from dataclasses import replace

from projectq_engine.listening.decoding.retrieval import Found, consonants
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.writing import Written

AROUND = 12
"""Rows on both sides of a passage that its words are looked for in."""
_LARGEST = 60_000_000
"""Rows times states of an alignment: about four and a half minutes in one piece."""
_FEWEST = 4
_HALVED = 12
"""Times, at most."""


def retrieved(text: Sequence[Written], rows: int, recording: Recording) -> list[Found]:
    """No passage is larger than an alignment can be: else the text is cut in two at its longest pause. rows: of the
    recording."""
    return _in_part(text, 0, len(text), rows, recording, 0)


def size_of(passage: Found, text: Sequence[Written], rows: int, recording: Recording) -> int:
    """Of the alignment of its words with the sound."""
    first = max(0, text[passage.first_written].first - AROUND)
    end = min(rows, text[passage.last_written].end + AROUND)
    symbols = sum(len(recording.writing.written(n)) + 1 for n in range(passage.first, passage.last + 1))
    return max(0, end - first) * (2 * symbols + 1)


def may_be_laid(passage: Found, text: Sequence[Written], recording: Recording) -> bool:
    """One without a longer pause may be too large even so."""
    return size_of(passage, text, len(recording.numbers), recording) <= _LARGEST


def _in_part(
    text: Sequence[Written], first: int, end: int, rows: int, recording: Recording, halved: int
) -> list[Found]:
    retrieval = recording.candidates.retrieval
    part = consonants(text[first:end])
    found = [
        replace(passage, first_written=passage.first_written + first, last_written=passage.last_written + first)
        for passage in retrieval.passages(part, retrieval.formulas(part.letters))
    ]
    fits = all(p.formula or size_of(p, text, rows, recording) <= _LARGEST for p in found)
    if fits or halved >= _HALVED or end - first < _FEWEST:
        return found
    among = range(max(first + (end - first) // 4, first + 1), max(first + 3 * (end - first) // 4, first + 2))
    cut = max(among, key=lambda n: text[n].first - text[n - 1].end)
    return [
        *_in_part(text, first, cut, rows, recording, halved + 1),
        *_in_part(text, cut, end, rows, recording, halved + 1),
    ]
