"""The second half of `listen`: from the main model's numbers to the words."""

import hashlib
import zlib
from collections.abc import Callable, Sequence
from functools import partial

import numpy as np

from projectq_engine.listening.decoding.first import First, FirstWords
from projectq_engine.listening.decoding.heard import Heard, Tables
from projectq_engine.listening.decoding.times import outside_pauses
from projectq_engine.listening.failures import Failures
from projectq_engine.listening.models import Numbers
from projectq_engine.listening.models.together import Asked
from projectq_engine.listening.named import named
from projectq_engine.listening.passes.one_sound import with_basmala_as_verse
from projectq_engine.listening.passes.order import END, FIRST, LAST, Watch, corrected
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.passes.rescued import with_rescued_passages
from projectq_engine.listening.passes.stubs import without_lone_stubs
from projectq_engine.listening.sound import Samples
from projectq_engine.listening.sound.flow import Flow
from projectq_engine.listening.sound.measured import measured
from projectq_engine.listening.words import Passage, Word, as_passages, in_time

FIRST_WORDS = "first_words"
"""The step before the passes of a round."""
_STEPS = len(FIRST) + len(LAST) + len(END) + 2
"""After the first words. Twice the words are held to the pauses."""

OnProgress = Callable[[str, float | None], None]
"""Is told which stage begins, and how much of it is done, from 0 to 1, where that is known."""


def seed_of(sound: Samples) -> int:
    """As engine1-fork, which knows a sound by this name."""
    name = hashlib.sha1(np.ascontiguousarray(sound).tobytes(), usedforsecurity=False).hexdigest()[:32]
    return zlib.crc32(name.encode())


def recited(
    sound: Samples,
    numbers: Numbers,
    asked: Asked,
    tables: Tables,
    failures: Failures,
    on_progress: OnProgress = lambda stage, part: None,
    watch: Watch = lambda step, words: None,
) -> tuple[list[Passage], Recording]:
    """The passages, and what was learned of the recording, for the captions (`captions/captioned.py`). numbers: what
    the main model hears in the sound. on_progress: `decode_repair` begins, without a part while the first words are
    looked for, and is so far with each pass. Of a second round both are told anew."""
    done = 0

    def after(step: str, words: Sequence[Word]) -> None:
        nonlocal done
        done = 0 if step == FIRST_WORDS else done + 1
        on_progress("decode_repair", done / _STEPS)
        watch(step, words)

    on_progress("decode_repair", None)
    heard = Heard(tables, sound, numbers, Flow(measured(sound)))
    first_words = FirstWords(heard, asked, tables, failures)

    first = first_words.found()
    recording = Recording(tables, heard, asked, first.words, seed_of(sound), first.of_one, first.is_hard)
    words, passages = _round(first, recording, failures, after)
    more = named(passages, recording)
    if not more <= first.verses:
        on_progress("decode_repair", None)
        first = first_words.found(more)
        recording = recording.after(first)
        words, _ = _round(first, recording, failures, after)

    words = corrected(LAST, words, recording, failures, after)
    words = corrected(END, _held_to_pauses(words, recording, after), recording, failures, after)
    return passages_of(words, recording, failures), recording


def passages_of(words: list[Word], recording: Recording, failures: Failures) -> list[Passage]:
    """What is shown of the words when all passes have run."""
    passages = without_lone_stubs(as_passages(in_time(words), recording.quran), recording)
    passages = with_basmala_as_verse(passages, recording)
    return failures.unless_it_fails("rescued passages", passages, partial(with_rescued_passages, passages, recording))


def _round(first: First, recording: Recording, failures: Failures, watch: Watch) -> tuple[list[Word], list[Passage]]:
    """The words as the passes leave them, and the passages that would be shown of them."""
    watch(FIRST_WORDS, first.words)
    words = corrected(FIRST, first.words, recording, failures, watch)
    shown = _held_to_pauses(words, recording, watch)
    return words, without_lone_stubs(as_passages(shown, recording.quran), recording)


def _held_to_pauses(words: list[Word], recording: Recording, watch: Watch) -> list[Word]:
    held = outside_pauses(words, recording.flow, recording.quran)
    watch(outside_pauses.__name__, held)
    return held
