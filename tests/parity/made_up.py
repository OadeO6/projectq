"""Words, pauses and misheard readings made up at random, the same ones for the same seed. `side_by_side.py` uses them.

Words from anywhere in the Quran would prove little: the rules for verses that sound alike would hardly ever have
anything to do. So half of the recitations are from such places, beside words that show which place is meant.
"""

import random
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence

import numpy as np
from numpy.typing import NDArray
from projectq_engine.listening.models import Numbers
from projectq_engine.listening.sound import RATE
from projectq_engine.listening.words import CONTINUES
from projectq_engine.listening.writing import Writing
from projectq_engine.quran import Quran, Verse

Timed = tuple[int, float, float]
"""The number of a word, when it begins and when it ends."""

HARD = [
    (2, 254),
    (2, 267),
    (101, 1),
    (101, 2),
    (69, 1),
    (69, 2),
    (35, 11),
    (22, 70),
    (29, 8),
    (31, 15),
    (114, 1),
    (1, 1),
]
"""Verses that engine1-fork's own notes name."""


class MadeUp:
    def __init__(self, quran: Quran, writing: Writing, seed: int) -> None:
        self.random, self.noise = random.Random(seed), np.random.default_rng(seed)
        self._quran, self._writing = quran, writing
        self._with_twins = list(quran.twins)
        self._in_chains = [(surah, ayah) for surah, ayah in quran.twins if (surah, ayah + 1) in quran.twins]
        self._hard = [verse for verse in HARD if verse in quran.start]
        letters = [writing.letters(number).tobytes() for number in range(quran.count)]
        self._same_word = _places((word,) for word in letters)
        self._same_phrase = _places(zip(letters, letters[1:], letters[2:], strict=False))

    # What is recited

    def recitation(self) -> list[Timed]:
        """At least one word."""
        while True:
            if self.random.random() < 0.5:
                words = self._timed(self._of_two_places(), [0, 0.02, 0.1], [0, 0.1, 0.5, 1, 2.5, 3.5, 4.5])
            else:
                words = self._timed(self._wandering(), [-0.05, 0, 0.02, 0.1, 0.3], [0, 0.02, 0.2, 0.5, 1.5, 3.5, 5, 7])
            if words:
                return words

    def _timed(self, parts: Iterable[Sequence[int]], between: list[float], after_part: list[float]) -> list[Timed]:
        words, now = [], self.random.uniform(0, 3)
        for part in parts:
            for number in part:
                held = self.random.random() < 0.04
                length = self.random.uniform(2, 9) if held else self.random.choice([0.05, 0.2, 0.4, 0.6, 0.9])
                words.append((number, now, now + length))
                now = max(0.0, now + length + self.random.choice(between))
            now += self.random.choice(after_part)
        return words

    def _wandering(self) -> list[Sequence[int]]:
        """Goes on, repeats, leaves a word out, or is somewhere else."""
        parts: list[Sequence[int]] = []
        for _ in range(self.random.randrange(1, 6)):
            if parts and parts[-1] and self.random.random() < 0.45:
                first = parts[-1][-1] + self.random.choice([1, 1, 1, 2, 3, 0, -1, -2, -5])
                parts.append(self._numbers(first, first + self.random.randrange(1, 9)))
            else:
                parts.append(self._somewhere())
        return parts

    def _somewhere(self) -> Sequence[int]:
        chance = self.random.random()
        if chance < 0.04:
            return self._quran.formulas[self.random.choice(list(self._quran.formulas))]
        among = self._with_twins if chance < 0.34 else self._in_chains if chance < 0.48 else self._hard
        verse = self.random.choice(among if chance < 0.62 and among else self._quran.verses)
        numbers = self._quran.numbers(verse)
        chance = self.random.random()
        if chance < 0.35:
            return numbers
        if chance < 0.6:
            before, after = self.random.choice([0, 0, 3, 8]), self.random.choice([0, 0, 2, 7])
            return self._numbers(numbers.start - before, numbers.stop + after)
        first = self.random.choice(numbers)
        return self._numbers(first, first + self.random.randrange(1, 8))

    def _of_two_places(self) -> list[Sequence[int]]:
        chance = self.random.random()
        parts: list[Sequence[int]] = [self._somewhere()] if self.random.random() < 0.3 else []
        if chance < 0.3 and self._with_twins:  # one verse, or several in a row, between the neighbours of their twins
            return parts + self._between_neighbours(self.random.choice(self._with_twins), 1)
        if chance < 0.6 and self._in_chains:
            return parts + self._between_neighbours(self.random.choice(self._in_chains), self.random.choice([2, 3]))
        if chance < 0.85 and self._same_phrase:  # a phrase, and then the words that follow it in another place
            here, there = self.random.sample(self.random.choice(self._same_phrase), 2)
            length = self.random.randrange(1, 4)
            also = self.random.random() < 0.3  # and one word more, which may be another one there
            phrase = self._numbers(here - self.random.choice([0, 0, 2]), here + length + also)
            return [*parts, phrase, self._numbers(there + length, there + length + self.random.randrange(1, 5))]
        here, there = self.random.sample(self.random.choice(self._same_word), 2)  # one word of another place
        before = self._numbers(there - self.random.randrange(0, 4), there)
        return [*parts, before, [here], self._numbers(there + 1, there + 1 + self.random.randrange(0, 4))]

    def _between_neighbours(self, verse: Verse, verses: int) -> list[Sequence[int]]:
        numbers, (surah, ayah) = self._quran.numbers, self.random.choice(self._quran.twins[verse])
        inside = [(verse[0], verse[1] + n) for n in range(verses)]
        parts: list[Sequence[int]] = [numbers(v) for v in inside if v in self._quran.start]
        if (surah, ayah - 1) in self._quran.start and self.random.random() < 0.75:
            parts.insert(0, numbers((surah, ayah - 1))[-self.random.randrange(1, 6) :])
        if (surah, ayah + verses) in self._quran.start and self.random.random() < 0.75:
            parts.append(numbers((surah, ayah + verses))[: self.random.randrange(1, 6)])
        return parts

    def _numbers(self, first: int, end: int) -> range:
        return range(max(0, first), min(self._quran.count, end))

    def passages(self, words: Iterable[Timed]) -> list[list[Timed]]:
        """The words as passages, now and then with one passage cut in two."""
        found: list[list[Timed]] = []
        for word in words:
            last = found[-1][-1] if found else None
            goes_on = last and word[0] == last[0] + 1 and word[1] - last[2] <= CONTINUES
            if goes_on and self.random.random() < 0.97:
                found[-1].append(word)
            else:
                found.append([word])
        return found

    # How it sounds, and how it is heard

    def loudness(self, seconds: float) -> NDArray[np.float32]:
        """Decibels, a hundred times a second, with pauses of all lengths that matter somewhere."""
        level = np.full(int(seconds * 100), -20.0, np.float32)
        now = 0.0
        while now < seconds:
            now += self.random.uniform(0.3, 5)
            length = self.random.choice([0.05, 0.13, 0.2, 0.3, 0.44, 0.46, 0.6, 1, 3])
            level[int(now * 100) : int((now + length) * 100)] = self.random.choice([-60, -70, -90])
            now += length
        return level + self.noise.normal(0, 0.5, len(level)).astype(np.float32)

    def held(self, frames: int) -> tuple[NDArray[np.float32], NDArray[np.float32]]:
        """The height of a voice and how steady it is, a hundred times a second: now and then a note is held."""
        pitch = self.noise.uniform(80, 400, frames).astype(np.float32)
        steadiness = self.noise.uniform(0, 1, frames).astype(np.float32)
        for _ in range(self.random.choice([0, 1, 4])):
            first = self.random.randrange(frames)
            last = first + self.random.choice([90, 130, 250, 500])
            pitch[first:last] = 200 * 2 ** (pitch[first:last] / 400 * self.random.choice([0, 0.05, 0.12]))
            steadiness[first:last] = self.random.choice([0.89, 0.95, 0.95])
        return pitch, steadiness

    def sung(self, words: Sequence[Timed], seconds: float) -> NDArray[np.float32]:
        """A sound in which each letter has notes of its own, so that the same words sound alike."""
        sound = self.noise.normal(0, self.random.choice([0.003, 0.03]), round(seconds * RATE)).astype(np.float32)
        for number, start, end in words:
            letters = self._writing.letters(number).tolist()
            for n, letter in enumerate(letters):
                first, last = (round((start + (end - start) * at / len(letters)) * RATE) for at in (n, n + 1))
                time = np.arange(len(sound[first:last])) / RATE
                notes = np.random.default_rng(letter).uniform(100, 5000, 4)
                sound[first:last] += 0.1 * np.sin(2 * np.pi * notes[:, None] * time).sum(0).astype(np.float32)
        return sound

    def with_istiadha(self, words: Sequence[Timed]) -> list[Timed]:
        """The isti'adha in the place of one to five words of a verse, so that a hole of the verse is beside it."""
        words = list(words)
        first = self.random.randrange(len(words)) if words else 0
        hidden = [w for w in words[first : first + self.random.randint(1, 5)] if not self._quran.is_formula(w[0])]
        if not hidden:
            return words
        numbers, start = self._quran.formulas["istiadha"], hidden[0][1]
        length = (max(end for _, _, end in hidden) - start) / len(numbers)
        said = [(number, start + n * length, start + (n + 1) * length) for n, number in enumerate(numbers)]
        return sorted([*(word for word in words if word not in hidden), *said], key=lambda word: word[1])

    def misheard(self, words: Sequence[Timed], how_much: float) -> list[Timed]:
        """The same words, some of them lost, some with the numbers of another place, and some at other times."""
        found: list[Timed] = []
        n = 0
        while n < len(words):
            chance, length = self.random.random(), self.random.randrange(1, 7)
            if chance < 0.5 * how_much:
                n += length
            elif chance < 0.8 * how_much:
                part = words[n : n + length]
                found += zip(self._instead(part[0][0], len(part)), *self._moved(part), strict=False)
                n += length
            else:
                number, start, end = words[n]
                found.append(
                    (number, start + self.random.choice([0, 0, 0.04]), end + self.random.choice([0, 0, -0.03]))
                )
                n += 1
        return [(number, max(0.0, start), max(start + 0.02, end)) for number, start, end in found]

    def _instead(self, number: int, count: int) -> range:
        twins = [] if self._quran.is_formula(number) else self._quran.twins.get(self._quran.verse(number), [])
        if twins and self.random.random() < 0.8:
            first = self._quran.start[self.random.choice(twins)] + self._quran.places[number].word - 1
        else:
            first = self._somewhere()[0]
        end = self._quran.count if first < self._quran.count else len(self._quran.words)
        return range(first, min(end, first + count))

    def _moved(self, words: Sequence[Timed]) -> tuple[list[float], list[float]]:
        def moved(at: float) -> float:
            return at + self.random.uniform(-0.05, 0.05)

        return [moved(start) for _, start, _ in words], [moved(end) for _, _, end in words]

    def reader(self, words: Sequence[Timed]) -> Callable[[float, float, str], str]:
        """A model that writes these words, and garbles some: it gives its text for some seconds. Asked again for the
        same ones, and by the same name, it writes the same. Now and then it goes on where nobody recites, as the
        reading model does."""
        garbled, seed = self.random.choice([0, 0.05, 0.2, 0.4]), self.random.random()
        usual = self._quran.numbers(self.random.choice(self._quran.verses))

        def text(start: float, end: float, by: str) -> str:
            chance = random.Random(f"{seed} {by} {start:.2f} {end:.2f}")
            said = [number for number, since, until in words if start <= (since + until) / 2 <= end]
            if chance.random() < 0.15:
                said += usual[: chance.randrange(1, 9)]
            if said and chance.random() < 0.15:
                said += [n for n in range(said[-1] + 1, said[-1] + 1 + chance.randrange(1, 5)) if n < self._quran.count]
            written = (
                "".join(
                    self._writing.signs[symbol if chance.random() < 0.7 else chance.choice(said_letters)]
                    for symbol in letters.tolist()
                    if chance.random() >= garbled / 2
                )
                if chance.random() < garbled
                else "".join(self._writing.signs[symbol] for symbol in letters.tolist())
                for letters in (self._writing.letters(number) for number in said if chance.random() >= garbled / 4)
                for said_letters in (letters.tolist(),)
            )
            return " ".join(written)

        return text

    def judge(self, words: Sequence[Timed], read_as: Sequence[str]) -> Callable[[float, float, str, str], float]:
        """A model that says how likely a text is there: the first text is judged, and the second one is the name of the
        question, so that the answer is always the same. A little less than nothing for what is said, -30 for the rest,
        and often something between."""
        seed = self.random.random()

        def likely(start: float, end: float, text: str, name: str) -> float:
            chance = random.Random(f"{seed} {start:.2f} {end:.2f} {name}")
            said = {read_as[n] for n, since, until in words if n < len(read_as) and until > start and since < end}
            parts = text.split()
            there = sum(part in " ".join(said).split() for part in parts) / max(1, len(parts))
            return -30 + 30 * there * chance.uniform(0.6, 1) - chance.uniform(0, 4)

        return likely

    def dull(self, numbers: Numbers) -> Numbers:
        """As a model that hears worse: half of the time not at all worse."""
        if self.random.random() < 0.5:
            return numbers
        return self.disturbed(np.maximum(numbers - self.random.uniform(0, 3), -12))

    def deafen(self, numbers: Numbers) -> None:
        """Half of the time: in some stretches there is nearly nothing to be heard, as in echo and noise."""
        for _ in range(self.random.choice([0, 0, 1, 3])):
            first = self.random.randrange(len(numbers))
            weak = numbers[first : first + self.random.randrange(30, 500)]
            weak[:, 1:] -= self.random.choice([1, 3, 6])
            weak[:, 0] = np.log(np.maximum(1 - np.exp(weak[:, 1:]).sum(1), 1e-6))

    def disturbed(self, numbers: Numbers) -> Numbers:
        noise = self.noise.normal(0, self.random.choice([0.01, 0.1, 1, 3]), numbers.shape)
        return (numbers + noise).astype(np.float32)


def _places(words: Iterable[tuple[bytes, ...]]) -> list[list[int]]:
    """The numbers of the words that are written the same, for all that stand in more than one place."""
    found: defaultdict[tuple[bytes, ...], list[int]] = defaultdict(list)
    for number, letters in enumerate(words):
        found[letters].append(number)
    return [numbers for numbers in found.values() if len(numbers) > 1]
