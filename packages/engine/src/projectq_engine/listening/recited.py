"""The second half of `listen`: from the main model's numbers to the words, so far without the last passes, the captions
and the notes."""

import hashlib
import zlib

import numpy as np

from projectq_engine.listening.decoding.first import First, FirstWords
from projectq_engine.listening.decoding.heard import Heard, Tables
from projectq_engine.listening.decoding.times import outside_pauses
from projectq_engine.listening.failures import Failures
from projectq_engine.listening.models import Numbers
from projectq_engine.listening.models.together import Asked
from projectq_engine.listening.named import named
from projectq_engine.listening.passes.order import FIRST, LAST, Watch, corrected
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.passes.stubs import without_lone_stubs
from projectq_engine.listening.sound import Samples
from projectq_engine.listening.sound.flow import Flow
from projectq_engine.listening.sound.measured import measured
from projectq_engine.listening.words import Passage, Word, as_passages

FIRST_WORDS = "first_words"
"""The step before the passes of a round."""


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
    watch: Watch | None = None,
) -> list[Word]:
    """numbers: what the main model hears in the sound."""
    heard = Heard(tables, sound, numbers, Flow(measured(sound)))
    first_words = FirstWords(heard, asked, tables, failures)

    first = first_words.found()
    recording = Recording(tables, heard, asked, first.words, seed_of(sound), first.of_one, first.is_hard)
    words, passages = _round(first, recording, failures, watch)
    more = named(passages, recording)
    if not more <= first.verses:
        first = first_words.found(more)
        recording = recording.after(first)
        words, _ = _round(first, recording, failures, watch)
    return corrected(LAST, words, recording, failures, watch)


def _round(
    first: First, recording: Recording, failures: Failures, watch: Watch | None
) -> tuple[list[Word], list[Passage]]:
    """The words as the passes leave them, and the passages that would be shown of them."""
    if watch:
        watch(FIRST_WORDS, first.words)
    words = corrected(FIRST, first.words, recording, failures, watch)
    shown = outside_pauses(words, recording.flow, recording.quran)
    if watch:
        watch(outside_pauses.__name__, shown)
    return words, without_lone_stubs(as_passages(shown, recording.quran), recording)
