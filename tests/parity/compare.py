"""Every difference between two results of one recording, each in one of two classes. No difference: the same.

- **timing only:** an end that moved a little. Harmless, whichever of the two is right.
- **structural:** anything else. A person reads it against the sound, listens, and decides (report.py).

A beginning that moved at all is structural: a caption has to appear when its first word is said. So is a text that
vanishes before its word is finished, and a caption that runs into the next one, where the reference's did not.

Every field is compared, always: no difference makes another one go unseen. Where captions hold other words or are cut
elsewhere, they cannot be compared one by one; such a group is one difference, and shows all of its captions and the
times of the words that only one side has. The words both have are compared one by one in any case.
"""

import hashlib
from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from itertools import zip_longest
from pathlib import Path
from typing import Any, Literal

import numpy as np
from projectq_contracts.recognition import Cut, Note, Recognition, Word
from pydantic import BaseModel

from tests.parity.captions import LOSES_THE_END
from tests.parity.quran import same_writing, word_at
from tests.parity.results import Result

END = 100
"""How far, in ms, an end may move and be timing only: three pictures of a video, five steps of the main model.
engine1-fork's own ends moved by up to 60 ms between two versions of ffmpeg (its docs/TIMING.md, I)."""
FRAME = 10
"""The engine measures sound in steps of this many ms."""
SAME_WORD = 1000
"""Two words of one name that begin further apart than this, in ms, are not the same word said."""
NOTE_REACH = 1500
"""A note is placed at an end of a word or a caption, or at this distance from one (engine1-fork qjson2.py)."""

COPY_HEARD = "an enhanced copy was heard"
UNEXPLAINED = "how much is unexplained"
"""A figure about the whole recording. It is another one because of something that has a place."""

Kind = Literal["timing", "structural"]
Pairs = dict[int, int]
"""Which word of the new result is which word of the reference."""
Moves = list[tuple[int, int]]
"""Ends that both results have: when, in the reference, and by how much later in the new one, in ms."""


@dataclass(frozen=True)
class Difference:
    kind: Kind
    what: str
    start: int
    end: int
    """Where to listen, in ms."""
    reference: str
    new: str

    @property
    def id(self) -> str:
        """The same as long as nothing about the difference changes: a verdict is given to it, not to a recording. It is
        made of what the report shows and of nothing else, so whoever is asked anew can see what is new."""
        return hashlib.sha256(repr(self).encode()).hexdigest()[:8]


def compare(reference: Result, new: Result) -> list[Difference]:
    a, b = reference.recognition, new.recognition
    length = max((r.duration for r in (a, b) if r), default=0)
    found = [
        Difference("structural", what, 0, length, _said(x), _said(y))
        for what, x, y in (
            ("the sound itself", reference.sound, new.sound),
            ("warnings about the file", sorted(reference.warnings), sorted(new.warnings)),
        )
        if x != y
    ]
    if reference.error != new.error:
        old, other = (r.error or _everything(r) for r in (reference, new))
        found.append(Difference("structural", "refused", 0, length, old, other))
    if b:
        found += _arabic(new)
    if a and b:
        if a.text != b.text:
            raise ValueError("the two results number their words by different editions of the text")
        pairs = _same_words(a.words, b.words)
        found += _captions(reference, new, pairs)
        found += _words(a, b, pairs)
        found += _notes(a, b, _moves(a, b, pairs))
        found += _figures(a, b, pairs)
        # Who made it is not compared, here and below, nor `break`: engine1-fork does not write it. See `breaks`.
        compared = {"made_by", "text", "words", "captions", "notes", "duration", "sound", "unexplained"}
        found += _other_fields("the result", a, b, compared, 0, length)
    if reference.made_copy != new.made_copy:  # it is made only when much of the sound was not understood
        found.append(Difference("structural", COPY_HEARD, 0, length, _copy(reference), _copy(new)))
    if not in_other_modes(reference, new):
        for which in reference.logprobs.keys() & new.logprobs.keys():
            found += _main_model(which, reference.logprobs[which], new.logprobs[which], length)
    return sorted(found, key=lambda d: (d.start, d.end, d.what))


