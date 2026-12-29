"""What engine1-fork calls the steps and the finders of words, to compare both step by step."""

from collections.abc import Iterable

from projectq_engine.listening.words import (
    CUT,
    EDGES,
    FORMULAS,
    GAPS,
    LEAPS,
    LETTERS,
    LOST,
    READ,
    RETURNS,
    SEARCH,
    SUNG,
    UNITS,
    Word,
)

Traced = tuple[int, float, float, str]
"""The number of a word, when it begins and ends, and what found it."""

STEPS = {
    "first_words": "decode",
    "without_leaps": "D",
    "with_words_in_gaps": "B",
    "with_read_words": "W",
    "with_whole_units": "U",
    "with_joined_words_split": "S",
    "with_words_alone": "O",
    "with_half_read_words": "R",
    "with_sung_words": "G",
    "without_lone_fatiha": "LF",
    "with_edges_complete": "E",
    "with_openings": "C",
    "with_words_passed_over": "K",
    "with_lost_edges": "H",
    "with_cut_words": "X",
    "without_words_too_fast": "Q",
    "without_leaps_on": "V",
    "without_speech": "F",
    "without_doubles": "M",
    "with_own_sound": "T",
    "without_overlaps": "N",
    "at_likely_places": "NP",
}
"""What engine1-fork calls each step."""
FOUND_BY = {
    SEARCH: "q",
    LEAPS: "D",
    GAPS: "B",
    READ: "W",
    UNITS: "U",
    SUNG: "G",
    EDGES: "E",
    LETTERS: "C1",
    FORMULAS: "C",
    LOST: "H",
    CUT: "X",
    RETURNS: "V",
}
"""And each finder of words."""


def traced(words: Iterable[Word]) -> list[Traced]:
    """As the reference keeps the words after a step."""
    return sorted((w.number, round(w.start, 2), round(w.end, 2), FOUND_BY.get(w.by, w.by)) for w in words)
