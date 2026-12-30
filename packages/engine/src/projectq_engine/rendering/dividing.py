"""Divides the translation of one verse among the captions that show it.

The verse is cut into stretches of words: those of a caption, and between them those that no caption shows. Each one
gets a run of the translation's tokens, in the same order. So a division is a list of cuts: stretch n has the tokens
from cuts[n] up to cuts[n + 1].

There are two readings. One goes along with the Arabic word by word (`in_order`); it was computed beforehand, and is
right wherever the translator kept that order. The other one (`_free`) leaves the order inside a stretch free. It is
taken only at the places where it explains the translation clearly better.
"""

from collections.abc import Sequence
from itertools import pairwise
from typing import NamedTuple

from projectq_engine.rendering.sources import CLOSES, ENDS_CLAUSE, ENDS_CLAUSE_IN_BRACKETS, Kinds, Known

Cuts = list[int]


class Stretch(NamedTuple):
    words: range
    """Of the verse, from 0."""
    shown: bool
    """Whether a caption shows it."""


def stretches(count: int, blocks: Sequence[range]) -> list[Stretch]:
    """The whole verse. blocks: the words of each caption, in their order, none in two of them."""
    found, at = [], 0
    for block in blocks:
        if block.start > at:
            found.append(Stretch(range(at, block.start), False))
        found.append(Stretch(block, True))
        at = block.stop
    if at < count:
        found.append(Stretch(range(at, count), False))
    return found


def of_captions(parts: Sequence[Stretch]) -> list[int]:
    """Which stretches are those of the captions."""
    return [n for n, part in enumerate(parts) if part.shown]


def along(ends: Sequence[int], words: range) -> range:
    """The tokens of these words, where each word has all from the end of the last one up to its own."""
    return range(ends[words.start - 1] if words.start else 0, ends[words.stop - 1])


def in_order(known: Known, words: range) -> range:
    """The tokens of these words in the reading that keeps the Arabic order. It may be empty."""
    return along(known.ends, words)


def all_in_order(known: Known, parts: Sequence[Stretch]) -> Cuts:
    """The same reading as cuts."""
    return [0, *(known.ends[part.words.stop - 1] for part in parts)]


def text(known: Known, start: int, end: int) -> str:
    return " ".join(known.tokens[start:end])


def texts(known: Known, parts: Sequence[Stretch], cuts: Cuts) -> list[str]:
    """What each caption gets."""
    return [text(known, *between) for part, between in zip(parts, pairwise(cuts), strict=True) if part.shown]


def best(row: list[float], words: range) -> float:
    return max(row[words.start : words.stop])


# How well a division is judged. The numbers were found on the captions of human editors, and by reading (engine1-fork,
# docs/ISSUES.md).
_AFTER_PUNCTUATION = 0.8 * 2.0
"""A cut where the translator has a comma or a full stop."""
_AFTER_BOUND_WORD = -2.6
"""One after "the" or "of"."""
_BEFORE_OPENING = 1.0
"""One where a clause begins."""
_AFTER_LIGHT_WORD = -2.6 * 0.4
_INSIDE_BRACKETS = -1.5
_BEFORE_CLOSING = -0.6
"""One before a piece of writing that belongs to the word before it."""
_INSIDE_PHRASE = {0: 0.0, 1: -0.6, 2: -4.0}
"""By how closely both sides are bound."""
_CAPTION_WITHOUT_TEXT = -4.0
_REST_WITHOUT_TEXT = -0.2
_LONGEST = 60
"""Tokens of one stretch."""
_CLEARLY = 3.0
"""By so much the free reading must be the better one."""
_BELONGS = 1.5
"""A token that a word explains this well is not taken from its caption."""
_NEARLY = 1.0
"""Words that explain a token this much less than the best one may be its word just as well."""
_NEVER = -1e18


class _Judge:
    """What a run of tokens is worth in a stretch."""

    def __init__(self, known: Known, kinds: Kinds, parts: Sequence[Stretch]) -> None:
        self._parts = parts
        tokens, count = len(known.tokens), len(known.ends)
        self._cut = [_worth_of_cut(known, kinds, at) for at in range(tokens + 1)]
        self._sums = []
        """For each stretch, what the first tokens are worth in it together."""
        for part in parts:
            sums = [0.0]
            for n, row in enumerate(known.explained):
                # A word said twice in a verse belongs to the nearer one: hence what it costs to stand elsewhere.
                sums.append(sums[-1] + max(row[i] - abs((i + 0.5) / count - (n + 0.5) / tokens) for i in part.words))
            self._sums.append(sums)

    def __call__(self, n: int, start: int, end: int) -> float:
        sums = self._sums[n]
        worth = sums[end] - sums[start] + (self._cut[start] if n else 0.0)
        if start == end:
            worth += _CAPTION_WITHOUT_TEXT if self._parts[n].shown else _REST_WITHOUT_TEXT
        return worth


