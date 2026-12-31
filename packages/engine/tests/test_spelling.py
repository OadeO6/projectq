"""From the Uthmani spelling, which the second model writes, to the everyday one. For all 77,438 words of the text
engine1-fork's function gives the same (compared 2026-12-31)."""

import pytest
from projectq_engine.listening.spelling import everyday

WORDS = {
    "an alef that joins": ("ٱلْحَمْدُ", "الْحَمْدُ"),
    "a small alef": ("ذَٰلِكَ", "ذَالِكَ"),
    "a small alef on a line": ("أَبْصَـٰر", "أَبْصَار"),
    "a long a at the end": ("ضُحَىٰ", "ضُحَى"),
    "and within a word": ("هَدَىٰهُم", "هَدَاهُم"),
    "a waw for a long a": ("ٱلصَّلَوٰةَ", "الصَّلَاةَ"),
    "a ya without dots": ("فِى", "فِي"),
    "the same, doubled": ("نَبِّى", "نَبِّي"),
    "a small ya and a small waw": ("بِهِۦ لَهُۥ", "بِهِ لَهُ"),
    "a hamza before an alef": ("ءَاتَيْنَا", "آتَيْنَا"),
    "nothing to change": ("بِسْمِ", "بِسْمِ"),
}


@pytest.mark.parametrize("name", WORDS)
def test_a_word_as_it_is_written_every_day(name: str) -> None:
    uthmani, written = WORDS[name]
    assert everyday(uthmani) == written
