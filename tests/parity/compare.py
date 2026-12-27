"""Every difference between two results of one recording, each in one of two classes. No difference: the same.

- **timing only:** an end that moved a little. Harmless, whichever of the two is right.
- **structural:** anything else. A person reads it against the sound, listens, and decides (verdicts.py).

A beginning that moved at all is structural: a caption has to appear when its first word is said. So is an end that
makes the text vanish before its word is finished.
"""

import hashlib
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from projectq_contracts.recognition import Cut, Note, Recognition, Word

from tests.parity.results import Result

END = 100
"""How far, in ms, an end may move and be timing only: three pictures of a video, five steps of the main model.
engine1-fork's own ends moved by up to 60 ms between two versions of ffmpeg (its docs/TIMING.md, I)."""
SAME_WORD = 1000
"""Two words of one name that begin further apart than this, in ms, are not the same word said."""

COMPARED_ABOVE: Any = {
    **dict.fromkeys(("made_by", "duration", "sound", "unexplained"), True),
    "words": {"__all__": {"start", "end", "break_"}},
    "captions": {"__all__": {"start", "end"}},
    "notes": {"__all__": {"start", "end", "voiced"}},
}
"""What need not be equal once nothing structural was found: the times, which are compared one by one, who made the
result, and `break`, which engine1-fork computes but does not write. Any other field must be: one that is added to the
contract later is then never overlooked."""

Kind = Literal["timing", "structural"]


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
        """The same as long as nothing about the difference changes: a verdict is given to it, not to a recording."""
        return hashlib.sha256(repr(self).encode()).hexdigest()[:8]


def compare(reference: Result, new: Result) -> list[Difference]:
    found: list[Difference] = []
    length = max((r.recognition.duration for r in (reference, new) if r.recognition), default=0)

    def structural(what: str, a: object, b: object) -> None:
        if a != b:
            found.append(Difference("structural", what, 0, length, _said(a), _said(b)))

    structural("refused", reference.error, new.error)
    structural("the sound itself", reference.sound, new.sound)
    structural("warnings about the file", sorted(reference.warnings), sorted(new.warnings))
    if reference.recognition and new.recognition:
        found += _recognitions(reference.recognition, new.recognition)
    return sorted(found, key=lambda d: (d.start, d.end, d.what))


def _recognitions(a: Recognition, b: Recognition) -> Iterable[Difference]:
    if a.text != b.text:
        raise ValueError("the two results number their words by different editions of the text")
    pairs = _same_words(a.words, b.words)
    found = [*_words(a, b, pairs), *_captions(a, b, pairs), *_notes(a.notes, b.notes)]
    if any(d.kind == "structural" for d in found):
        return found
    if a.model_dump(exclude=COMPARED_ABOVE) != b.model_dump(exclude=COMPARED_ABOVE):
        found.append(Difference("structural", "something this comparison does not know", 0, a.duration, "", ""))
    return [*found, *_figures(a, b)]


def _same_words(a: Sequence[Word], b: Sequence[Word]) -> dict[int, int]:
    """Which word of `b` is which of `a`: the same place in the Quran, said at about the same moment."""
    said = defaultdict(list)
    for j, word in enumerate(b):
        said[word.ref].append(j)
    pairs: dict[int, int] = {}
    for i, word in enumerate(a):
        near = [j for j in said[word.ref] if abs(b[j].start - word.start) <= SAME_WORD]
        if near:
            pairs[i] = min(near, key=lambda j: abs(b[j].start - word.start))
            said[word.ref].remove(pairs[i])
    return pairs


def _words(a: Recognition, b: Recognition, pairs: dict[int, int]) -> Iterable[Difference]:
    gone = [w for i, w in enumerate(a.words) if i not in pairs]
    taken = set(pairs.values())
    come = [w for j, w in enumerate(b.words) if j not in taken]
    for lost, added in _places(gone, come):
        both = lost + added
        start, end = min(w.start for w in both), max(w.end for w in both)
        yield Difference("structural", "other words", start, end, spoken(lost), spoken(added))
    for i, j in pairs.items():
        yield from _moved("a word", a.words[i], b.words[j], a.words[i].ref)


