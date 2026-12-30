"""What somebody should know who shows these captions: what is missing, what was only inferred, what is quoted."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import pairwise

from projectq_engine.listening.captions.times import Shown
from projectq_engine.listening.passes.recording import UNIT_PAUSE, Recording
from projectq_engine.listening.quotations import quotations
from projectq_engine.listening.sound.flow import left_over, seconds_of
from projectq_engine.listening.sound.measured import STEP
from projectq_engine.listening.words import Passage, Timed, Word

_MUCH_SOUND, _RECORDING, _HARDLY_ANY = 10.0, 2.0, 1.0
"""Seconds of sound in which a recitation is expected, of a recording that should have some, and of sound that is none.
"""
_UNEXPLAINED, _MOSTLY = 20.0, 0.5
"""Seconds of sound without a caption, and the part of all sound, from which on it is told."""
_LONG = 8.0
"""Seconds without a caption in one stretch. With a lower limit one gap in four would be told."""

_LEAPT = range(1, 41)
"""Words of one surah between two captions that count as missing. More are a leap."""
_OWN_TAIL = 0.25
"""Seconds after a word that are its own."""
_SECONDS_OF_WORD, _AT_EDGE = 0.3, 0.25
"""Of sound for each missing word, between two captions and at the edge of a verse: if there is so much, it was probably
recited."""
_NO_ROOM = 0.4
"""Seconds between two captions in which nobody leaps: words between them were recited."""
_NEAR = 30.0
"""Seconds in which other captions may show the missing words: the reciter stepped back."""
_BESIDE_EDGE = 1.5
_FOLLOWS = 0.05
_MOST_NAMED = 20

_SAME, _TOGETHER = 0.3, 1.5
"""Seconds by which a word may have moved since it was put in, and between two that get one note."""


@dataclass(frozen=True)
class Told:
    """A note (docs/recognition-format.md)."""

    code: str
    start: float | None = None
    end: float | None = None
    voiced: float | None = None
    """Seconds of sound there."""
    words: tuple[int, ...] = ()
    probably_recited: bool | None = None


def of_sound(captions: Sequence[Shown], recording: Recording) -> tuple[float, float, list[Told]]:
    """The seconds of sound, those of them that no caption explains, and what is to be said of that."""
    sound, near = recording.flow.explained((c.words[0].start, c.words[-1].end) for c in captions)
    seconds, unexplained = float(sound.sum()) * STEP, float((sound & ~near).sum()) * STEP
    code = ""
    if not captions and seconds >= _MUCH_SOUND:
        code = "no_recitation_found"
    elif not captions and recording.length >= _RECORDING and seconds < _HARDLY_ANY:
        code = "no_sound"
    elif captions and unexplained >= max(_UNEXPLAINED, _MOSTLY * seconds):
        code = "mostly_unexplained"
    return seconds, unexplained, [Told(code)] if code else []


def of_missing(captions: Sequence[Shown], recording: Recording) -> list[Told]:
    return _Missing(captions, recording).all()


class _Missing:
    """A reciter leaves no words out of a verse. Where some are missing, the engine lost them, or he leapt."""

    def __init__(self, captions: Sequence[Shown], recording: Recording) -> None:
        self._recording, self._quran, self._captions = recording, recording.quran, captions
        self._verses = [c for c in captions if not recording.quran.is_formula(c.words[0].number)]
        self._shown = [word for caption in self._verses for word in caption.words]

    def all(self) -> list[Told]:
        between = [self._between(before, after) for before, after in pairwise(self._verses)]
        at_edges = [told for n in range(len(self._verses)) for told in (self._before(n), self._behind(n))]
        return [told for told in (*between, *at_edges) if told] + self._long_stretches()

    def _between(self, one: Shown, other: Shown) -> Told | None:
        before, after = one.words[-1], other.words[0]
        missing = range(before.number + 1, after.number)
        if (
            len(missing) not in _LEAPT
            or not self._quran.same_surah(before.number, after.number)
            or after.start < one.words[0].start
        ):
            return None
        voiced = self._recording.sound_in(before.end + _OWN_TAIL, after.start)
        start, end = min(before.end, after.start), max(before.end, after.start)
        if voiced < _SECONDS_OF_WORD * len(missing) and self._are_shown(missing, start, end):
            return None
        recited = voiced >= _SECONDS_OF_WORD * len(missing) or after.start - before.end < _NO_ROOM
        return _missing("words_missing", missing, start, end, voiced, recited)

    def _before(self, n: int) -> Told | None:
        """The caption begins inside its verse, and right before it there is sound without a caption."""
        first = self._verses[n].words[0]
        before = self._verses[n - 1].words[-1] if n else None
        missing = range(self._quran.start[self._quran.verse(first.number)], first.number)
        if not missing or (before and before.number == first.number - 1 and before.end <= first.start + _FOLLOWS):
            return None
        start = max(before.end if before else 0.0, first.start - _BESIDE_EDGE)
        return self._at_edge("verse_open_start", n, missing, (start, first.start), start, first.start)

    def _behind(self, n: int) -> Told | None:
        """And the same where it stops."""
        last = self._verses[n].words[-1]
        after = self._verses[n + 1].words[0] if n + 1 < len(self._verses) else None
        missing = range(last.number + 1, self._quran.numbers(self._quran.verse(last.number)).stop)
        if not missing or (after and after.number == last.number + 1 and after.start >= last.end - _FOLLOWS):
            return None
        end = min(after.start if after else last.end + _BESIDE_EDGE, last.end + _BESIDE_EDGE)
        return self._at_edge("verse_open_end", n, missing, (last.end + _OWN_TAIL, end), last.end, end)

    def _at_edge(
        self, code: str, n: int, missing: range, beside: tuple[float, float], start: float, end: float
    ) -> Told | None:
        """beside: the seconds in which sound counts."""
        taken = [(caption.start, caption.end) for caption in self._captions]
        voiced = seconds_of(left_over(self._recording.flow.units(UNIT_PAUSE), taken, beside, 0.0))
        time = end if code == "verse_open_start" else start
        if voiced < _AT_EDGE or self._are_shown(missing, time, time) or self._are_shown_beside(missing, n):
            return None
        return _missing(code, missing, start, end, voiced, voiced >= _AT_EDGE * len(missing))

    def _are_shown(self, missing: Iterable[int], start: float, end: float) -> bool:
        """Around this time."""
        near = {word.number for word in self._shown if start - _NEAR <= word.start <= end + _NEAR}
        return near.issuperset(missing)

    def _are_shown_beside(self, missing: range, n: int) -> bool:
        """In the captions that go through the same verse without another one between them. A long verse takes more time
        than `_NEAR`."""
        verse = self._quran.numbers(self._quran.verse(missing[0]))
        numbers = [{word.number for word in caption.words} for caption in self._verses]
        found = set(numbers[n])
        for step in (-1, 1):
            at = n + step
            while 0 <= at < len(numbers) and not numbers[at].isdisjoint(verse):
                found |= numbers[at]
                at += step
        return found.issuperset(missing)

    def _long_stretches(self) -> list[Told]:
        """Much sound without a caption. It is not said that words are missing: somebody may have spoken."""
        times = sorted((caption.words[0].start, caption.words[-1].end) for caption in self._captions)
        if not times:
            return []
        edges = [
            (0.0, times[0][0]),
            *((a[1], b[0]) for a, b in pairwise(times)),
            (times[-1][1], self._recording.length),
        ]
        found = []
        for start, end in edges:
            voiced = self._recording.sound_in(start + _OWN_TAIL, end) if end - start >= _LONG else 0.0
            if voiced >= _LONG:
                found.append(Told("sound_not_captioned", start, end, voiced))
        return found


def _missing(code: str, words: range, start: float, end: float, voiced: float, recited: bool) -> Told:
    return Told(code, start, end, voiced, tuple(words[:_MOST_NAMED]), recited)


def of_words(code: str, noted: Iterable[Timed], captions: Sequence[Shown], quran_count: int) -> list[Told]:
    """The runs of the noted words that are still shown. quran_count: from this number on words are of a formula."""
    noted = list(noted)
    kept = {
        (word.start, word.number, word.end)
        for caption in captions
        for word in caption.words
        if word.number < quran_count
        and any(
            number == word.number and abs(word.start - start) <= _SAME and abs(word.end - end) <= _SAME
            for number, start, end in noted
        )
    }
    runs: list[list[Word]] = []
    for start, number, end in sorted(kept):
        last = runs[-1][-1] if runs else None
        if last and number == last.number + 1 and start - last.end <= _TOGETHER:
            runs[-1].append(Word(number, start, end))
        else:
            runs.append([Word(number, start, end)])
    return [
        Told(code, run[0].start, run[-1].end, words=tuple(word.number for word in run[:_MOST_NAMED])) for run in runs
    ]


def quoted(captions: Sequence[Shown], recording: Recording) -> list[list[Shown]]:
    """The captions of each quotation in a talk or a prayer."""
    verses = [caption for caption in captions if not recording.quran.is_formula(caption.words[0].number)]
    verses.sort(key=lambda caption: caption.words[0].start)
    explained = [(caption.words[0].start, caption.words[-1].end) for caption in captions]
    groups = quotations(
        [Passage(caption.words) for caption in verses],
        sorted(explained),
        recording.flow.units(UNIT_PAUSE),
        recording.length,
        recording.quran,
    )
    return [[verses[n] for n in group] for group in groups]
