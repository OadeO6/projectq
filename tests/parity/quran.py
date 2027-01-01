"""The words that a reference such as 17:9:4-7 stands for, from Tanzil's text (decision 0012): to read a report, and to
check the Arabic of a caption. The engine package reads the text, once for all; that it does so rightly is held by its
test_quran.py, and by engine1-fork's own Arabic wherever a result of it is compared."""

import re
import unicodedata
from functools import cache
from pathlib import Path

from projectq_engine.quran import SIGNS, Quran

TEXT = Path(__file__).parents[2] / "data/quran/tanzil-uthmani-1.1.txt"
REFERENCE = re.compile(r"(?<![\d:])(\d+:\d+|basmala|istiadha):(\d+)(?:-(\d+))?")
NO_WORD = "(no such word)"


@cache
def _quran() -> Quran:
    return Quran(TEXT)


def arabic(shown: str) -> str:
    """The words of every reference in a text, in their order there."""
    return " | ".join(
        " ".join(word_at(f"{verse}:{n}") for n in range(int(first), int(last or first) + 1))
        for verse, first, last in REFERENCE.findall(shown)
    )


def word_at(ref: str) -> str:
    """What stands at 17:9:4 or basmala:2. The contract lets through numbers that no verse has, such as 19:99:1."""
    quran = _quran()
    try:
        return quran.shown[quran.number(ref)]
    except ValueError:
        return NO_WORD


def letters(word: str) -> str:
    """A word as the main model would write it if it knew no marks. For made-up recitations."""
    word = word.replace("ٱ", "ا").replace("ـٰ", "ا")
    return "".join(c for c in word if unicodedata.category(c) == "Lo" and "ء" <= c <= "ي")


def same_writing(a: str, b: str) -> bool:
    """But for a space before a pause sign and the order of invisible marks, in which copies of the text differ."""
    return _plain(a) == _plain(b)


def _plain(text: str) -> str:
    text = re.sub(rf"\s+(?=[{''.join(sorted(SIGNS))}])|\u200f", "", text)
    return unicodedata.normalize("NFC", text).strip()
