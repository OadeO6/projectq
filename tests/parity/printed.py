"""The text of a printed translation, from several machine-read scans of the book.

    uv run python -m tests.parity.printed [--lines] COPY READINGS TEXT SCAN SCAN SCAN ...

COPY: the translation as engine1-fork has it. It says which verse is where. Each SCAN is laid along it, and at each word
the letters that most scans have are taken. When these are the letters of COPY, its capitals and its signs stay too,
unless all scans but one agree on others. READINGS: what a person decided by looking at the page
(`data/translations/README.md`). A SCAN may be of a part of the book. --lines: the book is set in short lines, and each
begins with a capital. Then the capitals are those of COPY, but for the words that READINGS lists (`other_capitals`),
and a new word gets one only where most of its kind have it; and a paragraph in long lines is a footnote, which is left
out.

TEXT gets a line for each verse: 2|255|Allah! There is no God save Him ... There is none before all is decided. Shown is
what the scans do not settle, with what each has: no reading that most have; most have another than COPY, and one has
that of COPY, because a damaged page loses words; and a long piece that is not in COPY, which is a footnote or a clause
that COPY has lost. At the end each three words in a row that fewer than two scans have are shown: read them.
"""

import argparse
import json
import re
import sys
import tomllib
from bisect import bisect_left
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from functools import cache
from pathlib import Path

_ROW = 5
"""So many words in a row that stand once in both texts are the same place."""
_FEW = 3
_FURTHEST = 600
"""Words between two such places in which the rest is looked for. More is an introduction to a surah, or a page that is
not there."""
_LONGEST_ADDED = 6
"""Words. What is longer and not in our copy is a footnote, or a person says that it is not."""
_HEADING = re.compile(
    r"KORAN|\b[A-Z]{3,}|\b[IVXLC]{2,}\b|[Ss].?[Rr][Aa][Hh]\b|footnote|Ar\.|\bno\.|\d"
    r"|\bC(\.|,) ?-|\bC[f/]\b|\b[S5]\. ?[IVXLCivxlc]+\b"  # of Yusuf Ali: commentary, footnote, head of a page
)
"""What stands at the top of a page, before a surah or in a footnote, and in no verse."""
_SECTION = re.compile(r"\W*section\W*\w{0,3}\W*", re.IGNORECASE)
_LONG_LINE = 60
"""Of Yusuf Ali's ten scans: a line of a verse has fewer letters, a line of a footnote 70 to 110."""
_AS_OURS, _OTHER_CAPITALS = "as_our_copy", "other_capitals"


@cache
def letters(word: str) -> str:
    return "".join(c for c in word.lower() if "a" <= c <= "z")


_GLUED = "\u2060"
"""After a dash between two words, which parts them here and not in print."""
_ENDS = set("?!;:,.)")
_QUOTES = set("'\"")
_MARKS = set("'\"*^")
"""What a machine makes of the small number of a footnote."""
_NUMBER = re.compile(r"(?<!\S)\d+ ?\.")
"""Of a verse. Its point would else count as the end of the sentence before it."""
_PLAIN = str.maketrans({"“": '"', "”": '"', "„": '"', "’": "'", "‘": "'", "`": "'", "—": "-", "–": "-"})


def words(text: str) -> list[str]:
    """As they are printed, each with its signs, also with those that stand by themselves behind it."""
    found: list[str] = []
    opens = ""
    text = _NUMBER.sub(" ", text.translate(_PLAIN))
    for part in re.sub(r"(?<=[\w'\"*^])-+(?=\w)", rf"\g<0>{_GLUED} ", text).split():
        if letters(part):
            found.append(opens + part)
            opens = ""
        elif part == "(":
            opens = part
        elif found and part == ")" and found[-1][-1] in ":!?.,;":  # "(It is : )"
            found[-1] += part
        elif found and set(part) <= _ENDS | _MARKS and found[-1][-1] not in (_ENDS - {")"}) | {"-"}:
            found[-1] += _signs(part)  # behind another sign it is the point after the number of a verse
        elif found and set(part) == {"-"}:
            found[-1] += f" {part}"
    return found


def written(text: Iterable[str]) -> str:
    return " ".join(word for word in text if word).replace(f"{_GLUED} ", "").replace(_GLUED, "")


@dataclass
class Laid:
    """What a scan has, along the words of our copy."""

    at: list[str | None]
    """In the place of each word; "" when it is not in print, None when nobody can say."""
    before: dict[int, str] = field(default_factory=dict)
    """What is in print before a word, and not in our copy."""


