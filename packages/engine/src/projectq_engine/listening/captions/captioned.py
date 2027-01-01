"""All that `listen` says of a recording, still with the engine's own numbers of the words."""

from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np

from projectq_engine.listening.captions import notes
from projectq_engine.listening.captions.between import Placed, between
from projectq_engine.listening.captions.cuts import cuts
from projectq_engine.listening.captions.doubts import Doubts
from projectq_engine.listening.captions.edges import as_shown, with_heard_edges
from projectq_engine.listening.captions.notes import Told
from projectq_engine.listening.captions.phrasing import Phrasing
from projectq_engine.listening.captions.times import Shown, shown
from projectq_engine.listening.decoding.labels import place_verses
from projectq_engine.listening.failures import Failures
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.words import Passage, Word


@dataclass(frozen=True)
class Caption:
    words: list[Word]
    start: float
    end: float
    """Seconds, as those of the words: to a hundredth."""
    doubts: list[str]
    quoted: bool


@dataclass(frozen=True)
class Captioned:
    captions: list[Caption]
    breaks: list[float]
    """After each word but the last of all: how likely a caption ends there (`cuts`)."""
    sound: float
    unexplained: float
    """Seconds of sound, and those of them that no caption explains."""
    notes: list[Told]


def captioned(passages: Sequence[Passage], recording: Recording, phrasing: Phrasing, failures: Failures) -> Captioned:
    """failures: what failed until the passages were there."""
    placed = [Placed(replace(word), n) for n, passage in enumerate(passages) for word in passage.words]
    placed.sort(key=lambda one: one.word.start)
    words = [one.word for one in placed]
    place_verses(words, recording.quran)

    likely = np.zeros(0)
    if len(words) > 1:
        likely = phrasing.trees.likely(between(placed, recording.flow, recording.quran, phrasing.punctuation))
    places, breaks = cuts(placed, likely, recording, phrasing.is_bound, phrasing.has_english)

    on_screen = shown(with_heard_edges(words, recording), places, recording)
    doubts = Doubts(recording)
    doubted = [doubts.about(one.words) for one in on_screen]
    seen = [
        Shown(as_shown(one.words, one.end), round(float(one.start), 2), round(float(one.end), 2)) for one in on_screen
    ]

    sound, unexplained, told = notes.of_sound(seen, recording)
    told += notes.of_missing(seen, recording)
    count = recording.quran.count
    told += notes.of_words("words_inferred", recording.inferred, seen, count)
    told += notes.of_words("words_skipped", recording.left_out, seen, count)
    quotations = notes.quoted(seen, recording)
    told += [Told("quoted_in_speech", group[0].words[0].start, group[-1].words[-1].end) for group in quotations]
    quoted = {one for group in quotations for one in group}
    if failures.of:
        told.append(Told("correction_failed"))
    return Captioned(
        [Caption(one.words, one.start, one.end, why, one in quoted) for one, why in zip(seen, doubted, strict=True)],
        breaks,
        sound,
        unexplained,
        told,
    )
