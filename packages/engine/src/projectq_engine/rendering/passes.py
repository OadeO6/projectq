"""The text of every caption, from all captions of a recitation together.

A verse is divided for one pass at a time: its captions one after the other, until the reciter goes back or leaves it.
Then what a caption shows ends where the next one begins. When some words are recited again, their text is that of the
first time.
"""

import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from itertools import chain, pairwise
from typing import NamedTuple

from projectq_engine.quran import Verse
from projectq_engine.rendering.dividing import (
    Cuts,
    Stretch,
    all_in_order,
    divided,
    in_order,
    of_captions,
    stretches,
    text,
    texts,
)
from projectq_engine.rendering.edges import ends_clause, repaired
from projectq_engine.rendering.lone import SAID_ELSEWHERE, own_text, shared
from projectq_engine.rendering.marks import closed
from projectq_engine.rendering.sources import Known, Source, has_word, letters


class Part(NamedTuple):
    """Words of one verse, one after the other."""

    verse: Verse
    words: range
    """From 0."""


Caption = Sequence[Part]
"""Nearly always one part. More when it goes on into the next verse. An opening formula has none."""


class _Piece(NamedTuple):
    """One part of a caption, in a pass."""

    caption: int
    part: int
    words: range


Pass = list[_Piece]


def caption_texts(source: Source, captions: Sequence[Caption]) -> list[str]:
    """For each caption, what the Source says for its words; "" for a formula."""
    found = [_by_itself(source, caption) if caption else "" for caption in captions]
    pieces: dict[tuple[int, int], str] = {}
    for verse, passes in passes_of(captions).items():
        pieces |= _of_verse(source, verse, passes, captions, found)
    for n, caption in enumerate(captions):
        own = [pieces[n, k] for k in range(len(caption)) if (n, k) in pieces]
        if caption and len(own) == len(caption):
            found[n] = closed(source, " ".join(own), [part.verse for part in caption])
    return found


def passes_of(captions: Sequence[Caption]) -> dict[Verse, list[Pass]]:
    """How often each verse is recited, and in which captions: a new pass begins where the reciter goes back."""
    found: defaultdict[Verse, list[Pass]] = defaultdict(list)
    now: Verse | None = None
    reached = 0
    for n, caption in enumerate(captions):
        if not caption:
            now = None
        for k, (verse, words) in enumerate(caption):
            if verse != now or words.start < reached:
                found[verse].append([])
            found[verse][-1].append(_Piece(n, k, words))
            now, reached = verse, words.stop
    return found


def _by_itself(source: Source, caption: Caption) -> str:
    """The text of one caption without a look at the others: what stands when a pass is divided no other way."""
    found = []
    for verse, words in caption:
        known = source.known(verse)
        run = _with_text(known.recited_to(len(known.ends)), words)  # the words around these are said as well
        found.append(text(known, run.start, run.stop))
    return closed(source, " ".join(found), [part.verse for part in caption])


def _with_text(known: Known, words: range) -> range:
    """Their tokens. Words that have none are said together with others: then those of the fewest words around them."""
    wider = chain(
        (range(start, words.stop) for start in range(words.start, -1, -1)),
        (range(words.start, stop) for stop in range(words.stop + 1, len(known.ends) + 1)),
    )
    return next(filter(None, (in_order(known, some) for some in wider)), range(0))


def _of_verse(
    source: Source, verse: Verse, passes: list[Pass], captions: Sequence[Caption], alone: Sequence[str]
) -> dict[tuple[int, int], str]:
    """Texts for the parts of captions, by caption and part. A part that is missing keeps the one of `alone`."""
    known = source.known(verse)
    runs: dict[range, tuple[int, int]] = {}
    said: dict[range, str | None] = {}
    """What some words got when they were recited first. None: that of `alone`."""
    found = {}
    for one in passes:
        settled = {n: runs[shown.words] for n, shown in enumerate(one) if shown.words in runs}
        division = _divide(source, known, [shown.words for shown in one], settled)
        changed = division.changed
        for (caption, part, words), piece, run in zip(one, division.texts, division.runs, strict=True):
            runs.setdefault(words, run)
            if words in said:
                changed = True
            else:
                said[words] = piece if changed else None
            if (first := said[words]) is not None:
                found[caption, part] = first
    if len(passes) > 1:
        found |= _in_one(source, known, passes, captions, alone, found)
    return found


