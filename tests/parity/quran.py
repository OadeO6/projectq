"""The words that a reference such as 17:9:4-7 stands for, so that a report can be read. From Tanzil's text (decision
0012). Only for reports: the engine package brings its own reading of the text."""

import re
from functools import cache
from pathlib import Path

TEXT = Path(__file__).parents[2] / "data/quran/tanzil-uthmani-1.1.txt"
COUNT_AS_ONE = {(2, 181): 3, (8, 6): 4, (13, 37): 8, (37, 130): 3}
"""In these verses this word and the next one, which Tanzil writes apart, have one number."""
SIGNS = set("ۖۗۘۙۚۛۜ۩")
FORMULAS = {
    "basmala": "بِسْمِ ٱللَّهِ ٱلرَّحْمَـٰنِ ٱلرَّحِيمِ".split(),
    "istiadha": "أَعُوذُ بِٱللَّهِ مِنَ ٱلشَّيْطَـٰنِ ٱلرَّجِيمِ".split(),
}
REFERENCE = re.compile(r"(?<![\d:])(\d+:\d+|basmala|istiadha):(\d+)(?:-(\d+))?")


def arabic(shown: str) -> str:
    """The words of every reference in a text, in their order there."""
    found = []
    for verse, first, last in REFERENCE.findall(shown):
        words = FORMULAS.get(verse) or _verses()[verse]
        found.append(" ".join(words[int(first) - 1 : int(last or first)]))
    return " | ".join(found)


@cache
def _verses() -> dict[str, list[str]]:
    verses = {}
    for line in TEXT.read_text(encoding="utf-8").splitlines():
        if not line[:1].isdigit():
            continue  # the licence, at the end
        surah, ayah, text = line.split("|")
        words: list[str] = []
        before = ""
        for part in text.split():
            if part == "۞":
                before = "۞ "  # the mark of a section belongs to the word after it
            elif words and set(part) <= SIGNS:
                words[-1] += part  # a pause sign that stands alone belongs to the word before it
            else:
                words.append(before + part)
                before = ""
        if ayah == "1" and surah not in ("1", "9"):
            words = words[4:]  # the basmala, which has a name of its own
        if joined := COUNT_AS_ONE.get((int(surah), int(ayah))):
            words[joined - 1 : joined + 1] = [" ".join(words[joined - 1 : joined + 1])]
        verses[f"{surah}:{ayah}"] = words
    return verses
