"""Finds words that are said again by their sound.

A reciter says a verse or a clause twice, and in echo or noise the models hear the second time nothing, or something
else. But it sounds like the first time (`sound/likeness`). So what was found elsewhere in the recording is an example:
where nothing explains the sound, or a word is held over too much of it, the examples are laid along it.

The limits were measured on 532 repetitions: a true one is unlike its example by 0.02 to 0.14 (median, clean and with
talk behind it), and by 0.2 at most in 95 of 100. Other words of the same reciter have 0.36, and 0.19 at least.
"""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace

from projectq_engine.listening.decoding.times import longest_held
from projectq_engine.listening.passes.recording import UNIT_PAUSE, Recording
from projectq_engine.listening.sound import RATE
from projectq_engine.listening.sound.flow import Interval, seconds_of, together
from projectq_engine.listening.sound.likeness import FRAME, Same
from projectq_engine.listening.words import REPEATED, Word, in_time

Example = list[Word]


@dataclass(frozen=True)
class _Bar:
    unlike: float
    slowest: float
    fastest: float
    """How much longer or shorter than its example a repetition is."""
    stands_out: float
    """Standard deviations by which it is more like the example than other sound of the recording."""


_BARS = [(2.5, _Bar(0.15, 0.8, 1.25, 8.0)), (5.0, _Bar(0.20, 0.7, 1.45, 5.0)), (math.inf, _Bar(0.24, 0.6, 1.7, 4.0))]
"""By the seconds of the example: a short one is like many a sound. (A held vowel was once taken for the Fatiha, at
0.277, and a rhyming end of a verse for another one, at 0.23.)"""
_LEAST_DEVIATION, _OF_CHANCE = 0.03, 0.5
"""And it is at least so much more like it than what chance gives."""

# No reason is known for the numbers from here on, unless one is given.

_ROUNDS = 6
_CHAIN, _PHRASE = 1.0, 0.3
"""Seconds between words that are one chain, and at which a chain may be cut into examples."""
_SHORTEST, _LONGEST, _FEWEST = 1.2, 45.0, 2
_TRIED, _OF_ONE_TEXT, _BEST = 60, 2, 6
"""Examples for a stretch, those nearest to it; of those with the same words; and those that are held against chance."""
_MOST_AT_ONCE, _MOST_IN_ALL, _USUAL_LENGTH = 8e6, 3e8, 600.0
"""Pairs of frames: in one comparison, and in a recording of this many seconds. A longer one may have more."""

_UNEXPLAINED, _GAP, _TOO_LONG = 0.3, 0.8, 1.0
"""Seconds without a word that are looked at, between two words that follow each other, and by which a word is too long.
"""
_ONE_STRETCH, _MERGED, _LEAST = 0.4, 1.0, 1.0


def with_repeats(words: list[Word], recording: Recording) -> list[Word]:
    return _Repeats(recording).found(words)


