"""Moves the cuts between captions to where a text can be cut: "asked for | a punishment", not "asked for a |".

Which words of a translation go with which Arabic word is learned from a few thousand verses. For light words such as
"and" or "of" that is little more than noise, and a cut that follows it may fall inside a phrase. The text itself says
better where it can be cut. Three repairs do that, one after the other, for every division.
"""

import re
from collections.abc import Callable, Sequence

from projectq_engine.rendering.dividing import Cuts, Stretch, best
from projectq_engine.rendering.sources import CLOSES, ENDS_CLAUSE, ENDS_SENTENCE, STOPS, Kinds, Known, Source, has_word

_OPENING_MARKS = re.compile(r"[(\[«“\"‘']+")
_EXCLAIMS = re.compile(r"![\"”')\]]*$")

_CLEAR = 0.4
"""So much more one side must explain a word than the other before it moves for that alone."""
_CLEAR_LEFT = 0.5
"""The same for a word that moves together with the one that hangs on it."""
_SAID = 0.0
"""A word that is explained this well by the caption it stands in stays there."""
_SAID_THROUGH = 0.5
"""The same for `Known.through`."""


def repaired(source: Source, known: Known, parts: Sequence[Stretch], cuts: Cuts) -> Cuts:
    cuts = after_no_bound_word(source, known, parts, cuts)
    cuts = at_clauses(source.kinds, known, parts, cuts)
    return outside_phrases(known, parts, cuts)


def ends_clause(token: str) -> bool:
    return bool(ENDS_CLAUSE.search(token) or STOPS.search(token))


def _ends_sentence(token: str) -> bool:
    return bool(ENDS_SENTENCE.search(token))


def after_no_bound_word(source: Source, known: Known, parts: Sequence[Stretch], cuts: Cuts) -> Cuts:
    """No caption ends on a word that belongs to the next one, or begins with one that belongs to the last one."""
    cuts = list(cuts)
    for n in range(1, len(parts)):
        if (parts[n - 1].shown or parts[n].shown) and 0 < cuts[n] < len(known.tokens):
            cuts[n] = _Edge(source, known, parts, cuts, n).moved()
    return cuts


