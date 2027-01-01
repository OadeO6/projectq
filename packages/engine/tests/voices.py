"""A made-up voice: a small Quran, and the numbers and the loudness that the voice would give."""

import json
import re
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
from projectq_engine.listening.captions.between import MEASURES
from projectq_engine.listening.decoding.heard import Heard, Tables
from projectq_engine.listening.models import Numbers, OnPart
from projectq_engine.listening.models.together import heard_by_third
from projectq_engine.listening.passes.order import Pass
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.sound import Samples
from projectq_engine.listening.sound.flow import Flow
from projectq_engine.listening.sound.measured import Measured
from projectq_engine.listening.words import Word
from projectq_engine.listening.writing import ROW, Writing, spelled
from projectq_engine.quran import Quran

from tests.parity.quran import TEXT, letters

SOME = [
    (1, 1, 7),
    (2, 1, 2),
    (2, 253, 255),
    (2, 266, 268),
    (3, 88, 90),
    (16, 97, 99),
    (24, 3, 6),
    (26, 7, 10),
    (26, 102, 105),
    (26, 120, 123),
    (35, 1, 20),
    (36, 1, 40),
]
SOME += [(surah, 1, 11) for surah in range(101, 115)]
"""Surah, first and last ayah. In the whole Quran the search takes longer and finds the same."""


def make_folder(folder: Path, some: Sequence[tuple[int, int, int]] = SOME) -> Path:
    """All tables of a folder of models, and no model. They say little: nothing follows a word in the English text, and
    a caption ends where there is half a second of silence."""
    kept = []
    for line in TEXT.read_text(encoding="utf-8").splitlines():
        verse = re.match(r"(\d+)\|(\d+)\|", line)
        if verse and any(s == int(verse[1]) and first <= int(verse[2]) <= last for s, first, last in some):
            kept.append(line)
    (folder / "quran.txt").write_text("\n".join(kept), encoding="utf-8")
    quran = Quran(folder / "quran.txt")
    spelling = {f"{s}:{a}": [letters(quran.words[n]) for n in quran.numbers((s, a))] for s, a in quran.verses}
    signs = sorted({c for words in spelling.values() for word in words for c in word})
    symbols = {sign: number for number, sign in enumerate(["<pad>", "<s>", "</s>", "<unk>", "|", *signs])}
    nothing = {f"{s}:{a}": "0" * quran.length[(s, a)] for s, a in quran.verses}
    (folder / "main").mkdir()
    (folder / "main/vocab.json").write_text(json.dumps(symbols), encoding="utf-8")
    for name in ("spelling.json", "read_as.json"):
        (folder / name).write_text(json.dumps(spelling), encoding="utf-8")
    (folder / "words.json").write_text(json.dumps({verse: [digits] * 2 for verse, digits in nothing.items()}))
    (folder / "bound.json").write_text(json.dumps(nothing))
    make_trees(folder / "cuts.npz", len(MEASURES) - 1)
    return folder


def make_trees(file: Path, last: int) -> None:
    """Two trees. The first asks whether the pause is above half a second, the second whether this last measure is."""
    np.savez(
        file,
        roots=np.array([0, 3], np.int32),
        asks=np.array([MEASURES.index("dip"), -1, -1, last, -1, -1], np.int32),
        limits=np.array([0.5, 0, 0, 0.5, 0, 0]),
        if_less=np.array([1, -1, -1, 4, -1, -1], np.int32),
        if_more=np.array([2, -1, -1, 5, -1, -1], np.int32),
        answers=np.array([0, 0.1, 1.0, 0, 0.2, 0.6]),
    )


def make_tables(folder: Path) -> Tables:
    quran = Quran(folder / "quran.txt")
    writing = Writing(quran, folder / "main/vocab.json", folder / "spelling.json")
    return Tables(quran, writing, spelled(quran, folder / "read_as.json"))


