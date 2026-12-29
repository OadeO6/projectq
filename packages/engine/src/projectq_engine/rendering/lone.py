"""Captions that a division left without a text of their own: the translator said their words inside a neighbour's."""

import re
from collections.abc import Container, Sequence

from projectq_engine.rendering.dividing import Cuts, Stretch, text
from projectq_engine.rendering.edges import ends_clause
from projectq_engine.rendering.sources import CLOSES, Kinds, Known, has_word

SAID_ELSEWHERE = "…"
"""What such a caption shows when nothing of the translation belongs to its words."""
_OWN = 1.0
"""A token that one of the caption's words explains this well, and no other word better, is the caption's own."""
_ENDS_SENTENCE = re.compile(r"[.?!।۔][\"”']*$")


def own_tokens(known: Known, words: range) -> range | None:
    """What the translation has of these words, wherever it stands: the tokens around the one they explain best."""

    def home(token: int) -> int:
        row = known.explained[token]
        return row.index(max(row))

    def strength(token: int) -> float:
        return max(known.explained[token][words.start : words.stop])

    found = [
        token
        for token in range(len(known.tokens))
        if known.key[token] and strength(token) >= _OWN and home(token) in words
    ]
    own = [token for token in found if not known.light[token]] or found
    if not own:
        return None
    first = last = max(own, key=strength)
    while first - 1 in own:
        first -= 1
    while last + 1 in own:
        last += 1
    beside = {words.start - 1, words.stop} & set(range(len(known.ends)))

    def of_neighbour(token: int) -> bool:
        """The noun to our adjective: "former" of "the former creation"."""
        if not 0 <= token < len(known.tokens) or not known.key[token] or known.light[token]:
            return False
        return home(token) in beside and max(known.explained[token]) >= _OWN

    if of_neighbour(last + 1):
        last += 1
    if of_neighbour(first - 1):
        first -= 1
    while last + 1 < len(known.tokens) and CLOSES.match(known.tokens[last + 1]):
        last += 1
    return range(first, last + 1)


def own_text(known: Known, words: range) -> str:
    own = own_tokens(known, words)
    return text(known, own.start, own.stop) if own else SAID_ELSEWHERE


def shared(known: Known, kinds: Kinds, parts: Sequence[Stretch], cuts: Cuts, settled: Container[int]) -> Cuts:
    """Gives a caption without text the end, or the beginning, of its neighbour's, when its own tokens are there: so
    nothing is shown twice. settled: captions whose text is not to change, by their place among those shown."""
    cuts = list(cuts)
    captions = [n for n, part in enumerate(parts) if part.shown]
    sizes = [max(1, _inner_size(known, parts[n].words)) for n in captions]
    for _ in range(8):  # one that gave may be without text itself, and get some from the next one
        moved = False
        for place in range(len(captions) - 1):
            n = captions[place]
            if captions[place + 1] != n + 1 or place in settled or place + 1 in settled:
                continue
            start, at, end = cuts[n : n + 3]
            first_empty, second_empty = _empty(known, start, at), _empty(known, at, end)
            if first_empty == second_empty or (end - at if first_empty else at - start) < 2:
                continue
            own = own_tokens(known, parts[n if first_empty else n + 1].words)
            if own is None or (own.start < at if first_empty else own.stop > at):
                continue
            fair = (end - start) * sizes[place] / (sizes[place] + sizes[place + 1])
            to = min(range(start + 1, end), key=lambda to: _cost(known, kinds, to, abs((to - start) - fair)))
            if to >= own.stop if first_empty else to <= own.start:  # its own tokens are among what it gets
                cuts[n + 1], moved = to, True
        if not moved:
            break
    return cuts


def _inner_size(known: Known, words: range) -> int:
    """How much of the inner English text these words are."""
    start = known.inner[words.start - 1] if words.start else 0
    return known.inner[words.stop - 1] - start


def _empty(known: Known, start: int, end: int) -> bool:
    return not has_word(text(known, start, end))


def _cost(known: Known, kinds: Kinds, at: int, unfair: float) -> float:
    before, after = known.tokens[at - 1], known.tokens[at]
    cost = unfair
    if not (ends_clause(before) or known.letters[at] in kinds.opens):
        cost += 1.5
    if _ENDS_SENTENCE.search(before):
        cost -= 3.0
    if not ends_clause(before) and known.letters[at - 1] in kinds.cannot_end:
        cost += 3
    if known.letters[at] in kinds.cannot_start or CLOSES.match(after):
        cost += 3
    if known.strength[at] == 2:
        cost += 4
    return cost