class _Edge:
    """One cut, between two stretches of which a caption shows at least one."""

    def __init__(self, source: Source, known: Known, parts: Sequence[Stretch], cuts: Cuts, n: int) -> None:
        self._source, self._known, self._kinds = source, known, source.kinds
        self._before, self._after = parts[n - 1], parts[n]
        self._low, self._at, self._high = cuts[n - 1], cuts[n], cuts[n + 1]
        meaning = known.meaning[self._before.words[-1]]
        self._last_meaning = meaning[-1] if meaning else None
        """How the last Arabic word before the cut ends, word by word."""

    def moved(self) -> int:
        if self._before.shown:
            self._drop_bound_words()
            self._drop_opening()
        self._skip_closing()
        self._take_back()
        self._skip_closing()
        tokens, kinds = self._known.tokens, self._kinds
        while (
            self._at < self._high - 1
            and _ends_sentence(tokens[self._at])
            and not ends_clause(tokens[self._at - 1])
            and self._known.letters[self._at] in kinds.cannot_start
        ):
            self._at += 1  # the last word of a sentence that the caption before is in the middle of
        if self._before.shown and self._after.shown:
            self._finish_sentence()
        return self._at

    def _worth(self, token: int) -> tuple[float, float, float, float]:
        """How well it is explained by the words before the cut and by those after it; the same in the other way."""
        explained, through = self._known.explained[token], self._known.through[token]
        before, after = self._before.words, self._after.words
        return best(explained, before), best(explained, after), best(through, before), best(through, after)

    def _said_before(self, token: int) -> bool:
        before, after, through_before, through_after = self._worth(token)
        return (before >= _SAID and before >= after) or (
            through_before >= _SAID_THROUGH and through_before >= through_after
        )

    def _drop_bound_words(self) -> None:
        known, tokens = self._known, self._known.tokens
        while self._at > self._low + 1:
            token = self._at - 1
            if ends_clause(tokens[token]) or CLOSES.match(tokens[token]):
                return
            bound = known.letters[token] in self._kinds.cannot_end
            if bound or _ends_sentence(tokens[token - 1]):
                # An article or a preposition cannot stay, whatever the Arabic says.
                fixed = known.letters[token] in self._kinds.never_ends
                if not fixed and (self._said_before(token) or known.key[token] == self._last_meaning):
                    return
            elif ends_clause(tokens[token - 1]) and not known.light[token]:  # a clause begins with it: "..., male"
                before, after, through_before, through_after = self._worth(token)
                more, more_through = after - before, through_after - through_before
                if not (more >= _CLEAR and more_through >= -_CLEAR or more_through >= _CLEAR and more >= -_CLEAR):
                    return
            else:
                return
            self._at -= 1

    def _drop_opening(self) -> None:
        """A clause that has just begun and has said nothing yet: "... scatter: it is | Allah who prevails"."""
        known, tokens = self._known, self._known.tokens
        first = self._at - 1
        while first > self._low and not ends_clause(tokens[first - 1]):
            first -= 1
        opening = range(first, self._at)
        if first <= self._low or not 0 < len(opening) <= 3 or ends_clause(tokens[self._at - 1]):
            return
        bracket = self._source.brackets[0] if self._source.brackets else None
        if not all(known.light[token] or bracket and tokens[token].startswith(bracket) for token in opening):
            return
        if known.key[opening[-1]] != self._last_meaning and not any(self._said_before(token) for token in opening):
            self._at = first

    def _skip_closing(self) -> None:
        while self._at < self._high - 1 and CLOSES.match(self._known.tokens[self._at]):
            self._at += 1

    def _hangs(self) -> bool:
        """The caption would begin with a word that belongs to the one before it."""
        return self._at < self._high - 1 and self._known.attaches[self._at]

    def _take_back(self) -> None:
        known, tokens, auxiliary = self._known, self._known.tokens, self._kinds.auxiliary
        rest = range(self._at, self._high)
        if (
            self._before.shown
            and self._at - 1 > self._low
            and rest
            and known.letters[self._at] in auxiliary
            and all(known.letters[token] in auxiliary or not has_word(tokens[token]) for token in rest)
        ):
            self._at = self._high  # it would hold nothing else
        while self._hangs():
            if not (known.letters[self._at] in auxiliary and self._at - 1 > self._low):
                before, after, through_before, through_after = self._worth(self._at)
                if (after >= _SAID and after > before) or (
                    through_after >= _SAID_THROUGH and through_after > through_before
                ):
                    break
            self._at += 1
        # It stayed, because the words after the cut say it. Then the word it hangs on comes too.
        if (
            self._before.shown
            and any(known.meaning)
            and self._at - 1 > self._low
            and self._hangs()
            and not ends_clause(tokens[self._at - 1])
            and not CLOSES.match(tokens[self._at - 1])
            and known.letters[self._at - 1] not in self._kinds.cannot_start
        ):
            before, after, through_before, through_after = self._worth(self._at - 1)
            more, more_through = after - before, through_after - through_before
            if max(more, more_through) >= _CLEAR_LEFT and min(more, more_through) >= -_CLEAR:
                self._at -= 1

    def _finish_sentence(self) -> None:
        """The last words of a sentence, three at most, go to the caption that has the rest of it."""
        known, tokens = self._known, self._known.tokens
        if not self._low + 1 < self._at < self._high - 1:
            return
        if ends_clause(tokens[self._at - 1]) or CLOSES.match(tokens[self._at - 1]):
            return
        last = self._at
        while last < self._high - 1 and last - self._at < 2 and not _ends_sentence(tokens[last]):
            last += 1
        if not _ends_sentence(tokens[last]) or last >= self._high - 1 or _EXCLAIMS.search(tokens[last]):
            return  # "Lo!" is no end: it opens the next clause
        content = [n for n in range(self._at, last + 1) if known.letters[n] and not known.light[n]]
        means: Callable[[int, range], bool] = lambda n, words: any(known.key[n] in known.meaning[i] for i in words)  # noqa: E731
        before, after = self._before.words, self._after.words
        theirs = (
            any(known.meaning)
            and bool(content)
            and all(means(n, after) and not means(n, before) for n in content)
            and not all(means(n, range(before.stop)) for n in content)
        )
        if not theirs:
            self._at = last + 1


_CLAUSE_REACH = 4
_STAYS = -1.0
_STAYS_BY = 1.5
"""A token stays where it is when a word there explains it at least so well, and by so much better than any of the
other caption."""


