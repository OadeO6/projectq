"""One copy of a recording as the main model heard it, and the words it finds when it looks for given verses."""

from collections.abc import Collection, Sequence

import numpy as np

from projectq_engine.listening.decoding.candidates import Candidates
from projectq_engine.listening.decoding.retrieval import Formula, Retrieval, consonants, rows_of_formula
from projectq_engine.listening.decoding.search import network, search
from projectq_engine.listening.decoding.stretches import passages, with_edges
from projectq_engine.listening.likelihood.aligned import aligned
from projectq_engine.listening.models import Numbers
from projectq_engine.listening.sound import Samples
from projectq_engine.listening.sound.flow import Flow
from projectq_engine.listening.texts import Texts
from projectq_engine.listening.words import Passage, Word
from projectq_engine.listening.writing import ROW, Writing, read, silence
from projectq_engine.quran import Quran, Verse

PAUSE = 0.45
"""Seconds. In a pause of this length or more, no word goes on. (With 0.30 s and less to spare, words became wrong whose
first letter lies in the pause: the model writes a letter up to 0.2 s before it is heard.)"""
_SPARED = 10
"""Rows at each end of such a pause in which a word may still end or begin, for the same reason."""
_AROUND = 10
"""Rows around a formula that are its own too."""
_FURTHER = 0.4
"""Seconds. If a formula ends so much earlier than the word it is written in, the rest is not its own."""
_ALIGNED_AROUND = 12


class Tables:
    """What is known of the Quran and of the main model's writing, the same for all recordings."""

    def __init__(self, quran: Quran, writing: Writing, read_as: Sequence[str]) -> None:
        """read_as: every word as the reading model was trained to write it."""
        self.quran, self.writing, self.read_as = quran, writing, read_as
        self.retrieval = Retrieval(quran)
        self.candidates = Candidates(quran, writing, self.retrieval)
        self.texts = Texts(quran, writing)


class Heard:
    def __init__(self, tables: Tables, sound: Samples, numbers: Numbers, flow: Flow) -> None:
        """numbers: what the main model hears in the sound."""
        self.sound, self.numbers, self.flow = sound, numbers, flow
        self.text = read(numbers, tables.writing)
        """What the model wrote by itself."""
        self._tables = tables
        self._consonants = consonants(self.text)
        self._formulas = tables.retrieval.formulas(self._consonants.letters)
        self.beside_formulas = self._without_formulas()
        """The numbers with nothing in them where a formula is said, so that no verse is found there."""

    def verses(self, named: Collection[Verse] = ()) -> list[Verse]:
        """Those that this could be. named: others that it could be too."""
        return self._tables.candidates.of(self.text, self._consonants, self._formulas, named)

    def words(self, verses: Sequence[Verse]) -> list[Passage]:
        """What was recited, if it was of these verses, in the order of time."""
        found: list[Passage] = []
        if verses:
            quran, writing = self._tables.quran, self._tables.writing
            net = network(quran, writing, verses)
            stretches = search(net, writing, self.beside_formulas, self.paused())
            found = passages(stretches, self.flow, quran)
            with_edges(found, self.beside_formulas, quran, writing)
        return sorted([*self._formula_passages(), *found], key=lambda passage: passage.start)

    def paused(self) -> np.ndarray[tuple[int], np.dtype[np.bool_]]:
        """The rows in which no word goes on."""
        paused = np.zeros(len(self.numbers), bool)
        for pause in self.flow.pauses:
            if pause.length >= PAUSE:
                paused[int(pause.start / ROW) + _SPARED : max(0, int(pause.end / ROW) - _SPARED)] = True
        return paused

    def _written_in(self, formula: Formula) -> tuple[int, int]:
        """The first row of the word in which a formula begins and the row after the one in which it ends."""
        first, last = (int(self._consonants.word[at]) for at in (formula.first, formula.end - 1))
        return self.text[first].first, self.text[last].end

    def _without_formulas(self) -> Numbers:
        numbers = self.numbers.copy() if self._formulas else self.numbers
        for formula in self._formulas:
            first, end = self._written_in(formula)
            first, end = max(0, first - _AROUND), min(len(numbers), end + _AROUND)
            own_first, own_end = rows_of_formula(self._consonants, formula, self._paused_between)
            if (own_first - _AROUND - first) * ROW > _FURTHER:
                first = own_first - _AROUND
            if (end - own_end - _AROUND) * ROW > _FURTHER:
                end = own_end + _AROUND
            silence(numbers, slice(first, end))
        return numbers

    def _paused_between(self, start: float, end: float) -> bool:
        return bool(self.flow.pauses_in(start, end, PAUSE))

    def _formula_passages(self) -> list[Passage]:
        found = []
        for formula in self._formulas:
            first, end = self._written_in(formula)
            first, end = max(0, first - _ALIGNED_AROUND), min(len(self.numbers), end + _ALIGNED_AROUND)
            words = self._aligned(formula.name, first, end)
            if words:
                found.append(Passage(words, formula.name))
        return found

    def _aligned(self, name: str, first: int, end: int) -> list[Word]:
        """The words of a formula, laid over these rows."""
        writing = self._tables.writing
        symbols: list[int] = []
        slices = []
        for number in self._tables.quran.formulas[name]:
            symbols += [writing.gap] if symbols else []
            written = writing.written(number).tolist()
            slices.append((number, len(symbols), len(symbols) + len(written)))
            symbols += written
        rows = aligned(self.numbers[first:end], symbols)
        return [
            Word(number, (first + rows[begins][0]) * ROW, (first + rows[ends - 1][1] + 1) * ROW, name)
            for number, begins, ends in (slices if rows else [])
        ]