class Voice:
    """Says one thing after the other, a letter in 0.1 s."""

    def __init__(self, tables: Tables, unsaid: float = 1e-3) -> None:
        """unsaid: how likely the model finds a symbol, at most, that is not said."""
        self.tables, self._unsaid = tables, unsaid
        self.symbols: list[int] = []
        """For each row the symbol that is said, or 0."""
        self.clear: list[float] = []
        """And how likely the model finds it. It takes most of the rest for nothing."""
        self.loud: list[bool] = []
        self.note: list[bool] = []
        """Where it stays on one pitch."""
        self.said: list[Word] = []
        """The words with the times at which they are said."""

    @property
    def now(self) -> float:
        return len(self.symbols) * ROW

    def words(self, numbers: Iterable[int], clear: float = 0.95, fast: bool = False) -> "Voice":
        """fast: a letter in 0.06 s."""
        held = [0, 0] if fast else [0, 0, 0, 0]
        for number in numbers:
            start = self.now
            for symbol in self.tables.writing.written(number).tolist():
                self._sound([symbol, *held], clear)
            self.said.append(Word(number, start, self.now))
            self._sound([self.tables.writing.gap, *held], clear)
        return self

    def verse(self, surah: int, ayah: int, first: int = 1, last: int | None = None, clear: float = 0.95) -> "Voice":
        return self.words(self.tables.quran.numbers((surah, ayah))[first - 1 : last], clear)

    def formula(self, name: str, clear: float = 0.95) -> "Voice":
        return self.words(self.tables.quran.formulas[name], clear)

    def talk(self, text: str, clear: float = 0.95) -> "Voice":
        """What is not from the Quran."""
        for word in text.split():
            for symbol in [*self.tables.writing.letters_in(word).tolist(), self.tables.writing.gap]:
                self._sound([symbol, 0, 0, 0, 0], clear)
        return self

    def hold(self, seconds: float) -> "Voice":
        """A sound in which no letter is heard."""
        return self._sound([0] * round(seconds / ROW))

    def mumble(self, seconds: float) -> "Voice":
        """A sound with a letter now and then: a word under a cough or an echo."""
        letter = int(self.tables.writing.letters_in("ز")[0])
        return self._sound([0 if row % 13 else letter for row in range(round(seconds / ROW))])

    def sing(self, seconds: float) -> "Voice":
        """The same, on one pitch."""
        self.hold(seconds)
        self.note[len(self.note) - round(seconds / ROW) :] = [True] * round(seconds / ROW)
        return self

    def pause(self, seconds: float) -> "Voice":
        first = len(self.loud)
        self._sound([0] * round(seconds / ROW))
        self.loud[first:] = [False] * (len(self.loud) - first)
        return self

    def _sound(self, symbols: list[int], clear: float = 0.95) -> "Voice":
        self.symbols += symbols
        self.clear += [clear if symbol else 0.95 for symbol in symbols]
        self.loud += [True] * len(symbols)
        self.note += [False] * len(symbols)
        return self

    @property
    def numbers(self) -> Numbers:
        clear = np.array(self.clear, np.float32)
        likely = np.random.default_rng(1).uniform(
            self._unsaid / 10, self._unsaid, (len(clear), len(self.tables.writing.symbols))
        )
        likely[:, 0] = 1 - clear
        likely[np.arange(len(clear)), self.symbols] = np.where(
            clear > 0, clear, likely[range(len(clear)), self.symbols]
        )
        return np.log(likely).astype(np.float32)

    @property
    def sound(self) -> Samples:
        """As long as it should be, with its pauses, and otherwise only noise."""
        noise = np.random.default_rng(1).normal(0, 0.1, len(self.symbols) * 320 + 400)
        return np.where(np.repeat([*self.loud, *self.loud[-2:]], 320)[: len(noise)], noise, noise / 1000).astype(
            np.float32
        )

    @property
    def heard(self) -> Heard:
        return Heard(self.tables, self.sound, self.numbers, self.flow)

    @property
    def flow(self) -> Flow:
        level = np.where(np.repeat(self.loud, 2), -20.0, -70.0).astype(np.float32)
        note = np.repeat(self.note, 2)
        return Flow(Measured(level, np.where(note, 200, 0).astype(np.float32), note.astype(np.float32)))


