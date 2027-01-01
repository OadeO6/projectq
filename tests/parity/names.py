"""What engine1-fork calls the steps and the finders of words, to compare both step by step."""

from collections.abc import Iterable, Sequence

from projectq_engine.listening.words import (
    CUT,
    EDGES,
    EXPECTED,
    FORMULAS,
    GAPS,
    IN_FORMULA,
    JOINS,
    LEAPS,
    LETTERS,
    LOST,
    MISSING,
    OPENING,
    QUOTED,
    READ,
    READERS,
    REPEATED,
    RETURNS,
    SEARCH,
    SKIPPED,
    STRAY,
    SUNG,
    UNITS,
    Word,
)

Traced = tuple[int, float, float, str]
"""The number of a word, when it begins and ends, and which step found it."""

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
    "outside_pauses": "clamp",
    "with_time_given_back": "GB",
    "without_unproven_fragments": "FR",
    "without_words_in_formulas": "F2",
    "with_quoted_verses": "Qv",
    "with_early_words_later": "J",
    "with_surahs_from_the_first_word": "Y",
    "with_missing_words": "L",
    "without_look_alikes": "alike",
    "without_what_was_never_said": "Z0",
    "with_repeats": "P",
    "without_more_that_was_never_said": "Z",
    "with_joins_read_again": "RA",
    "without_words_of_other_surahs": "foreign",
    "with_swallowed_words": "SW",
    "with_words_by_room": "Ls",
    "with_words_left_out": "skip",
    "with_words_only_read": "readers",
    "without_unheard_quotations": "QW",
    "with_formulas_in_verses": "FV",
    "without_words_in_words": "inside-word",
    "without_unannounced_surahs": "surah-open",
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
    QUOTED: "quote",
    EXPECTED: "alike",
    OPENING: "open",
    MISSING: "L",
    REPEATED: "rep",
    STRAY: "Z",
    JOINS: "RA",
    SKIPPED: "skip",
    READERS: "RD",
    IN_FORMULA: "FV",
}
"""And each finder of words."""


def may_be_rounded_to(time: float, rounded: float, digits: int) -> bool:
    """Up or down: engine1-fork has some times as numbers of numpy, whose `round` makes 217.30 of 217.295 and 50.4 of
    50.45. Python's makes 217.29 and 50.5."""
    return abs(time - rounded) <= 0.5 * 10.0**-digits + 1e-6


def traced(words: Iterable[Word]) -> list[Traced]:
    """The words after a step, in the order in which the reference keeps them. The times are not rounded as there
    (`may_be_rounded_to`)."""
    kept = [(w.number, round(w.start, 6), round(w.end, 6), FOUND_BY.get(w.by, w.by)) for w in words]
    return sorted(kept, key=lambda w: (w[0], round(w[1], 2), round(w[2], 2), w[3]))


def is_kept_as(ours: Traced, theirs: Traced) -> bool:
    """theirs: of the reference. Is it this word, each time rounded up or down?"""
    (number, start, end, by), (their_number, their_start, their_end, their_by) = ours, theirs
    near = may_be_rounded_to(start, their_start, 2) and may_be_rounded_to(end, their_end, 2)
    return number == their_number and by == their_by and near


def apart(theirs: Sequence[Traced], ours: Sequence[Traced]) -> tuple[list[Traced], list[Traced]] | None:
    """The words that only the reference has after a step, and those that only we have. None if they are the same."""
    if len(theirs) == len(ours) and all(map(is_kept_as, ours, theirs)):
        return None
    gone, came = [], list(ours)
    for word in theirs:
        same = next((other for other in came if is_kept_as(other, word)), None)
        if same is None:
            gone.append(word)
        else:
            came.remove(same)
    return gone, came
