"""Which passes there are, and in which order they run."""

from collections.abc import Callable, Sequence
from dataclasses import replace
from functools import partial

from projectq_engine.listening.failures import Failures
from projectq_engine.listening.passes.alone import with_joined_words_split, with_words_alone
from projectq_engine.listening.passes.by_room import with_words_by_room
from projectq_engine.listening.passes.cut import with_cut_words
from projectq_engine.listening.passes.doubles import without_doubles
from projectq_engine.listening.passes.edges import with_edges_complete
from projectq_engine.listening.passes.fast import without_words_too_fast
from projectq_engine.listening.passes.foreign import without_words_of_other_surahs
from projectq_engine.listening.passes.fragments import without_unproven_fragments, without_words_in_formulas
from projectq_engine.listening.passes.gaps import with_words_in_gaps
from projectq_engine.listening.passes.given_back import with_time_given_back
from projectq_engine.listening.passes.joins import with_joins_read_again
from projectq_engine.listening.passes.leaps import without_leaps
from projectq_engine.listening.passes.left_out import with_words_left_out
from projectq_engine.listening.passes.look_alikes import without_look_alikes
from projectq_engine.listening.passes.lost import with_lost_edges
from projectq_engine.listening.passes.never_said import (
    without_more_that_was_never_said,
    without_what_was_never_said,
)
from projectq_engine.listening.passes.one_sound import (
    with_formulas_in_verses,
    without_unannounced_surahs,
    without_words_in_words,
)
from projectq_engine.listening.passes.only_read import with_words_only_read
from projectq_engine.listening.passes.onward import with_missing_words
from projectq_engine.listening.passes.openings import with_openings, without_lone_fatiha
from projectq_engine.listening.passes.overlaps import without_overlaps
from projectq_engine.listening.passes.places import at_likely_places
from projectq_engine.listening.passes.quoted import with_quoted_verses
from projectq_engine.listening.passes.quotes import without_unheard_quotations
from projectq_engine.listening.passes.read import with_read_words
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.passes.repeats import with_repeats
from projectq_engine.listening.passes.returns import without_leaps_on
from projectq_engine.listening.passes.room import with_half_read_words
from projectq_engine.listening.passes.skips import with_words_passed_over
from projectq_engine.listening.passes.speech import without_speech
from projectq_engine.listening.passes.stubs import with_own_sound
from projectq_engine.listening.passes.sung import with_sung_words
from projectq_engine.listening.passes.surah_openings import with_surahs_from_the_first_word
from projectq_engine.listening.passes.swallowed import with_swallowed_words
from projectq_engine.listening.passes.too_early import with_early_words_later
from projectq_engine.listening.passes.units import with_whole_units
from projectq_engine.listening.words import Word

Pass = Callable[[list[Word], Recording], list[Word]]
"""It may change the words that it is given."""

FIRST: list[Pass] = [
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
    with_lost_edges,
    with_cut_words,
    # From here on words go, or change their places and times.
    without_words_too_fast,
    without_leaps_on,
    without_speech,
    without_doubles,
    with_own_sound,
    without_overlaps,
    at_likely_places,
]
"""They correct the first words, once for each round."""
LAST: list[Pass] = [
    with_time_given_back,
    # Before other passes complete or copy what stands there.
    without_unproven_fragments,
    without_words_in_formulas,
    # The passes after it complete what it finds.
    with_quoted_verses,
    with_early_words_later,
    with_surahs_from_the_first_word,
    with_missing_words,
    # Now that the runs of words are complete, what stands between two of them can be held against the text.
    without_look_alikes,
    # An example must have no word that was never said, and all that were.
    without_what_was_never_said,
    with_repeats,
]
"""They complete what the last round gave. If they ran before, sound that is not understood might look as if it was, and
there would be no second round."""

END: list[Pass] = [
    without_more_that_was_never_said,
    with_joins_read_again,
    without_words_of_other_surahs,
    # Now words are put in for the last time. First those that the sound holds, and then those that only the text and
    # the room for them speak for: no pass must take away the words beside them after that.
    with_swallowed_words,
    with_words_by_room,
    with_words_left_out,
    with_words_only_read,
    # A quotation is judged when all its words are there, and so are words that cannot stand where they are.
    without_unheard_quotations,
    with_formulas_in_verses,
    without_words_in_words,
    without_unannounced_surahs,
]
"""They get the words as they are held to the pauses."""

Watch = Callable[[str, Sequence[Word]], None]
"""Is shown the words after each step, with the name of its function. For a comparison with another engine."""


def corrected(
    passes: Sequence[Pass],
    words: list[Word],
    recording: Recording,
    failures: Failures,
    watch: Watch | None = None,
) -> list[Word]:
    def after(one: Pass, words: list[Word]) -> list[Word]:
        with recording.forgets_if_it_fails():
            return one(words, recording)

    for one in passes:
        before = [replace(word) for word in words]
        words = failures.unless_it_fails(one.__name__, before, partial(after, one, words))
        if watch:
            watch(one.__name__, words)
    return words