class Answers:
    """What the models say when they are asked about this voice."""

    def __init__(
        self,
        voice: Voice,
        second: Voice | None = None,
        copy: Voice | None = None,
        third: Voice | None = None,
        reads: str = "",
        whole: str = "",
        likely: Callable[[str, bool], float] | None = None,
    ) -> None:
        """second: as the second model hears it, if not in the same way. copy: a clearer copy, if one may be made.
        third: as the third one hears it, if it may be asked.
        reads: what both models that write words make of every part, if not the words that are said there. whole: and
        the reading model, when it must leave nothing out. likely: how likely it finds a text, backwards or not."""
        self._voice, self._second, self._copy, self._reads = voice, second or voice, copy, reads
        self._whole, self._likely, self._third = whole, likely, third
        self.times = Counter[str]()
        """How often each model was asked."""

    def main(self, on_part: OnPart) -> Numbers:
        self.times["main"] += 1
        on_part(1.0)
        return self._voice.numbers

    def of_copy(self, copy: Samples) -> Numbers:
        assert self._copy, "no copy is needed here"
        self.times["copy"] += 1
        return self._copy.numbers

    def second(self) -> Numbers:
        self.times["second"] += 1
        return self._second.numbers

    def third(self, start: float, end: float) -> tuple[Numbers, float]:
        assert self._third, "nobody needs the third model here"
        self.times["third"] += 1
        since, until = heard_by_third(start, end)
        return self._third.numbers[round(since / ROW) : round(until / ROW)], since

    def read(self, start: float, end: float, ways: int) -> str:
        self.times["reading"] += 1
        return self._text(start, end)

    def read_whole(self, start: float, end: float, ways: int) -> tuple[str, str]:
        plain = self.read(start, end, ways)
        return plain, self._whole or plain

    def likely(
        self, start: float, end: float, texts: Sequence[str], after: str = "", backwards: bool = False
    ) -> list[float]:
        assert self._likely, "nobody is asked to judge here"
        self.times["judge"] += 1
        return [self._likely(text, backwards) for text in texts]

    def read_by_second(self, start: float, end: float) -> str:
        self.times["reading by second"] += 1
        return self._text(start, end)

    def _text(self, start: float, end: float) -> str:
        words = [word for word in self._voice.said if start <= word.middle <= end]
        return self._reads or " ".join(letters(self._voice.tables.quran.words[word.number]) for word in words)


def places(voice: Voice, words: Iterable[Word]) -> str:
    """Their words, one after the other: "101:1:1-1 101:2:1-2"."""
    parts: list[list[int]] = []
    for word in sorted(words, key=lambda word: word.start):
        if parts and word.number == parts[-1][-1] + 1 and _verse(voice, word.number) == _verse(voice, parts[-1][-1]):
            parts[-1].append(word.number)
        else:
            parts.append([word.number])
    of = voice.tables.quran.places
    return " ".join(f"{of[p[0]].surah}:{of[p[0]].ayah}:{of[p[0]].word}-{of[p[-1]].word}" for p in parts)


def _verse(voice: Voice, number: int) -> tuple[int, int]:
    return voice.tables.quran.verse(number)


# What a pass makes of it


def after(one: Pass, voice: Voice, words: Iterable[Word], **answers: Any) -> list[Word]:
    """The words after this pass. words: those before it. answers: see Answers."""
    words = list(words)
    recording = Recording(voice.tables, voice.heard, Answers(voice, **answers), words, seed=1)
    return one([replace(word) for word in words], recording)


def without(voice: Voice, *said: int) -> list[Word]:
    """The words of the voice but some, by their places in what was said."""
    gone = {range(len(voice.said))[n] for n in said}
    return [word for n, word in enumerate(voice.said) if n not in gone]


def new(words: Iterable[Word], by: str) -> list[Word]:
    return [word for word in words if word.by == by]


def at_the_times_of(words: Sequence[Word], said: Sequence[Word], within: float = 0.15) -> bool:
    return [w.number for w in words] == [s.number for s in said] and all(
        abs(w.start - s.start) <= within and abs(w.end - s.end) <= within for w, s in zip(words, said, strict=True)
    )


# Words that are only written down

Said = tuple[tuple[int, int, int], float, float]
"""A word of the Quran by its place, and when it is said."""


def as_said(tables: Tables, said: Iterable[Said]) -> list[Word]:
    return [Word(tables.quran.start[place[:2]] + place[2] - 1, start, end) for place, start, end in said]


def here(n: int, start: float, end: float) -> Said:
    return (36, 12, n), start, end


def there(n: int, start: float, end: float) -> Said:
    return (2, 254, n), start, end