def lay(copy: Sequence[str], scan: Sequence[str]) -> Laid:
    ours, theirs = ([letters(word) for word in text] for text in (copy, scan))
    laid = Laid([None] * len(ours))
    done = there = 0
    for start, begin in [*_same_places(ours, theirs), (len(ours), len(theirs))]:
        if (start < done or begin < there) and begin - start != there - done:  # it would tear the last row
            continue
        if start >= done and begin - there <= _FURTHEST and start - done <= _FURTHEST:
            _between(laid, copy[done:start], scan[there:begin], done)
        if start < len(ours):
            laid.at[start : start + _ROW] = scan[begin : begin + _ROW]
        done, there = start + _ROW, begin + _ROW
    return laid


def _same_places(ours: Sequence[str], theirs: Sequence[str]) -> list[tuple[int, int]]:
    """Rows of words that stand once in both, in the same order in both: as many as there can be."""
    here, there = _once(ours), _once(theirs)
    pairs = sorted((at, there[row]) for row, at in here.items() if row in there)
    ends: list[int] = []
    last: list[int] = []
    before = []
    for n, (_, at) in enumerate(pairs):
        place = bisect_left(ends, at)
        ends[place : place + 1], last[place : place + 1] = [at], [n]
        before.append(last[place - 1] if place else -1)
    found: list[tuple[int, int]] = []
    n = last[-1] if last else -1
    while n >= 0:
        found.append(pairs[n])
        n = before[n]
    return found[::-1]


def _once(text: Sequence[str]) -> dict[tuple[str, ...], int]:
    places = defaultdict(list)
    for at in range(len(text) - _ROW + 1):
        places[tuple(text[at : at + _ROW])].append(at)
    return {row: at[0] for row, at in places.items() if len(at) == 1}


def _between(laid: Laid, copy: Sequence[str], printed: Sequence[str], first: int) -> None:
    ours, theirs = ([letters(word) for word in text] for text in (copy, printed))
    for kind, start, end, begin, stop in SequenceMatcher(None, ours, theirs, autojunk=False).get_opcodes():
        if kind == "insert":
            laid.before[first + start] = " ".join(printed[begin:stop])
        elif "".join(ours[start:end]) == "".join(theirs[begin:stop]) and end - start != stop - begin:
            laid.at[first + start : first + end] = copy[start:end]  # written together, or broken at the end of a line
        elif end - start == stop - begin:
            laid.at[first + start : first + end] = printed[begin:stop]
        else:  # all of it in the place of the first word
            laid.at[first + start : first + end] = [" ".join(printed[begin:stop]), *[""] * (end - start - 1)]


_PARTS = re.compile(r"([^A-Za-z]*)(.*?)([^A-Za-z]*)", re.DOTALL)
"""What stands before a word, the word, and what stands behind it."""
_HYPHEN = f"-{_GLUED}"


def _signs(behind: str) -> str:
    """Without quotation marks, dashes and the number of a footnote, which a machine takes for each other."""
    return "".join(c for c in behind if c in _ENDS)


_SET_APART = set("!?;:'\"")
"""In a book of short lines these stand a little away from the word, and so does a stop behind a quotation mark. There a
machine often sees none. Of 219 such ones that no scan of Yusuf Ali's third edition shows, 201 are in print as we
have them (seen on the pages), and of 16 plain commas and full stops none."""
_LEAST = 3


def chosen(readings: Sequence[str | None], ours: str, lines: bool = False) -> str | None:
    """Our copy's word where two scans or more have it, and fewer have any other word: what a scan lacks or misreads
    proves nothing against it. Else what more than half of the scans have that reach the place, three at least, or
    None."""
    known = [reading for reading in readings if reading is not None]
    if len(known) == len(readings) and set(known) == {ours}:  # nearly always, and much quicker
        return ours
    if len(known) < _LEAST:
        return None
    plain = [_plain(reading) for reading in known]
    others = Counter(one for one in plain if one and one != _plain(ours))
    if _plain(ours) and plain.count(_plain(ours)) > max([1, *others.values()]):
        alike = [reading for reading, letters_ in zip(known, plain, strict=True) if letters_ == _plain(ours)]
        return _signed(alike, ours, max(_LEAST, len(known) - 1), lines)
    same, count = Counter(plain).most_common(1)[0]
    if count <= len(known) / 2:
        return None
    alike = [reading for reading, letters_ in zip(known, plain, strict=True) if letters_ == same]
    if same != _plain(ours):
        return None if _plain(ours) in plain and ours else _other(alike, ours, lines)
    return _signed(alike, ours, max(_LEAST, len(known) - 1), lines) if ours else ""


def is_decorated(readings: Sequence[str | None], ours: str) -> bool:
    """Is it our word, but for a first letter that is drawn large, which a machine takes for anything?"""
    rest = _plain(ours)[1:]
    known = [_plain(reading.split()[-1]) if reading else "" for reading in readings if reading is not None]
    if not rest:  # "O ye who believe!"
        alike = [one for one in known if len(one) <= 2]
    else:
        alike = [one for one in known if one.endswith(rest) and not (rest == "e" and one.endswith("he"))]  # not "The"
    return len(known) >= _LEAST - 1 and len(alike) > len(known) / 2