class _Repeats:
    def __init__(self, recording: Recording) -> None:
        self._recording, self._length = recording, len(recording.sound) / RATE
        self._pairs = 0.0
        self._heard: dict[tuple[int, float, float], bool] = {}

    def found(self, words: list[Word]) -> list[Word]:
        broken_off: list[Example] = []
        for _ in range(_ROUNDS):
            suspected = self._suspected(words)
            examples = self._examples(words)
            if not examples or (not suspected and len(examples) < 2):
                break
            suspected += self._said_differently(words, examples)
            chains = self._chains(words)
            changed: list[Interval] = []
            for stretch in sorted(_stretches(suspected), key=lambda one: one[0] - one[1]):
                # What was changed in this round is looked at again in the next one.
                if any(stretch[1] > since and stretch[0] < until for since, until in changed):
                    continue
                for example, same in self._best(stretch, examples, chains):
                    more = self._laid(example, same, words, broken_off)
                    if more:
                        words = more
                        changed.append((same.start - 1.0, same.end + 1.0))
                        break
            if not changed:
                break
        return self._with_held_ends(words, broken_off)

    # Where something may be said again

    def _suspected(self, words: Sequence[Word]) -> list[Interval]:
        recording = self._recording
        taken = [(word.start, word.end) for word in words]
        found = together(recording.free(taken, 0.0, self._length, _UNEXPLAINED), _ONE_STRETCH)
        recited = in_time(recording.recited(words))
        found += [
            (word.start, word.end)
            for word in recited
            if word.length > longest_held(word.number, recording.writing) + _TOO_LONG
        ]
        for word, after in zip(recited, recited[1:], strict=False):
            if after.number == word.number + 1 and after.start - word.end >= _GAP:
                if seconds_of(recording.free(taken, word.end, after.start, 0.1)) >= _GAP:
                    found.append((word.end, after.start))
        return found

    def _said_differently(self, words: Sequence[Word], examples: Iterable[Example]) -> list[Interval]:
        """Places near an example that sound exactly like it, and have other words, or only a part of these."""
        recited = in_time(self._recording.recited(words))
        found, looked_at = [], dict[int, int]()
        for example in examples:
            start, end = _time_of(example)
            minute = int(start // 60)
            if len(example) < 3 or looked_at.get(minute, 0) >= 20:
                continue
            looked_at[minute] = looked_at.get(minute, 0) + 1
            wanted = {word.number for word in example}
            after = end + 0.05, min(self._length, end + 30.0)
            before = max(0.0, start - 30.0), start - 0.05
            for room in (after, before):
                if room[1] - room[0] < 0.8 * (end - start):
                    continue
                for same in self._recording.likeness.same((start, end), room, 3):
                    if same.unlike > 0.12 or not 0.75 <= (same.end - same.start) / (end - start) <= 1.35:
                        continue
                    there = {w.number for w in recited if same.start - 0.2 <= w.middle <= same.end + 0.2}
                    if len(wanted & there) < 0.75 * len(wanted):
                        found.append((same.start, same.end))
        return found

    # What may be said again

    def _examples(self, words: Sequence[Word]) -> list[Example]:
        """All runs of whole phrases. A verse is one too: 114:5 goes on into 114:6 without a pause, and is repeated
        alone."""
        found: list[Example] = []
        known: set[tuple[Word, Word]] = set()
        for chain in self._chains(words):
            cuts = [0, *(n for n in range(1, len(chain)) if self._may_be_cut(chain[n - 1], chain[n])), len(chain)]
            for n, first in enumerate(cuts):
                for last in cuts[n + 1 :]:
                    example = chain[first:last]
                    if example[-1].end - example[0].start > _LONGEST:
                        break
                    if not _is_long_enough(example):
                        continue
                    example = self._without_strays(example)
                    if _is_long_enough(example) and (example[0], example[-1]) not in known:
                        known.add((example[0], example[-1]))
                        found.append(example)
        return found

    def _chains(self, words: Sequence[Word]) -> list[list[Word]]:
        chains: list[list[Word]] = []
        for word in in_time(self._recording.recited(words)):
            last = chains[-1][-1] if chains else None
            if last and word.number == last.number + 1 and word.start - last.end <= _CHAIN:
                chains[-1].append(word)
            else:
                chains.append([word])
        return chains

    def _may_be_cut(self, word: Word, after: Word) -> bool:
        return after.start - word.end >= _PHRASE or self._recording.quran.begins_verse(after.number)

    def _without_strays(self, example: Example) -> Example:
        """Without words at its ends that no model hears there."""
        first, last = 0, len(example)
        while last - first > _FEWEST and not self._is_heard(example[first]):
            first += 1
        while last - first > _FEWEST and not self._is_heard(example[last - 1]):
            last -= 1
        return example[first:last]

    def _is_heard(self, word: Word) -> bool:
        name = word.number, word.start, word.end
        if name not in self._heard:
            self._heard[name] = word.length < 0.1 or self._stands_out([word], word.start, word.end, 0.0) >= 0.0
        return self._heard[name]

    def _stands_out(self, words: Iterable[Word], start: float, end: float, enough: float = math.inf) -> float:
        return self._recording.stands_out([word.number for word in words], start, end, enough)

    # Which example is it?

    def _best(
        self, stretch: Interval, examples: Sequence[Example], chains: Sequence[list[Word]]
    ) -> list[tuple[Example, Same]]:
        """The examples that the stretch is like, the one that explains most of it first."""
        alike = []
        for example in _nearest(examples, stretch):
            room = self._room(example, stretch)
            (start, end), bar = _time_of(example), _bar(example)
            length = end - start
            if length > _BARS[-1][1].fastest * (room[1] - room[0]) or not self._may_compare(length, room[1] - room[0]):
                continue
            for same in self._recording.likeness.same((start, end), room):
                shared = min(same.end, stretch[1]) - max(same.start, stretch[0])
                if (
                    min(same.end, end) - max(same.start, start) <= 0.5 * length  # it is not the example itself
                    and same.unlike <= bar.unlike
                    and bar.slowest <= (same.end - same.start) / length <= bar.fastest
                    and shared >= 0.3 * (same.end - same.start)
                ):
                    alike.append((example, same, room))
        found = []
        for example, same, room in sorted(alike, key=lambda one: one[1].unlike)[:_BEST]:
            worth = self._worth(example, same, room, chains)
            if worth is not None:
                found.append((worth, example, same))
        return [(example, same) for _, example, same in sorted(found, key=lambda one: -one[0])]

    def _room(self, example: Example, stretch: Interval) -> Interval:
        """Where it is looked for: around the stretch, but not where the example itself is."""
        (start, end), (since, until) = _time_of(example), stretch
        middle, half = 0.5 * (since + until), 0.5 * (end - start)
        first, last = max(0.0, since - 1.0 - half), min(self._length, until + 1.0 + half)
        if end <= since + 0.5 or end <= middle:
            first = max(first, end + 0.05)
        if start >= until - 0.5 or start >= middle:
            last = min(last, start - 0.05)
        return first, last

    def _may_compare(self, one: float, other: float) -> bool:
        pairs = (one / FRAME) * (other / FRAME)
        most = _MOST_IN_ALL * max(1.0, self._length / _USUAL_LENGTH)
        if pairs > _MOST_AT_ONCE or self._pairs > most:
            return False
        self._pairs += pairs
        return True

    def _worth(self, example: Example, same: Same, room: Interval, chains: Sequence[list[Word]]) -> float | None:
        """The seconds that it explains, less when chance would give nearly the same. None when it might be chance."""
        start, end = _time_of(example)
        numbers = {word.number for word in example}
        beside = [(start, end), room]
        beside += [_time_of(chain) for chain in chains if any(word.number in numbers for word in chain)]
        length = min(max(room[1] - room[0], (end - start) * 1.3), 3.0 * (end - start) + 4.0)
        times = 8
        self._pairs += times * ((end - start) / FRAME) * (length / FRAME)
        units = self._recording.flow.units(UNIT_PAUSE)
        chance = self._recording.likeness.by_chance((start, end), beside, units, times, length)
        if chance is None:
            return None
        usual, deviation = chance
        if (usual - same.unlike) / max(deviation, _LEAST_DEVIATION) < _bar(example).stands_out:
            return None
        return None if same.unlike > _OF_CHANCE * usual else (same.end - same.start) * (1.0 - same.unlike / usual)

    # The words there

    def _laid(
        self, example: Example, same: Same, words: Sequence[Word], broken_off: list[Example]
    ) -> list[Word] | None:
        """All words, with those of the example at this place too. None if others there have a better right to it."""
        recording = self._recording
        place = Word(0, same.start, same.end)
        if recording.sound_in(same.start, same.end) / max(place.length, 1e-6) < 0.6:
            return None
        new = []
        for word in example:
            start, end = same.times(word.start, word.end)
            start, end = max(start, same.start), min(end, same.end)
            if end - start >= 0.06:
                new.append(Word(word.number, round(start, 3), round(end, 3), REPEATED))
        there = {one: next((word for word in words if _is_same(word, one)), None) for one in new}
        stay = {word for word in there.values() if word}
        fresh = [one for one in new if not there[one]]
        beyond = self._not_gone_on_to(fresh, example, same, words)
        if beyond:
            fresh, new = ([word for word in some if word not in beyond] for some in (fresh, new))
            if example not in broken_off:
                broken_off.append(example)
        if not fresh or len(fresh) < 0.4 * len(new):
            return None
        if not self._may_replace(example, place, fresh, stay, words):
            return None
        return in_time([*_making_room(words, place, new, fresh, stay, recording), *fresh])

    def _not_gone_on_to(self, fresh: Sequence[Word], example: Example, same: Same, words: Sequence[Word]) -> list[Word]:
        """An example may go on into the next verse. If its own verse begins again after this place, the reciter did not
        say two words of the next one and go back: that sound is the held end of the verse."""
        quran = self._recording.quran
        surah, ayah = verse = quran.verse(example[0].number)
        beyond = [word for word in fresh if quran.verse(word.number) == (surah, ayah + 1)]
        after = [w for w in self._recording.recited(words) if same.end - 0.3 <= w.start <= same.end + 2.0]
        if not beyond or not after:
            return []
        first = min(after, key=lambda word: word.start).number
        return beyond if quran.verse(first) == verse and quran.places[first].word <= 2 else []

    def _may_replace(
        self, example: Example, place: Word, fresh: Sequence[Word], stay: set[Word], words: Sequence[Word]
    ) -> bool:
        """Words of another text go only when the models clearly prefer the example. (13:1 and 31:2 share most of their
        words, and so sound alike.)"""
        numbers = {word.number for word in example}
        others = in_time(
            word
            for word in self._recording.recited(words)
            if word not in stay and word.number not in numbers and word.shared_with(place) >= 0.5 * word.length
        )
        if sum(word.length for word in others) <= 0.3:
            return True
        start, end = min(word.start for word in others), max(word.end for word in others)
        instead = [word for word in fresh if min(word.end, end) - max(word.start, start) > 0.05]
        if not instead or end - start < 0.1:
            return False
        return self._stands_out(instead, start, end) >= self._stands_out(others, start, end) + 1.0

    def _with_held_ends(self, words: list[Word], broken_off: Iterable[Example]) -> list[Word]:
        """Where words of the next verse were held against a repetition and refused, the ones of the example itself are
        doubtful too: if they do not finish that verse, they are the held end of the one before."""
        quran = self._recording.quran
        gone, until = set[Word](), dict[Word, float]()
        for example in broken_off:
            surah, ayah = verse = quran.verse(example[0].number)
            own = [word for word in words if word in example and quran.verse(word.number) == verse]
            if not own:
                continue
            last = max(own, key=lambda word: word.start)
            after = in_time(
                word
                for word in words
                if quran.verse(word.number) == (surah, ayah + 1) and last.end - 0.05 <= word.start <= last.end + 3.0
            )
            if after and quran.begins_verse(after[0].number) and not any(quran.ends_verse(w.number) for w in after):
                gone |= {*after}
                until[last] = max(word.end for word in after)
        return [
            replace(word, end=round(until[word], 3)) if word in until else word for word in words if word not in gone
        ]


def _time_of(words: Sequence[Word]) -> Interval:
    return words[0].start, words[-1].end


def _is_long_enough(example: Example) -> bool:
    start, end = _time_of(example)
    return len(example) >= _FEWEST and _SHORTEST <= end - start <= _LONGEST


def _bar(example: Example) -> _Bar:
    start, end = _time_of(example)
    return next(bar for shorter, bar in _BARS if end - start < shorter)


def _stretches(suspected: Iterable[Interval]) -> list[Interval]:
    """Close to each other they are one, because what is said again was cut in pieces: a word held too long, a gap."""
    found: list[tuple[float, float, float]] = []
    for start, end in sorted(suspected, key=lambda one: one[0]):
        if found and start - found[-1][1] <= _MERGED:
            since, until, seconds = found[-1]
            found[-1] = since, max(until, end), seconds + (end - start)
        else:
            found.append((start, end, end - start))
    return [(start, end) for start, end, seconds in found if seconds >= _LEAST]


def _nearest(examples: Iterable[Example], stretch: Interval) -> list[Example]:
    """None that is the stretch itself."""
    since, until = stretch
    of_text: dict[tuple[int, int, int], list[tuple[float, Example]]] = {}
    for example in examples:
        start, end = _time_of(example)
        if not since < 0.5 * (start + end) < until:
            text = example[0].number, example[-1].number, len(example)
            of_text.setdefault(text, []).append((max(start - until, since - end, 0.0), example))
    near = [one for same in of_text.values() for one in sorted(same, key=lambda x: x[0])[:_OF_ONE_TEXT]]
    return [example for _, example in sorted(near, key=lambda x: x[0])[:_TRIED]]


def _is_same(word: Word, other: Word) -> bool:
    return word.number == other.number and word.shared_with(other) >= 0.5 * min(word.length, other.length)


def _making_room(
    words: Iterable[Word],
    place: Word,
    new: Sequence[Word],
    fresh: Sequence[Word],
    stay: set[Word],
    recording: Recording,
) -> list[Word]:
    """The words that were there. One that reaches out of the place keeps what is outside."""
    laid = {word.number for word in new}
    left = []
    for word in words:
        shared, is_formula = word.shared_with(place), recording.quran.is_formula(word.number)
        if word in stay or (is_formula and recording.owns_its_sound(word)):
            left.append(word)
            continue
        if shared > 0.02 and shared >= 0.3 * word.length:
            if word.number in laid:
                continue  # what is left of it is the same word twice
            if word.start < place.start - 0.15:
                word = replace(word, end=round(place.start, 3))
            elif word.end > place.end + 0.15:
                word = replace(word, start=round(place.end, 3))
            else:
                continue
        for one in fresh if not is_formula else ():
            if word.shared_with(one) > 0.02:
                if word.middle < one.middle:
                    word = replace(word, end=round(min(word.end, one.start), 3))
                else:
                    word = replace(word, start=round(max(word.start, one.end), 3))
        if word.length >= 0.06:
            left.append(word)
    return left