def in_other_modes(one: Result, other: Result) -> bool:
    """A GPU and a processor never give the same numbers to the bit, so these are not compared then."""
    a, b = one.recognition, other.recognition
    return a is not None and b is not None and a.made_by.mode != b.made_by.mode


def breaks(one: Result, other: Result) -> list[float]:
    """By how much `break` is another, for each word of both where it is. No caption shows it: it says how captions may
    be cut again one day (docs/recognition-format.md)."""
    a, b = one.recognition, other.recognition
    if not a or not b:
        return []
    apart = (abs((a.words[i].break_ or 0) - (b.words[j].break_ or 0)) for i, j in _same_words(a.words, b.words).items())
    return [by for by in apart if by]


def _nearest(near: Iterable[tuple[int, int, int]]) -> Pairs:
    """From (how far apart, which of a, which of b): each at most once, the nearest first."""
    pairs: Pairs = {}
    taken: set[int] = set()
    for _, i, j in sorted(near):
        if i not in pairs and j not in taken:
            pairs[i] = j
            taken.add(j)
    return pairs


def _same_words(a: Sequence[Word], b: Sequence[Word]) -> Pairs:
    """The same place in the Quran, said at about the same moment."""
    said = defaultdict(list)
    for j, word in enumerate(b):
        said[word.ref].append(j)
    apart = ((abs(b[j].start - word.start), i, j) for i, word in enumerate(a) for j in said[word.ref])
    return _nearest(x for x in apart if x[0] <= SAME_WORD)


def _words(a: Recognition, b: Recognition, pairs: Pairs) -> Iterator[Difference]:
    """The words both have. What only one has shows in its caption."""
    for i, j in pairs.items():
        x, y = a.words[i], b.words[j]
        start, end = min(x.start, y.start), max(x.end, y.end)
        if x.start != y.start:
            shown = f"{x.ref} at {clock(x.start)}", f"{x.ref} at {clock(y.start)}"
            yield Difference("structural", "a word begins elsewhere", start, end, *shown)
        if x.end != y.end:
            shown = f"{x.ref} until {clock(x.end)}", f"{x.ref} until {clock(y.end)}"
            yield Difference(_little(x.end, y.end), "a word ends elsewhere", start, end, *shown)
        yield from _other_fields(x.ref, x, y, {"ref", "start", "end", "break_"}, start, end)


@dataclass(frozen=True)
class _Shown:
    """One caption as a viewer meets it."""

    cut: Cut
    words: Sequence[Word]
    after: int | None
    """When the next caption begins."""
    texts: dict[str, tuple[str, str]]

    @property
    def unfinished(self) -> int:
        """For how long, in ms, its last word is still being said when it is gone."""
        return max(0, self.words[-1].end - self.cut.end)

    @property
    def overlap(self) -> int:
        """For how long, in ms, it is on the screen together with the next one."""
        return 0 if self.after is None else max(0, self.cut.end - self.after)

    def __str__(self) -> str:
        others = {
            n: getattr(self.cut, n) for n in type(self.cut).model_fields.keys() - {"first", "last", "start", "end"}
        }
        told = [f"{name}: {_said(value)}" for name, value in sorted(others.items()) if value is not None]
        told += [f"vanishes {self.unfinished} ms before its last word is finished"] if self.unfinished else []
        told += [f"runs {self.overlap} ms into the next one"] if self.overlap else []
        about = f" ({'; '.join(told)})" if told else ""
        text = "".join(f" {source}: “{translation}”" for source, (_, translation) in self.texts.items())
        return f"{spoken(self.words)} from {clock(self.cut.start)} to {clock(self.cut.end)}{about}{text}"


def _shown(result: Result) -> list[_Shown]:
    assert result.recognition is not None
    r = result.recognition
    return [
        _Shown(
            c,
            r.words[c.first : c.last + 1],
            following.start if following else None,
            {source: texts[n] for source, texts in result.texts.items()},
        )
        for n, (c, following) in enumerate(zip_longest(r.captions, r.captions[1:]))
    ]