def _plain(reading: str) -> str:
    return "".join(map(letters, reading.split()))


def _signed(alike: Sequence[str], ours: str, least: int, lines: bool) -> str:
    """Our word with the capitals and signs of the scans, where so many agree on them."""

    def agreed(theirs: Sequence[str], own: str) -> str:
        form, count = Counter(theirs).most_common(1)[0]
        return form if count >= least else own

    befores, theirs, behinds = zip(*(_parts(reading) for reading in alike), strict=True)
    before, word, behind = _parts(ours)
    printed = agreed(theirs, word)
    if lines or (printed.isupper() and word[1:].islower()):  # "THE", from a heading
        printed = word
    opens = agreed(["(" * one.count("(") for one in befores], "(" * before.count("("))
    signs = agreed([_signs(one) for one in behinds], _signs(behind))
    lost = lines and not signs and bool(_SET_APART & {*behind})
    if signs != _signs(behind) and not lost:
        behind = signs + "".join(c for c in behind if c not in _ENDS)
    glued = sum(_HYPHEN in one for one in behinds)
    dashes = sum("-" in one for one in behinds) - glued
    if _HYPHEN in behind and sum("-" not in one for one in behinds) >= least:
        behind = behind.replace(_HYPHEN, "")  # "no one"
    elif "-" not in behind:
        behind += _HYPHEN if glued >= least else " -" if dashes >= least else ""
    if opens != "(" * before.count("("):
        before = opens + before.replace("(", "")
    return before + printed + behind


def _other(alike: Sequence[str], ours: str, lines: bool) -> str:
    """A word of the scans that our copy has not. The quotation marks are ours: in a scan they may be a footnote."""
    if not ours or " " in alike[0] or not letters(alike[0]):
        return Counter(alike).most_common(1)[0][0]
    befores, theirs, behinds = zip(*(_parts(reading) for reading in alike), strict=True)
    before, _, behind = _parts(ours)
    quotes = ["".join(c for c in signs if c in _QUOTES) for signs in (before, behind)]
    opens, word, ends = (
        Counter(one).most_common(1)[0][0]
        for one in (["(" * b.count("(") for b in befores], theirs, [_signs(b) + _dash(b) for b in behinds])
    )
    if lines and not ends:
        ends = _signs(behind) + _dash(behind)
    if "'" in word:  # "cattle's" for "cattle'"
        quotes[1] = quotes[1].replace("'", "")
    return quotes[0] + opens + word + (ends[:-2] + quotes[1] + " -" if ends.endswith(" -") else ends + quotes[1])


def _dash(behind: str) -> str:
    return _HYPHEN if _HYPHEN in behind else " -" if "-" in behind else ""


def _parts(word: str) -> tuple[str, str, str]:
    found = _PARTS.fullmatch(word)
    assert found
    return found[1], found[2], found[3]


def is_verse(added: str) -> bool:
    return len(added.split()) <= _LONGEST_ADDED and not _HEADING.search(added)


def may_be_verse(added: str) -> bool:
    return len(added.split()) > _LONGEST_ADDED and not _HEADING.search(added)


def _usually_small(copy: Iterable[str]) -> set[str]:
    """The words that our copy writes with a small letter at least as often as with a capital."""
    capital, small = Counter[str](), Counter[str]()
    for word in copy:
        core = _parts(word)[1]
        (small if core[:1].islower() else capital)[letters(word)] += 1
    return {word for word in small if small[word] >= capital[word]}


def _of_word(readings: Sequence[str | None], ours: str, is_first: bool, small: set[str] | None) -> str | None:
    """small: words without a capital, in a book of short lines."""
    taken = chosen(readings, ours, small is not None)
    if small is None:
        return taken
    if taken is not None and _plain(taken) == _plain(ours):
        return ours if is_first else taken  # no sign can be read before a letter that is drawn
    if is_first and is_decorated(readings, ours):
        return ours
    if is_first and not taken:  # a verse does not begin without its first word
        return None
    return taken and _in_a_sentence(taken, small, letters(ours) in small and _parts(ours)[1][:1].isupper())


def _in_a_sentence(taken: str, small: set[str], begins: bool) -> str:
    """With the capitals of a book that is not in short lines. begins: our copy's word stands at a beginning."""
    said = " ".join(word.lower() if letters(word) in small else word for word in taken.split())
    return re.sub("[A-Za-z]", lambda first: first[0].upper(), said, count=1) if begins else said


