"""Which passes there are, and in which order they run."""

from collections.abc import Callable, Sequence
from dataclasses import replace
from functools import partial

from projectq_engine.listening.failures import Failures
from projectq_engine.listening.passes.alone import with_joined_words_split, with_words_alone
from projectq_engine.listening.passes.edges import with_edges_complete
from projectq_engine.listening.passes.gaps import with_words_in_gaps
from projectq_engine.listening.passes.leaps import without_leaps
from projectq_engine.listening.passes.openings import with_openings, without_lone_fatiha
from projectq_engine.listening.passes.read import with_read_words
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.passes.room import with_half_read_words
from projectq_engine.listening.passes.skips import with_words_passed_over
from projectq_engine.listening.passes.sung import with_sung_words
from projectq_engine.listening.passes.units import with_whole_units
from projectq_engine.listening.words import Word

Pass = Callable[[list[Word], Recording], list[Word]]
"""It may change the words that it is given."""

PASSES: list[Pass] = [
    without_leaps,
    # Words that are not there yet: first those that the main model hears, then those that others read.
    with_words_in_gaps,
    with_read_words,
    with_whole_units,
    with_joined_words_split,
    with_words_alone,
    with_half_read_words,
    with_sung_words,
    # Before the letters that open a surah are looked for, because it hides them.
    without_lone_fatiha,
    with_edges_complete,
    with_openings,
    # Now only what no pass has heard.
    with_words_passed_over,
]

Watch = Callable[[str, Sequence[Word]], None]
"""Is shown the words after each step, with the name of its function. For a comparison with another engine."""


def corrected(words: list[Word], recording: Recording, failures: Failures, watch: Watch | None = None) -> list[Word]:
    for one in PASSES:
        before = [replace(word) for word in words]
        words = failures.unless_it_fails(one.__name__, before, partial(one, words, recording))
        if watch:
            watch(one.__name__, words)
    return words