def _alone(words: Iterable[Word]) -> list[str]:
    """Words that the other result does not have, with their times: nothing else would tell of these."""
    told = ", ".join(f"{w.ref} {clock(w.start)} to {clock(w.end)}" for w in words)
    return [f"only here: {told}"] if told else []


def _everything(result: Result) -> str:
    """All of a recognition, where the other result has none."""
    assert result.recognition is not None
    r = result.recognition
    figures = f"{r.duration} ms, {r.sound} of it sound, {r.unexplained} unexplained"
    return " | ".join([*map(str, _shown(result)), *_alone(r.words), *map(_said, r.notes), figures])


def _captions(reference: Result, new: Result, pairs: Pairs) -> Iterator[Difference]:
    a, b, cut_off = _shown(reference), _shown(new), reference.of_engine1
    for left, right in _groups(a, b, pairs):
        if len(left) == len(right) == 1:
            one, other = a[left[0]], b[right[0]]
            here = [pairs.get(i) for i in range(one.cut.first, one.cut.last + 1)]
            if here == list(range(other.cut.first, other.cut.last + 1)):
                yield from _caption(one, other, cut_off)
                continue
        cuts = [a[m].cut for m in left] + [b[k].cut for k in right]
        gone = [w for m in left for i, w in _numbered(a[m]) if i not in pairs]
        come = [w for k in right for j, w in _numbered(b[k]) if j not in pairs.values()]
        sides = [*(str(a[m]) for m in left), *_alone(gone)], [*(str(b[k]) for k in right), *_alone(come)]
        what = "other words" if gone or come else "another cut"
        start, end = min(c.start for c in cuts), max(c.end for c in cuts)
        yield Difference("structural", what, start, end, *map(" | ".join, sides))


def _numbered(c: _Shown) -> Iterable[tuple[int, Word]]:
    return enumerate(c.words, c.cut.first)


def _arabic(new: Result) -> Iterator[Difference]:
    """The Arabic of a caption is not compared with the reference's: it has to be that of the caption's words."""
    for c in _shown(new):
        written = " ".join(word_at(w.ref) for w in c.words)
        for text in dict.fromkeys(arabic for arabic, _ in c.texts.values()):
            if not same_writing(text, written):
                shown = f"{spoken(c.words)}: {text or 'nothing'}"
                yield Difference("structural", "another Arabic than its words", c.cut.start, c.cut.end, written, shown)


def _groups(a: Sequence[_Shown], b: Sequence[_Shown], pairs: Pairs) -> list[tuple[list[int], list[int]]]:
    """The captions that belong together: they share a word, or stand at the same time with words only one side has."""
    in_a = {i: m for m, c in enumerate(a) for i in range(c.cut.first, c.cut.last + 1)}
    in_b = {j: k for k, c in enumerate(b) for j in range(c.cut.first, c.cut.last + 1)}
    links = {(in_a[i], in_b[j]) for i, j in pairs.items()}
    gone = {in_a[i] for i in in_a.keys() - pairs.keys()}
    come = {in_b[j] for j in in_b.keys() - set(pairs.values())}
    links |= {(m, k) for m in gone for k in come if a[m].cut.start < b[k].cut.end and b[k].cut.start < a[m].cut.end}

    group = {("a", m): {("a", m)} for m in range(len(a))} | {("b", k): {("b", k)} for k in range(len(b))}
    for m, k in links:
        together = group["a", m] | group["b", k]
        for member in together:
            group[member] = together
    apart = {id(g): g for g in group.values()}.values()
    return [(sorted(n for side, n in g if side == "a"), sorted(n for side, n in g if side == "b")) for g in apart]