def _added(readings: Sequence[str | None], small: set[str] | None = None) -> str | None:
    """What stands before a word and not in our copy. Nothing where too few scans reach: there the word is open."""
    known = [reading for reading in readings if reading is not None]
    if sum(map(may_be_verse, known)) > 1:
        return None
    pieces = [one if is_verse(one) else "" for one in known]
    if len(known) < _LEAST or max(Counter(filter(None, map(_plain, pieces))).values(), default=0) < 2:  # noise
        return ""
    taken = chosen(pieces, "")
    return taken if small is None or not taken else _in_a_sentence(taken, small, begins=False)


def verses_of(copy: Path) -> dict[str, str]:
    held = json.loads(copy.read_text(encoding="utf-8"))["verses"]
    return {verse: said if isinstance(said, str) else said["text"] for verse, said in held.items()}


def kept(text: Path) -> dict[str, str]:
    """What TEXT holds: for "2:255" its words."""
    lines = (line.split("|") for line in text.read_text(encoding="utf-8").splitlines())
    return {f"{surah}:{ayah}": said for surah, ayah, said in lines}


def not_found(said: Sequence[str], scans: Sequence[set[tuple[str, ...]]]) -> list[str]:
    """Each three words of a verse in a row that fewer than two scans have, whatever this program made of them."""
    return [
        written(said[at : at + _FEW])
        for at in range(len(said) - _FEW + 1)
        if sum(tuple(map(letters, said[at : at + _FEW])) in rows for rows in scans) < 2
    ]


def _without_pages(laid: Laid) -> list[str]:
    """A scan's words along the verses, without what stands between two pages."""
    found: list[str] = []
    for at, word in enumerate(laid.at):
        added = laid.before.get(at, "")
        found += words(f"{added if is_verse(added) else ''} {word or ''}")
    return found


def _rows(scan: Sequence[str]) -> set[tuple[str, ...]]:
    plain = [letters(word) for word in scan]
    return set(zip(*(plain[at:] for at in range(_FEW)), strict=False))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lines", action="store_true")
    for name in ("copy", "readings", "text"):
        parser.add_argument(name, type=Path)
    parser.add_argument("scans", type=Path, nargs="+")
    asked = parser.parse_args()
    copy = {verse: words(said) for verse, said in verses_of(asked.copy).items()}
    decided = tomllib.loads(asked.readings.read_text(encoding="utf-8"))
    as_ours, turned = (frozenset(decided.pop(name, ())) for name in (_AS_OURS, _OTHER_CAPITALS))
    row = [word for said in copy.values() for word in said]
    small = _usually_small(row) if asked.lines else None
    texts = [scan.read_text(encoding="utf-8", errors="replace") for scan in asked.scans]
    scans = [words(_joined(without_notes(text) if asked.lines else text)) for text in texts]
    laid = [lay(row, scan) for scan in scans]
    lines, open_, at = [], [], 0
    for verse, said in copy.items():
        printed: list[str] = []
        for n, own in enumerate(said, 1):
            word = _turned(own) if f"{verse}:{n}" in turned else own
            added = [scan.before.get(at, None if scan.at[at] is None else "") for scan in laid]
            for place, readings, taken in (
                (f"{verse}:{n}<", added, _added(added, small)),
                (
                    f"{verse}:{n}",
                    at_word := [scan.at[at] for scan in laid],
                    _of_word(at_word, word, n == 1, small),
                ),
            ):
                ours = "" if place.endswith("<") else word
                reading = decided.get(place, ours if place in as_ours else taken)
                if reading is None and verse not in decided:
                    open_.append(f'"{place}" = "{ours}"  # {readings}')
                printed.append(reading or "")
            at += 1
        lines.append(f"{verse.replace(':', '|')}|{decided.get(verse) or written(printed)}\n")
    if open_:
        print(*open_, f"{len(open_)} places are not settled", sep="\n")
        return 1
    asked.text.write_text("".join(lines), encoding="utf-8")
    known = [_rows(scan) | _rows(_without_pages(one)) for scan, one in zip(scans, laid, strict=True)]
    for line in lines:
        surah, ayah, text = line.split("|")
        for few in not_found(words(text), known):
            print(f"{surah}:{ayah}  {few}")
    return 0


def _turned(word: str) -> str:
    """With a capital if it had none, and without if it had one."""
    return re.sub("[A-Za-z]", lambda first: first[0].swapcase(), word, count=1)


def without_notes(text: str) -> str:
    """Of a book whose verses are in short lines: without the headings "Section 36." and without its footnotes, each to
    the end of its paragraph."""
    kept: list[str] = []
    in_note = False
    for line in text.split("\n"):
        said = " ".join(line.split())
        in_note = bool(said) and (in_note or len(said) >= _LONG_LINE)
        kept.append("" if in_note or _SECTION.fullmatch(said) else line)
    return "\n".join(kept)


def _joined(text: str) -> str:
    """A word that is broken at the end of a line is one."""
    return re.sub(r"([a-z])[-¬]\s*\n\s*([a-z])", r"\1\2", text)


if __name__ == "__main__":
    sys.exit(main())
