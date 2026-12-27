"""Reads the main model's numbers as if only some verses existed: the most likely way through a network of their words.

The way goes through the verses letter by letter, and may leave them at any time (for what is not the Quran, or was not
understood) and come back at the beginning of any word. So a reciter who repeats, stops in a word or jumps is followed.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numba import njit
from numpy.typing import NDArray

from projectq_engine.listening.likelihood.aligned import SURE
from projectq_engine.listening.models.main import Numbers
from projectq_engine.listening.writing import NOTHING, Symbols, Writing
from projectq_engine.quran import Quran, Verse

# What it costs, as the logarithm of a likelihood. engine1-fork gives no reason for these numbers, but for ENTER: with
# it a repetition that is hardly heard is not found, and with less the search invents repetitions in noise.
_ENTER = np.float32(5.0)
"""To come back to a word."""
_LEAVE = np.float32(0.5)
_OUTSIDE = np.float32(0.35)
"""For each row outside, below its most likely symbol. So a way through words that fit is always better."""
_NO_GAP = np.float32(0.7)
"""To leave out the gap between two words, which a reciter who does not stop there leaves out too."""

# What is not tried, to save time.
_BEAM = np.float32(14.0)
"""Ways that are so much less likely than the best one are given up."""
_MOST_WAYS = 3000
_MOST_ENTRIES = 300
"""Words where the way may come back, those that fit best what follows."""
_SILENT = np.float32(-0.03)
"""The logarithm of 0.97: a row in which nothing is so likely is not the beginning of a word."""

_NEVER = np.float32(-1e9)
_AHEAD = 4


@dataclass(frozen=True)
class Network:
    """The symbols of all words of the verses and of the two formulas, one after the other, a gap after each word."""

    symbols: Symbols
    word: NDArray[np.int64]
    """For each symbol, the number of its word."""
    stops: NDArray[np.bool_]
    """The way does not go on after this symbol: the next verse is not the one that follows in the Quran."""
    starts: NDArray[np.int64]
    """Where each word begins."""
    openings: Symbols
    """The first four symbols of each word. For a shorter word, its last one again."""


def network(quran: Quran, writing: Writing, verses: Sequence[Verse]) -> Network:
    """verses: in the order of the Quran."""
    chains = [quran.numbers(verse) for verse in verses] + list(quran.formulas.values())
    symbols: list[int] = []
    word: list[int] = []
    stops: list[bool] = []
    starts, openings = [], []
    for n, chain in enumerate(chains):
        for number in chain:
            written = writing.written(number)
            starts.append(len(symbols))
            openings.append(np.pad(written, (0, _AHEAD), mode="edge")[:_AHEAD])
            symbols += [*written.tolist(), writing.gap]
            word += [number] * (len(written) + 1)
        goes_on = n + 1 < len(verses) and chains[n + 1][0] == chain[-1] + 1
        stops += [False] * (len(symbols) - len(stops))
        stops[-1] = not goes_on
    return Network(
        np.array(symbols, np.int32),
        np.array(word, np.int64),
        np.array(stops, bool),
        np.array(starts, np.int64),
        np.array(openings, np.int32),
    )


@dataclass(frozen=True)
class Said:
    """A word on the way, with the first and the last row in which one of its symbols is sure (or in which there is one
    at all, if none is sure)."""

    number: int
    first: int
    last: int


@dataclass(frozen=True)
class Stretch:
    """What the way went through before it left the verses again."""

    words: list[Said]
    first: int
    last: int


def search(net: Network, writing: Writing, numbers: Numbers, paused: NDArray[np.bool_]) -> list[Stretch]:
    """paused: rows in which the reciter pauses. There the way is outside or between two words."""
    gaps = net.symbols == writing.gap
    before_gap = np.append(gaps[1:], False)
    last = np.zeros(len(gaps), bool)
    last[-1] = True
    states = _way(
        np.ascontiguousarray(numbers, dtype=np.float32),
        net.symbols,
        net.stops,
        before_gap & ~net.stops,
        gaps | before_gap | last,
        net.starts,
        net.openings,
        paused,
    )
    return _stretches(net, writing, numbers, states)


def _stretches(net: Network, writing: Writing, numbers: Numbers, states: NDArray[np.int64]) -> list[Stretch]:
    stretches = []
    inside = np.concatenate(([False], states >= 0, [False]))
    edges = np.flatnonzero(inside[1:] != inside[:-1])
    for first, end in zip(edges[::2].tolist(), edges[1::2].tolist(), strict=True):
        rows_of: dict[int, tuple[list[int], list[int]]] = {}  # the way only goes on, so it comes to a word once
        for row in range(first, end):
            position, nothing = divmod(int(states[row]), 2)
            symbol = net.symbols[position]
            if not nothing and symbol != writing.gap:
                rows, sure = rows_of.setdefault(int(net.word[position]), ([], []))
                rows.append(row)
                if numbers[row, symbol] > SURE:
                    sure.append(row)
        words = [Said(number, (sure or rows)[0], (sure or rows)[-1]) for number, (rows, sure) in rows_of.items()]
        if words:
            stretches.append(Stretch(words, first, end - 1))
    return stretches


@njit(cache=True)
def _way(numbers, symbols, stops, before_gap, may_pause, starts, openings, paused):  # type: ignore[no-untyped-def]
    """The Viterbi algorithm. A state is twice the position of a symbol, plus 1 for "nothing" after it; -1 is outside.
    For each row, the state of the best way."""
    rows, kinds, count = numbers.shape[0], numbers.shape[1], symbols.shape[0]
    score = np.full(2 * count, _NEVER, np.float32)
    came = np.zeros(2 * count, np.int32)
    seen = np.full(2 * count, -1, np.int32)
    reached = np.zeros(5 * _MOST_WAYS + _MOST_ENTRIES + 16, np.int32)
    ways = np.zeros(0, np.int32)
    ways_score = np.zeros(0, np.float32)
    # The ways of all rows, one row after the other, each with the state before it.
    all_ways = np.zeros(rows * _MOST_WAYS, np.int32)
    all_came = np.zeros(rows * _MOST_WAYS, np.int32)
    begins = np.zeros(rows + 1, np.int64)
    outside_came = np.full(rows, -2, np.int32)
    outside = np.float32(0.0)
    fits = np.zeros(starts.shape[0], np.float32)

    for row in range(rows):
        n = 0
        most_likely = numbers[row, 0]
        for symbol in range(1, kinds):
            most_likely = max(most_likely, numbers[row, symbol])
        best, best_way = _NEVER, -1
        for i in range(ways.shape[0]):
            state, so_far = ways[i], ways_score[i]
            at, nothing = state >> 1, (state & 1) == 1
            if so_far > best:
                best, best_way = so_far, state
            here = numbers[row, NOTHING] if nothing else numbers[row, symbols[at]]
            n = _reach(state, so_far + here, state, row, score, came, seen, reached, n)
            if not nothing:
                n = _reach(state | 1, so_far + numbers[row, NOTHING], state, row, score, came, seen, reached, n)
            if at + 1 < count and not stops[at] and (nothing or symbols[at + 1] != symbols[at]):
                further = so_far + numbers[row, symbols[at + 1]]
                n = _reach((at + 1) << 1, further, state, row, score, came, seen, reached, n)
            if at + 2 < count and before_gap[at] and (nothing or symbols[at + 2] != symbols[at]):
                further = so_far + numbers[row, symbols[at + 2]] - _NO_GAP
                n = _reach((at + 2) << 1, further, state, row, score, came, seen, reached, n)

        stayed, left = outside + most_likely - _OUTSIDE, best - _LEAVE + most_likely - _OUTSIDE
        if best_way >= 0 and left > stayed:
            outside_now, outside_came[row] = left, best_way
        else:
            outside_now, outside_came[row] = stayed, -1

        if numbers[row, NOTHING] < _SILENT:
            for w in range(starts.shape[0]):  # the first four symbols, each within the next few rows
                fits[w] = (
                    _best_of(numbers, openings[w, 0], row, row + 3)
                    + _best_of(numbers, openings[w, 1], row + 1, row + 6)
                    + _best_of(numbers, openings[w, 2], row + 2, row + 9)
                    + _best_of(numbers, openings[w, 3], row + 3, row + 12)
                )
            most = min(_MOST_ENTRIES, starts.shape[0])
            enough = np.partition(fits, starts.shape[0] - most)[starts.shape[0] - most]
            entered = 0
            for w in range(starts.shape[0]):
                if fits[w] >= enough and entered < most:
                    entered += 1
                    entry = outside - _ENTER + numbers[row, openings[w, 0]]
                    n = _reach(starts[w] << 1, entry, -1, row, score, came, seen, reached, n)

        # Only the best ways are followed further.
        highest = outside_now
        for i in range(n):
            if not paused[row] or may_pause[reached[i] >> 1]:
                highest = max(highest, score[reached[i]])
        kept, kept_score, m = np.empty(n, np.int32), np.empty(n, np.float32), 0
        for i in range(n):
            state = reached[i]
            if (not paused[row] or may_pause[state >> 1]) and score[state] >= highest - _BEAM:
                kept[m], kept_score[m] = state, score[state]
                m += 1
        if m > _MOST_WAYS:
            enough = np.partition(kept_score[:m], m - _MOST_WAYS)[m - _MOST_WAYS]
            among, m = m, 0
            for i in range(among):
                if kept_score[i] >= enough and m < _MOST_WAYS:
                    kept[m], kept_score[m] = kept[i], kept_score[i]
                    m += 1
        ways, ways_score = np.sort(kept[:m]), np.empty(m, np.float32)
        begin = begins[row]
        for i in range(m):
            ways_score[i] = score[ways[i]] - highest
            all_ways[begin + i], all_came[begin + i] = ways[i], came[ways[i]]
        begins[row + 1] = begin + m
        outside = outside_now - highest

    state, best = -1, outside
    for i in range(ways.shape[0]):
        if ways_score[i] > best:
            state, best = ways[i], ways_score[i]
    states = np.full(rows, -1, np.int64)
    for row in range(rows - 1, -1, -1):
        states[row] = state
        if state == -1:
            state = outside_came[row]
        else:
            first, end = begins[row], begins[row + 1]
            state = all_came[first + np.searchsorted(all_ways[first:end], state)]
    return states


@njit(cache=True)
def _reach(state, likely, before, row, score, came, seen, reached, n):  # type: ignore[no-untyped-def]
    """Notes a way to a state, if it is the first one or better than those before. n: how many states were reached."""
    if seen[state] != row:
        seen[state] = row
        reached[n] = state
        n += 1
    elif likely <= score[state]:
        return n
    score[state], came[state] = likely, before
    return n


@njit(cache=True)
def _best_of(numbers, symbol, first, end):  # type: ignore[no-untyped-def]
    best = _NEVER
    for row in range(first, min(end, numbers.shape[0])):
        best = max(best, numbers[row, symbol])
    return best
