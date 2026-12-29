"""The second half of `listen`: from the main model's numbers to the words, so far without the last passes, the captions
and the notes."""

import hashlib
import zlib

import numpy as np

from projectq_engine.listening.decoding.first import first_words
from projectq_engine.listening.decoding.heard import Heard, Tables
from projectq_engine.listening.failures import Failures
from projectq_engine.listening.models import Numbers
from projectq_engine.listening.models.together import Asked
from projectq_engine.listening.passes.order import Watch, corrected
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.sound import Samples
from projectq_engine.listening.sound.flow import Flow
from projectq_engine.listening.sound.measured import measured
from projectq_engine.listening.words import Word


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
    heard = Heard(tables, numbers, Flow(measured(sound)))
    words = first_words(sound, heard, asked, tables, failures)
    if watch:
        watch(first_words.__name__, words)
    return corrected(words, Recording(tables, heard, asked, words, seed_of(sound)), failures, watch)
