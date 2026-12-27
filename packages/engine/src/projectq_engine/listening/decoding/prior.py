"""A recitation is nearly always a passage of one surah. Which one, and which of its verses, the first words show."""

import math
from collections import defaultdict
from collections.abc import Sequence

from projectq_engine.listening.words import Passage, Word, in_time
from projectq_engine.quran import Quran, Verse

_SHARE = 0.75
"""Of the different words that were found, those of the surah. In 400 recordings it was 0.86 or more where there is one
surah, and 0.67 or less where there are several."""
_LEAST_IN_ORDER, _OTHER_IN_ORDER = 25, 0.35
"""Noise finds words of every surah, but not in their order. So a smaller share is enough when 25 words of the surah are
in their order, and of no other surah more than 0.35 times as many."""
_SECONDS_A_VERSE = 2.0
"""The shortest: so many verses may be in the time before the first word and after the last one."""
_MORE_BEFORE, _MORE_AFTER = 3, 3


def likely_verses(passages: Sequence[Passage], length: float, quran: Quran) -> list[Verse]:
    """The verses of the one surah that this seems to be, as far as there is time for them. None if there is no such
    surah. length: of the recording, in seconds."""
    words = [word for passage in passages for word in passage.words if not quran.is_formula(word.number)]
    if not words:
        return []
    different: defaultdict[int, set[int]] = defaultdict(set)
    heard: defaultdict[int, list[tuple[int, Word]]] = defaultdict(list)
    for word in words:
        verse = quran.verse(word.number)
        for surah, ayah in [verse, *quran.twins.get(verse, [])]:  # it could be any of them
            different[surah].add(word.number)
            heard[surah].append((ayah, word))
    surah = max(different, key=lambda surah: (len(different[surah]), -surah))
    if len(different[surah]) / len({word.number for word in words}) < _SHARE:
        in_order = _in_order(words, quran)
        most, others = in_order.pop(surah, 0), in_order.values()
        if most < _LEAST_IN_ORDER or max(others, default=0) > _OTHER_IN_ORDER * most:
            return []
    ayahs = [ayah for ayah, _ in heard[surah]]
    before = max(0.0, min(word.start for _, word in heard[surah]))
    after = max(0.0, length - max(word.end for _, word in heard[surah]))
    first = max(1, min(ayahs) - math.ceil(before / _SECONDS_A_VERSE) - _MORE_BEFORE)
    last = max(ayahs) + math.ceil(after / _SECONDS_A_VERSE) + _MORE_AFTER
    return [(surah, ayah) for ayah in range(first, last + 1) if (surah, ayah) in quran.start]


def _in_order(words: Sequence[Word], quran: Quran) -> dict[int, int]:
    """For each surah, how many of its words can be heard without ever going back in the text."""
    of_surah: defaultdict[int, list[int]] = defaultdict(list)
    for word in in_time(words):
        of_surah[quran.verse(word.number)[0]].append(word.number)
    found = {}
    for surah, numbers in of_surah.items():
        runs: list[list[int]] = []
        for number in numbers:
            if runs and number == runs[-1][-1] + 1:
                runs[-1].append(number)
            else:
                runs.append([number])
        most: list[int] = []
        for n, run in enumerate(runs):
            most.append(len(run) + max((most[m] for m in range(n) if runs[m][-1] <= run[0]), default=0))
        found[surah] = max(most)
    return found