def _places(gone: list[Word], come: list[Word]) -> list[tuple[list[Word], list[Word]]]:
    """What is only in one of the two, gathered where it lies together, so that each place is judged once."""
    places: list[tuple[list[Word], list[Word]]] = []
    until = 0
    for word, side in sorted([(w, 0) for w in gone] + [(w, 1) for w in come], key=lambda x: (x[0].start, x[1])):
        if not places or word.start > until + SAME_WORD:
            places.append(([], []))
            until = word.end
        places[-1][side].append(word)
        until = max(until, word.end)
    return places


def _captions(a: Recognition, b: Recognition, pairs: dict[int, int]) -> Iterable[Difference]:
    last_a, last_b = {c.last for c in a.captions}, {c.last for c in b.captions}
    for i, j in pairs.items():
        together = pairs.get(i + 1) == j + 1  # else a word is missing here, and that is reported already
        if together and (i in last_a) != (j in last_b):
            here, following = a.words[i], a.words[i + 1]
            cut, uncut = f"{here.ref} | {following.ref}", f"{here.ref} {following.ref}"
            shown = (cut, uncut) if i in last_a else (uncut, cut)
            yield Difference("structural", "another cut", here.start, following.end, *shown)

    beginning = {c.first: c for c in b.captions}
    for one in a.captions:
        other = beginning.get(pairs.get(one.first, -1))
        if other is None or pairs.get(one.last) != other.last:
            continue  # another cut or other words: reported above
        words = spoken(a.words[one.first : one.last + 1])
        finished = max(a.words[one.last].end, b.words[other.last].end)
        yield from _moved("a caption", one, other, words, finished)
        for flag, x, y in (("doubt", one.doubt, other.doubt), ("quoted", one.quoted, other.quoted)):
            if x != y:
                shown = f"{words}: {_said(x)}", f"{words}: {_said(y)}"
                yield Difference("structural", f"another {flag}", one.start, one.end, *shown)


def _moved(what: str, a: Word | Cut, b: Word | Cut, words: str, finished: int = 0) -> Iterable[Difference]:
    if a.start != b.start:
        shown = f"{words} at {clock(a.start)}", f"{words} at {clock(b.start)}"
        yield Difference("structural", f"{what} begins elsewhere", min(a.start, b.start), max(a.end, b.end), *shown)
    if a.end != b.end:
        kind: Kind = "timing"
        how = f"{what} ends elsewhere"
        if b.end < a.end and b.end < finished:
            kind, how = "structural", f"{what} vanishes before its last word is finished"
        elif abs(a.end - b.end) > END:
            kind = "structural"
        shown = f"{words} until {clock(a.end)}", f"{words} until {clock(b.end)}"
        yield Difference(kind, how, min(a.start, b.start), max(a.end, b.end), *shown)


def _notes(a: Sequence[Note], b: Sequence[Note]) -> Iterable[Difference]:
    def about(n: Note) -> tuple[object, ...]:
        return n.code, n.words, n.probably_recited, n.start is None, n.voiced is None

    left = list(b)
    for one in a:
        alike = [n for n in left if about(n) == about(one)]
        if not alike:
            yield Difference("structural", "a note is gone", one.start or 0, one.end or 0, _said(one), "")
            continue
        other = min(alike, key=lambda n: abs((n.start or 0) - (one.start or 0)))
        left.remove(other)
        if one != other:
            figures = zip((one.start, one.end, one.voiced), (other.start, other.end, other.voiced), strict=True)
            near = all(abs((x or 0) - (y or 0)) <= END for x, y in figures)
            kind: Kind = "timing" if near else "structural"
            yield Difference(kind, "a note moved", one.start or 0, one.end or 0, _said(one), _said(other))
    for n in left:
        yield Difference("structural", "a new note", n.start or 0, n.end or 0, "", _said(n))


def _figures(a: Recognition, b: Recognition) -> Iterable[Difference]:
    """How much sound there is comes from the sound alone. How much is unexplained follows the ends of the captions."""
    for what, x, y, may in (
        ("the length", a.duration, b.duration, 0),
        ("how much sound", a.sound, b.sound, 0),
        ("how much is unexplained", a.unexplained, b.unexplained, END * len(a.captions)),
    ):
        if x != y:
            kind: Kind = "timing" if abs(x - y) <= may else "structural"
            yield Difference(kind, what, 0, a.duration, f"{x} ms", f"{y} ms")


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


def _said(value: object) -> str:
    if value is None or value == []:
        return "none"
    if isinstance(value, Note):
        return value.to_json()
    return ", ".join(map(str, value)) if isinstance(value, list) else str(value)