class _Division(NamedTuple):
    texts: list[str]
    runs: list[tuple[int, int]]
    """The tokens of each caption."""
    changed: bool
    """Whether any text is not that of the reading in the Arabic order."""


def _divide(source: Source, known: Known, blocks: Sequence[range], settled: dict[int, tuple[int, int]]) -> _Division:
    """settled: captions, by their place, that keep the tokens they once got. Their neighbours take what is left."""
    known = known.recited_to(blocks[-1].stop)
    parts = stretches(len(known.ends), blocks)
    ordered = all_in_order(known, parts)
    first = divided(known, source.kinds, parts)
    cuts = _with_settled(parts, repaired(source, known, parts, first), settled)
    changed = first != ordered or texts(known, parts, cuts) != texts(known, parts, ordered)
    filled = shared(known, source.kinds, parts, cuts, settled)
    changed = changed or filled != cuts
    found = texts(known, parts, filled)
    for n, words in enumerate(blocks):
        if not has_word(found[n]):
            found[n], changed = own_text(known, words), True
    runs = [run for run, part in zip(pairwise(filled), parts, strict=True) if part.shown]
    return _Division(found, runs, changed)


def _with_settled(parts: Sequence[Stretch], cuts: Cuts, settled: dict[int, tuple[int, int]]) -> Cuts:
    shown = of_captions(parts)
    for place, (start, end) in settled.items():
        n = shown[place]
        trial = [*cuts[:n], start, end, *cuts[n + 2 :]]
        if all(a <= b for a, b in pairwise(trial)):
            cuts = trial
    return cuts


def _in_one(
    source: Source,
    known: Known,
    passes: list[Pass],
    captions: Sequence[Caption],
    alone: Sequence[str],
    found: dict[tuple[int, int], str],
) -> dict[tuple[int, int], str]:
    """A verse that is recited in several passes, divided once for all of them, where that reads better. The first pass
    alone may give a caption the text of words that only a later one recites."""
    every = [shown for one in passes for shown in one]
    blocks = sorted({shown.words for shown in every}, key=lambda words: (words.start, words.stop))
    if any(a.stop > b.start for a, b in pairwise(blocks)) or any(len(captions[s.caption]) > 1 for s in every):
        return {}
    division = _divide(source, known, blocks, {})
    if not division.changed:
        return {}
    once = dict(zip(blocks, division.texts, strict=True))
    old = [[found.get((s.caption, s.part)) or alone[s.caption] for s in one] for one in passes]
    if flaws(source, [[once[s.words] for s in one] for one in passes]) >= flaws(source, old):
        return {}
    return {(s.caption, s.part): once[s.words] for s in every}


def flaws(source: Source, passes: list[list[str]]) -> int:
    """What a reader stumbles over: a caption without a word, or with none that says anything; one that breaks off
    after "the", or begins with a word that belongs to the last one; a word that is shown twice."""
    kinds, count = source.kinds, 0
    for one in passes:
        times: Counter[str] = Counter()
        for shown in one:
            tokens = shown.split()
            if not tokens:
                count += 1
            if not tokens or shown.strip() == SAID_ELSEWHERE:
                continue
            content = [token for token in tokens if re.search(r"\w", token) and not kinds.is_light(letters(token))]
            if not content:
                count += 2
            if len(tokens) >= 2:
                count += not ends_clause(tokens[-1]) and letters(tokens[-1]) in kinds.cannot_end
                count += letters(tokens[0]) in kinds.cannot_start
            times.update({letters(token) for token in content if len(letters(token)) >= 3})
        count += 2 * sum(n - 1 for n in times.values())
    return count