def _worth_of_cut(known: Known, kinds: Kinds, at: int) -> float:
    if not 0 < at < len(known.tokens):
        return 0.0
    before, worth = known.tokens[at - 1], 0.0
    if ENDS_CLAUSE.search(before) or ENDS_CLAUSE_IN_BRACKETS.search(before):
        worth += _AFTER_PUNCTUATION
    elif known.letters[at - 1] in kinds.cannot_end:
        worth += _AFTER_BOUND_WORD
    elif known.letters[at] in kinds.opens:
        worth += _BEFORE_OPENING
    elif known.light[at - 1]:
        worth += _AFTER_LIGHT_WORD
    if known.depth[at] > 0:
        worth += _INSIDE_BRACKETS
    if CLOSES.match(known.tokens[at]):
        worth += _BEFORE_CLOSING
    return worth + _INSIDE_PHRASE[known.strength[at]]


def _free(judge: _Judge, parts: Sequence[Stretch], tokens: int) -> Cuts:
    """The best division when the order counts between the stretches only."""
    reached = [0.0] + [_NEVER] * tokens
    from_: list[list[int]] = []
    for n in range(len(parts)):
        after, came = [_NEVER] * (tokens + 1), [0] * (tokens + 1)
        last = n == len(parts) - 1
        for start, so_far in enumerate(reached):
            if so_far == _NEVER:
                continue
            for end in range(tokens if last else start, min(tokens, start + _LONGEST) + 1):
                worth = so_far + judge(n, start, end)
                if worth > after[end]:
                    after[end], came[end] = worth, start
        reached = after
        from_.append(came)
    # A last stretch that cannot reach the end, because the rest is longer than any may be, leaves all of them empty.
    cuts = [tokens if reached[tokens] > _NEVER else 0]
    for came in reversed(from_):
        cuts.append(came[cuts[-1]])
    return cuts[::-1]


def divided(known: Known, kinds: Kinds, parts: Sequence[Stretch]) -> Cuts:
    """The reading in the Arabic order, with the free one at the places where that is clearly better."""
    judge = _Judge(known, kinds, parts)
    free = _free(judge, parts, len(known.tokens))
    ordered = all_in_order(known, parts)
    if any(a > b for a, b in pairwise(ordered)):
        return free
    taken, at = list(ordered), 1
    while at < len(parts):
        if free[at] == ordered[at]:
            at += 1
            continue
        first = at  # of neighbouring cuts that differ: they are taken together or not at all
        while at < len(parts) and free[at] != ordered[at]:
            at += 1
        trial = [*ordered[:first], *free[first:at], *ordered[at:]]
        touched = range(first - 1, at)
        gain = sum(judge(n, trial[n], trial[n + 1]) - judge(n, ordered[n], ordered[n + 1]) for n in touched)
        shown = [n for n in touched if parts[n].shown]
        fills = any(ordered[n] == ordered[n + 1] for n in shown) and not any(trial[n] == trial[n + 1] for n in shown)
        if (gain >= _CLEARLY or fills) and _harmless(known, parts, ordered, trial, touched, fills):
            taken[first:at] = free[first:at]
    return taken if _no_caption_lost(parts, ordered, taken) else ordered


def _harmless(known: Known, parts: Sequence[Stretch], ordered: Cuts, trial: Cuts, touched: range, fills: bool) -> bool:
    """Two things must not happen to a caption, however much better the whole gets: it does not lose a token that only
    its own words explain (unless that gives a caption its first text), and it takes none from words that nobody shows,
    unless its own words say it."""
    owner = {token: n for n, (a, b) in enumerate(pairwise(ordered)) for token in range(a, b)}
    for n in touched:
        words, shown = parts[n]
        if not shown:
            continue
        old, new = set(range(ordered[n], ordered[n + 1])), set(range(trial[n], trial[n + 1]))
        if trial[n] == trial[n + 1] and ordered[n + 1] > ordered[n]:
            return False
        for token in old ^ new:
            if not known.says(token):
                continue
            row = known.explained[token]
            if token in new:
                # The last tokens of a few verses have no owner while the last word is not recited (`Known.ends`).
                if not parts[owner.get(token, n)].shown and best(row, words) <= 0.0:
                    return False
            elif not fills and best(row, words) >= _BELONGS:
                near = max(row) - _NEARLY
                if all(i in words for i, value in enumerate(row) if value >= near):
                    return False
    return True


def _no_caption_lost(parts: Sequence[Stretch], ordered: Cuts, taken: Cuts) -> bool:
    """None lost all of its text, and none of several words was left with a single token. In the few verses whose last
    tokens go with no word (`Known.ends`) a cut may go past the next one: that caption has less than none."""
    for n, part in enumerate(parts):
        had, has = ordered[n + 1] - ordered[n], taken[n + 1] - taken[n]
        if part.shown and (has <= 0 < had or len(part.words) > 1 and has <= 1 and had >= 2):
            return False
    return True
