"""The Quran is written in two ways: in the Uthmani spelling of the first copies, and as Arabic is written every day."""

import re

_KASRA_YA = re.compile("(\u0650\u0651?|\u0651\u0650)\u0649")
_LAST_ALEF = re.compile("\u0649([\u064b-\u065f]*)\u0670[\u064b-\u065f]*$")
_ALEF_WITHIN = re.compile("\u0649([\u064b-\u065f]*)\u0670(?=[^\u064b-\u065f])")
_ALEF, _MAQSURA, _YA = "\u0627", "\u0649", "\u064a"
_FIRST_TO_ALEF = str.maketrans({"\u0671": _ALEF, "\u0640": None, "\u06e5": None, "\u06e6": None})
"""An alef that joins words (wasla) is an alef. The line that joins letters, and small signs for a long vowel, go."""


def everyday(text: str) -> str:
    """Words in the Uthmani spelling, which this model writes, in the everyday one, which the main model and the reading
    model write. Of the Quran's words 96 in 100 then have the same letters, instead of 82."""
    return " ".join(_everyday(word.translate(_FIRST_TO_ALEF)) for word in text.split())


def _everyday(word: str) -> str:
    word = _KASRA_YA.sub(lambda m: m[0][:-1] + _YA, word)  # a ya without dots after an i is a ya
    word = _LAST_ALEF.sub(
        lambda m: _MAQSURA + m[1], word
    )  # with a small alef it is a long a: at the end written so ...
    word = _ALEF_WITHIN.sub(lambda m: _ALEF + m[1], word)  # ... and within a word as an alef
    word = word.replace("\u0648\u0670", _ALEF).replace("\u0670", _ALEF)  # so is a waw with one, and one alone
    return word.replace("\u0621\u064e" + _ALEF, "\u0622")  # a hamza, a and an alef are one letter
