"""Verses made up for the tests of render, without a folder of Sources.

A verse is written as its translation. After a token, "/2" says that the numbers give it to the Arabic word 2, counted
from 0: "In/0 the name/0 of Allah/1". A "|" is a cut between two captions.
"""

from collections.abc import Sequence
from typing import Any

from projectq_engine.quran import Verse
from projectq_engine.rendering.passes import Part, caption_texts
from projectq_engine.rendering.sources import Kinds, Known, Source, letters

KINDS = Kinds(
    cannot_end=frozenset("the a of and to in it is but who our".split()),
    cannot_start=frozenset("ko hai ne mein".split()),
    opens=frozenset("and but who when".split()),
    light=frozenset("the a of and to in it is but who with our them ko hai ne mein".split()),
    never_ends=frozenset("the a of to in our".split()),
    auxiliary=frozenset("hai ne".split()),
)


def verse(text: str, count: int = 0, **more: Any) -> Known:
    """count: how many Arabic words there are, when the last ones have no token."""
    written = [part.partition("/") for part in text.split() if part != "|"]
    tokens = [token for token, _, _ in written]
    homes = [int(home) if home else None for _, _, home in written]
    count = count or 1 + max(home for home in homes if home is not None)
    ends, at = [], 0
    for word in range(count):
        at = max([at, *(n + 1 for n, home in enumerate(homes) if home == word)])
        ends.append(at)
    ends[-1] = len(tokens)
    names = [letters(token) for token in tokens]
    keys = {name: n + 1 for n, name in enumerate(dict.fromkeys(filter(None, names)))}
    depth = [0]
    for token in tokens:
        depth.append(depth[-1] + token.count("(") - token.count(")"))
    made: dict[str, Any] = {
        "tokens": tokens,
        "explained": [[3.0 if word == home else -0.5 for word in range(count)] for home in homes],
        "through": [[-1.5] * count for _ in tokens],
        "key": [keys.get(name, 0) for name in names],
        "meaning": [[] for _ in range(count)],
        "ends": ends,
        "inner": list(range(1, count + 1)),
        "strength": [0] * (len(tokens) + 1),
        "joins": [False] * len(tokens),
        "attaches": [name in KINDS.cannot_start for name in names],
        "object_of": [-1] * len(tokens),
        "grammar": [False] * len(tokens),
        "leads": [0] * len(tokens),
        "word_leads": [0] * count,
        "often": [True] * count,
        "light": [not name or name in KINDS.light for name in names],
        "letters": names,
        "depth": depth,
    }
    return Known(**(made | more))


class Made(Source):
    """A Source of a few verses, without a folder."""

    def __init__(
        self,
        verses: dict[Verse, Known],
        brackets: tuple[str, str] | None = ("(", ")"),
        quotes: Sequence[tuple[str, str]] = (),
    ) -> None:
        self.kinds, self.brackets, self.quotes = KINDS, brackets, list(quotes)
        self.texts = {name: " ".join(known.tokens) for name, known in verses.items()}
        self.known = verses.__getitem__  # type: ignore[assignment]


def recite(
    known: Known | dict[Verse, Known], *captions: Sequence[tuple[int, int]] | tuple[int, int] | None
) -> list[str]:
    """captions: first and last word of verse 1:1. A list has one for each verse; None is a formula."""
    verses = known if isinstance(known, dict) else {(1, 1): known}
    said = []
    for caption in captions:
        of_verses = [] if caption is None else [caption] if isinstance(caption, tuple) else caption
        said.append([Part((1, n + 1), range(run[0], run[1] + 1)) for n, run in enumerate(of_verses)])
    return caption_texts(Made(verses), said)