def _caption(one: _Shown, other: _Shown, cut_off: bool) -> Iterator[Difference]:
    """Two captions of the same words. cut_off: the first is of an engine that loses the end of some verses."""
    x, y, words = one.cut, other.cut, spoken(one.words)
    place = min(x.start, y.start), max(x.end, y.end)
    if x.start != y.start:
        shown = f"{words} at {clock(x.start)}", f"{words} at {clock(y.start)}"
        yield Difference("structural", "a caption begins elsewhere", *place, *shown)
    # Also gone too early: it ends before the reference's, and before the reference says that the word was finished.
    earlier = y.end < x.end and y.end < one.words[-1].end
    if other.unfinished > one.unfinished or earlier:
        until = [f"{words} until {clock(c.cut.end)}, its last word {clock(c.words[-1].end)}" for c in (one, other)]
        yield Difference("structural", "a caption vanishes before its last word is finished", *place, *until)
    elif x.end != y.end:
        shown = f"{words} until {clock(x.end)}", f"{words} until {clock(y.end)}"
        yield Difference(_little(x.end, y.end), "a caption ends elsewhere", *place, *shown)
    if other.overlap > one.overlap:
        shown = f"{words}: by {one.overlap} ms", f"{words}: by {other.overlap} ms"
        yield Difference("structural", "a caption runs into the next one", *place, *shown)
    yield from _other_fields(words, x, y, {"first", "last", "start", "end"}, *place)
    for source in one.texts.keys() & other.texts.keys():
        p, q = one.texts[source][1], other.texts[source][1]
        if p != q and not (cut_off and _was_cut_off(source, one, p, q)):
            yield Difference("structural", f"another text ({source})", *place, f"{words}: {p}", f"{words}: {q}")


def _was_cut_off(source: str, caption: _Shown, text: str, new: str) -> bool:
    """engine1-fork loses the end of some very short verses (docs/engine.md). Where that is inside a bracket, it writes
    "…" and closes it. Ours must begin with all that stands before that."""
    short = {f"{surah}:{ayah}:" for surah, ayah in LOSES_THE_END.get(source, ())}
    kept, _, closing = text.rpartition("…")
    if not kept or any(character.isalnum() for character in closing):
        kept = text
    return new.startswith(kept) and any(word.ref.startswith(verse) for word in caption.words for verse in short)


def _moves(a: Recognition, b: Recognition, pairs: Pairs) -> Moves:
    ends = {c.last: c.end for c in b.captions}
    captions = [(c.end, ends[pairs[c.last]]) for c in a.captions if pairs.get(c.last) in ends]
    words = [(a.words[i].end, b.words[j].end) for i, j in pairs.items()]
    return [(x, y - x) for x, y in captions + words if x != y]


def _notes(before: Recognition, after: Recognition, moves: Moves) -> Iterator[Difference]:
    a, b = before.notes, after.notes
    times = ("start", "end", "voiced")

    def about(n: Note) -> dict[str, object]:
        return n.model_dump(exclude=set(times)) | {t: getattr(n, t) is None for t in times}

    def apart(m: Note, n: Note) -> int:
        return max(abs((getattr(m, t) or 0) - (getattr(n, t) or 0)) for t in times)

    alike = [(apart(m, n), i, k) for i, m in enumerate(a) for k, n in enumerate(b) if about(m) == about(n)]
    pairs = _nearest(alike)
    for i, one in enumerate(a):
        if i not in pairs:
            yield Difference("structural", "a note is gone", one.start or 0, one.end or 0, _said(one), "")
        elif one != (other := b[pairs[i]]):
            place = min(one.start or 0, other.start or 0), max(one.end or 0, other.end or 0)
            follows = all(_follows(x, y, moves) for x, y in ((one.start, other.start), (one.end, other.end)))
            kind = _little(0, apart(one, other)) if follows else "structural"
            yield Difference(kind, "a note moved", *place, _said(one), _said(other))
    for k in sorted(set(range(len(b))) - set(pairs.values())):
        yield Difference("structural", "a new note", b[k].start or 0, b[k].end or 0, "", _said(b[k]))
    order = [pairs[i] for i in sorted(pairs)]
    if order != sorted(order):
        yield Difference("structural", "notes in another order", 0, before.duration, _said(list(a)), _said(list(b)))


