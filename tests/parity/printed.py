"""The text of a printed translation, from several machine-read scans of the book.

    uv run python -m tests.parity.printed COPY READINGS TEXT SCAN SCAN SCAN ...

COPY: the translation as engine1-fork has it. It says which verse is where. Each SCAN is laid along it, and at each word
the letters that most scans have are taken. When these are the letters of COPY, its capitals and its signs stay too,
unless all scans but one agree on others. READINGS: what a person decided by looking at the page
(`data/translations/README.md`).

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
_HEADING = re.compile(r"KORAN|\b[A-Z]{3,}|\b[IVXLC]{2,}\b|[Ss].?[Rr][Aa][Hh]\b|footnote|Ar\.|\bno\.|\d")
"""What stands at the top of a page, before a surah or in a footnote, and in no verse."""


@cache
def letters(word: str) -> str:
    return "".join(c for c in word.lower() if "a" <= c <= "z")


_GLUED = "\u2060"
"""After a dash between two words, which parts them here and not in print."""
_ENDS = set("?!;:,.)")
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


def chosen(readings: Sequence[str | None], ours: str) -> str | None:
    """What more than half of the scans have, or None. ours: what our copy has there."""
    known = [reading for reading in readings if reading is not None]
    if not known:
        return None
    if len(known) == len(readings) and set(known) == {ours}:  # nearly always, and much quicker
        return ours
    plain = [_plain(reading) for reading in known]
    same, count = Counter(plain).most_common(1)[0]
    if count <= len(readings) / 2:
        return None
    alike = [reading for reading, letters_ in zip(known, plain, strict=True) if letters_ == same]
    if same != _plain(ours):
        return None if _plain(ours) in plain and ours else Counter(alike).most_common(1)[0][0]
    return _signed(alike, ours, len(readings) - 1) if ours else ""


def _plain(reading: str) -> str:
    return "".join(map(letters, reading.split()))


def _signed(alike: Sequence[str], ours: str, least: int) -> str:
    """Our word with the capitals and signs of the scans, where so many agree on them."""

    def agreed(theirs: Sequence[str], own: str) -> str:
        form, count = Counter(theirs).most_common(1)[0]
        return form if count >= least else own

    befores, theirs, behinds = zip(*(_parts(reading) for reading in alike), strict=True)
    before, word, behind = _parts(ours)
    printed = agreed(theirs, word)
    if printed.isupper() and word[1:].islower():  # "THE", from a heading
        printed = word
    opens = agreed(["(" * one.count("(") for one in befores], "(" * before.count("("))
    signs = agreed([_signs(one) for one in behinds], _signs(behind))
    if signs != _signs(behind):
        behind = signs + "".join(c for c in behind if c not in _ENDS)
    glued = sum(_HYPHEN in one for one in behinds)
    dashes = sum("-" in one for one in behinds) - glued
    if _HYPHEN in behind and sum("-" not in one for one in behinds) >= least:
        behind = behind.replace(_HYPHEN, "")  # "no one"
    elif "-" not in behind:
        behind += _HYPHEN if glued >= least else " -" if dashes >= least else ""
    return opens + before.replace("(", "") + printed + behind


def _parts(word: str) -> tuple[str, str, str]:
    found = _PARTS.fullmatch(word)
    assert found
    return found[1], found[2], found[3]


def is_verse(added: str) -> bool:
    return len(added.split()) <= _LONGEST_ADDED and not _HEADING.search(added)


def may_be_verse(added: str) -> bool:
    return len(added.split()) > _LONGEST_ADDED and not _HEADING.search(added)


def _added(readings: Sequence[str]) -> str | None:
    if sum(map(may_be_verse, readings)) > 1:
        return None
    return chosen([one if is_verse(one) else "" for one in readings], "")


def verses_of(copy: Path) -> dict[str, str]:
    held = json.loads(copy.read_text(encoding="utf-8"))["verses"]
    return {verse: said if isinstance(said, str) else said["text"] for verse, said in held.items()}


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
    for name in ("copy", "readings", "text"):
        parser.add_argument(name, type=Path)
    parser.add_argument("scans", type=Path, nargs="+")
    asked = parser.parse_args()
    copy = {verse: words(said) for verse, said in verses_of(asked.copy).items()}
    decided: dict[str, str] = tomllib.loads(asked.readings.read_text(encoding="utf-8"))
    row = [word for said in copy.values() for word in said]
    scans = [words(_joined(scan.read_text(encoding="utf-8", errors="replace"))) for scan in asked.scans]
    laid = [lay(row, scan) for scan in scans]
    lines, open_, at = [], [], 0
    for verse, said in copy.items():
        printed: list[str] = []
        for n, word in enumerate(said, 1):
            added = [scan.before.get(at, "") for scan in laid]
            for place, readings, taken in (
                (f"{verse}:{n}<", added, _added(added)),
                (f"{verse}:{n}", at_word := [scan.at[at] for scan in laid], chosen(at_word, word)),
            ):
                reading = decided.get(place, taken)
                if reading is None:
                    open_.append(f'"{place}" = "{"" if place.endswith("<") else word}"  # {readings}')
                printed.append(reading or "")
            at += 1
        lines.append(f"{verse.replace(':', '|')}|{written(printed)}\n")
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


def _joined(text: str) -> str:
    """A word that is broken at the end of a line is one."""
    return re.sub(r"([a-z])[-¬]\s*\n\s*([a-z])", r"\1\2", text)


if __name__ == "__main__":
    sys.exit(main())
