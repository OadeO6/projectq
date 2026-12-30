"""Brackets and quotation marks that a cut leaves open.

A caption that begins or ends inside a pair of the translator's gets the missing one, with a sign that something was
left out: "(and We said" becomes "(and We said…)".
"""

import re
from collections.abc import Sequence

from projectq_engine.quran import Verse
from projectq_engine.rendering.sources import Source

_LEFT_OUT = "…"
_WHOLE_SENTENCE = re.compile(r"[.?؟۔।][\"”’»)\]]*$")


def closed(source: Source, text: str, verses: Sequence[Verse]) -> str:
    """Only what our cut has opened. When a verse is published with a mark that has no partner, so it is shown."""
    published = [source.texts[verse] for verse in verses]
    brackets = source.brackets
    if brackets and all(_balanced(verse, *brackets) for verse in published):
        text = _with_partners(text, *brackets)
    for pair in source.quotes:
        if all(_balanced(verse, *pair) for verse in published):
            text = _with_partners(text, *pair, inside=brackets, sentences=True)
    return text


def _with_partners(
    text: str, first: str, last: str, inside: tuple[str, str] | None = None, sentences: bool = False
) -> str:
    """inside: other marks, around these, that may have brought the sign already. sentences: none after a full stop."""
    before, after = _without_partner(text, first, last)
    if not before and not after:
        return text
    begun = inside is not None and text.startswith(inside[0] + _LEFT_OUT)
    ended = inside is not None and text.endswith(_LEFT_OUT + inside[1])
    whole = sentences and _WHOLE_SENTENCE.search(text) is not None
    if before:
        text = first * before + ("" if begun else _LEFT_OUT) + text
    if after:
        text = text + ("" if ended or whole else _LEFT_OUT) + last * after
    return text


def _without_partner(text: str, first: str, last: str) -> tuple[int, int]:
    """How many of `last` have no partner before them, and how many of `first` none after them."""
    before = open_ = 0
    for character in text:
        if character == first:
            open_ += 1
        elif character == last and open_:
            open_ -= 1
        elif character == last:
            before += 1
    return before, open_


def _balanced(text: str, first: str, last: str) -> bool:
    return _without_partner(text, first, last) == (0, 0)