def _follows(x: int | None, y: int | None, moves: Moves) -> bool:
    """Did a note's time stay, or move just as an end did that it is placed by?"""
    if x is None or y is None or x == y:
        return True
    return any(by == y - x and abs(when - x) <= NOTE_REACH for when, by in moves)


def _figures(a: Recognition, b: Recognition, pairs: Pairs) -> Iterator[Difference]:
    """How much sound there is comes from the sound alone. How much of it no caption explains follows the ends of the
    last words of captions: earlier ones leave more unexplained, later ones less, by as much as they moved."""
    ends = [(a.words[c.last].end, b.words[pairs[c.last]].end) for c in a.captions if c.last in pairs]
    more = b.unexplained > a.unexplained
    moved = [x - y if more else y - x for x, y in ends]
    for what, x, y, may in (
        ("the length", a.duration, b.duration, 0),
        ("how much sound", a.sound, b.sound, 0),
        (UNEXPLAINED, a.unexplained, b.unexplained, sum(m + FRAME for m in moved if m > 0)),
    ):
        if x != y:
            kind: Kind = "timing" if abs(x - y) <= may else "structural"
            yield Difference(kind, what, 0, a.duration, f"{x} ms", f"{y} ms")


def _other_fields(
    where: str, a: BaseModel, b: BaseModel, compared: set[str], start: int, end: int
) -> Iterator[Difference]:
    """The fields no rule above speaks of, among them any that is added to the contract later: they must be equal."""
    for name in sorted((type(a).model_fields.keys() | type(b).model_fields.keys()) - compared):
        x, y = getattr(a, name, None), getattr(b, name, None)
        if x != y:
            shown = f"{where}: {_said(x)}", f"{where}: {_said(y)}"
            yield Difference("structural", f"another {name}", start, end, *shown)


def _copy(result: Result) -> str:
    """The enhanced copy of the sound that an engine made, if it did."""
    if "enhanced" in result.logprobs:
        return _numbers(result.logprobs["enhanced"])
    return "made, and its numbers not kept" if result.copy_not_kept else "none"


def _main_model(which: str, a: Path, b: Path, length: int) -> Iterator[Difference]:
    """What the main model gave for the same sound must be the same numbers: a difference below a thousandth has
    changed captions before (engine1-fork docs/ISSUES.md, Round 24)."""
    x, y = np.load(a), np.load(b)
    if np.array_equal(x, y):
        return
    said = _numbers(b)
    if x.shape == y.shape:
        letters = int((x.argmax(1) != y.argmax(1)).sum())
        most = float(np.abs(np.exp(x) - np.exp(y)).max())
        said += f": {letters} steps with another letter, a probability off by up to {most:.2g}"
    yield Difference("structural", f"the main model's numbers for the {which} sound", 0, length, _numbers(a), said)


def _numbers(file: Path) -> str:
    numbers = np.load(file)
    return f"{len(numbers)} steps of {numbers.shape[1]}, {hashlib.sha256(numbers.tobytes()).hexdigest()[:12]}"


def _little(a: int, b: int) -> Kind:
    return "timing" if abs(a - b) <= END else "structural"


def spoken(words: Iterable[Word]) -> str:
    """17:9:4-7 for four words of a verse in a row."""
    runs: list[list[tuple[str, int]]] = []
    for word in words:
        verse, _, number = word.ref.rpartition(":")
        if runs and runs[-1][-1] == (verse, int(number) - 1):
            runs[-1].append((verse, int(number)))
        else:
            runs.append([(verse, int(number))])
    return " ".join(f"{r[0][0]}:{r[0][1]}" + (f"-{r[-1][1]}" if len(r) > 1 else "") for r in runs)


def clock(ms: int) -> str:
    return f"{ms // 60000}:{ms % 60000 / 1000:06.3f}"


def _said(value: Any) -> str:
    if value is None or value == []:
        return "none"
    if isinstance(value, BaseModel):
        return value.model_dump_json(by_alias=True, exclude_none=True)
    return ", ".join(map(_said, value)) if isinstance(value, list) else str(value)