def at_clauses(kinds: Kinds, known: Known, parts: Sequence[Stretch], cuts: Cuts) -> Cuts:
    """A cut inside a clause goes to the nearest end of one, unless something reliable speaks against it."""
    cuts = list(cuts)
    tokens = known.tokens

    def between_clauses(at: int) -> bool:
        return (
            0 < at < len(tokens)
            and known.depth[at] == 0
            and known.strength[at] < 2
            and not CLOSES.match(tokens[at])
            and (ends_clause(tokens[at - 1]) or known.joins[at])
            and known.letters[at - 1] not in kinds.cannot_end
        )

    for n in range(1, len(parts)):
        low, at, high = cuts[n - 1 : n + 2]
        if not (parts[n - 1].shown and parts[n].shown and low < at < high and at < len(tokens)):
            continue
        if not between_clauses(at):
            near = range(max(low + 1, at - _CLAUSE_REACH), min(high - 1, at + _CLAUSE_REACH) + 1)
            ends = [other for other in near if other != at and between_clauses(other)]
            if ends:
                to = min(ends, key=lambda other: (abs(other - at), not ends_clause(tokens[other - 1])))
                if not _held(known, parts[n - 1].words, parts[n].words, at, to):
                    cuts[n] = at = to
        verb = known.object_of[at]
        if low + 1 < at < high - 1 and low <= verb < at and not ends_clause(tokens[at - 1]):
            cuts[n] = at + 1  # "redeem | himself": in Arabic the object is part of the verb
    return cuts


def _held(known: Known, before: range, after: range, at: int, to: int) -> bool:
    """Whether the tokens between `at` and `to` belong where they are."""
    old, new = (before, after) if to < at else (after, before)
    lead = known.word_leads[after.start]  # the Arabic begins with an "and" or a "to": so does the caption
    if lead and known.leads[at] == lead != known.leads[to]:
        return True
    moving = range(min(at, to), max(at, to))
    of_old = {key for word in old for key in known.meaning[word]}
    of_new = {key for word in new for key in known.meaning[word]}
    if sum(known.key[n] in of_old - of_new for n in moving) > sum(known.key[n] in of_new - of_old for n in moving):
        return True

    def explained(token: int, words: range) -> float:
        row = known.explained[token]
        reliable = (row[w] for w in words if known.often[w] or known.key[token] in known.meaning[w])
        return max(reliable, default=-9.0)

    return any(
        not known.light[n]
        and known.key[n] != 0
        and explained(n, old) >= _STAYS
        and explained(n, old) - explained(n, new) >= _STAYS_BY
        for n in moving
    )


_PHRASE_REACH = 6
_PER_STEP = 0.15


def outside_phrases(known: Known, parts: Sequence[Stretch], cuts: Cuts) -> Cuts:
    """The last word: a cut between two words that are closely bound goes to the best place near it where none are."""
    cuts = list(cuts)
    tokens = known.tokens

    def worth(token: int, part: Stretch) -> float:
        # Only words with a content count: what is learned of the others is noise.
        if known.light[token] or not known.key[token] or known.grammar[token]:
            return 0.0
        return best(known.explained[token], part.words)

    for n in range(1, len(parts)):
        before, after = parts[n - 1], parts[n]
        low, at, high = cuts[n - 1 : n + 2]
        if not (before.shown or after.shown) or not 0 < at < len(tokens) or known.strength[at] < 2:
            continue
        found = []
        for to in range(max(low, at - _PHRASE_REACH), min(high, at + _PHRASE_REACH) + 1):
            if to == at or not 0 < to < len(tokens) or known.strength[to] >= 2:
                continue
            if CLOSES.match(tokens[to]) or _OPENING_MARKS.fullmatch(tokens[to - 1]):
                continue
            if (to == low and before.shown) or (to == high and after.shown):
                continue  # it would leave a caption without text
            if to > at:
                gain = sum(worth(token, before) - worth(token, after) for token in range(at, to))
            else:
                gain = sum(worth(token, after) - worth(token, before) for token in range(to, at))
            found.append((gain - _PER_STEP * abs(to - at), -abs(to - at), to))
        if found:
            cuts[n] = max(found)[2]
    return cuts
