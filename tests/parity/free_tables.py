"""Makes three tables of the engine's `listen` from data that we may use (docs/licences.md), in the form it reads.

    uv run python -m tests.parity.free_tables MASAQ TABLES [--beside MODELS]

MASAQ: the file MASAQ.csv, version 5. TABLES then holds, each with an entry for each verse and in it one for each word:

    spelling.json  the everyday spelling that the main model writes: Tanzil's text "Simple Plain"
    read_as.json   the one the reading model was trained to write: Tanzil's text "Simple", with the signs of a pause
    bound.json     1 for a verb that no caption should part from the next word, its subject, its object or what is
                   said, and 0 for every other word: from MASAQ's grammar
    tanzil.txt     the notice that Tanzil wants beside whatever holds much of its text: the first two do

MODELS: a folder with such tables from elsewhere. Every word that is other there is then shown.

All three are in use: make_models.py takes the first two from here, and bound.json from data/grammar, where it is kept.
"""

import argparse
import csv
import hashlib
import json
from collections import defaultdict
from collections.abc import Sequence
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from projectq_engine.quran import Quran, Verse, skeleton

from tests.parity.quran import TEXT

PLAIN = TEXT.with_name("tanzil-simple-plain-1.1.txt")
SIMPLE = TEXT.with_name("tanzil-simple-1.1.txt")
MASAQ_SUM = "777d0cc8f24f4c17d07ad83a522056fe7ebd5c83dbbae86161f1fdc95aaca900"
"""As Mendeley Data lists it for version 5, which is under CC BY 4.0. Of version 6 the files are the same, but it says
that nobody may use them commercially. So it is version 5 that we use, and name."""

Part = dict[str, str]
"""A line of MASAQ: what it says of a part of a word."""

VERBS = {"PV", "IV", "CV", "PV_PASS", "IV_PASS"}
SUBJECTS = {"AGNT", "PASS_SUBJ", "SUBJ_COP_V"}
"""Of a verb, of one in the passive, and of `kana` and its like."""
SAYING = {"قال", "قول", "قل", "قيل"}
"""Its forms, without what is joined before and behind. Of what is said, a noun in the nominative stays with it, also
when it begins a sentence: "say" / "relief" (2:58), "so they said" / "shall mortals guide us" (64:6). "O Moses" and a
sentence that begins with another word may begin a caption, and so may what follows "what they say" (5:73)."""
NO_NOUNS = ("PRON", "REL_PRON", "DEM_PRON", "INTERROG", "PREP", "OTHER", "CONDITION_PART", "NEG_PART", "IV", "CV")
"""A caption may begin with "those who", "this" or "how many", and with a clause that is a subject: a noun binds.
"Whoever" and "what" it often takes for "from" (PREP, 3:83) or for a particle ("than we have strength to bear",
2:286)."""


def _places(text: str) -> set[tuple[Verse, int]]:
    """ "2:118:9": the ninth word of 2:118."""
    return {((surah, ayah), word) for surah, ayah, word in (map(int, place.split(":")) for place in text.split())}


_MISSED = _places(
    "2:118:9 5:11:9 11:107:4 2:83:19 2:91:23 4:13:8 5:87:16 7:197:6 12:23:18 18:31:15 27:45:8 33:39:2 34:45:10 26:19:1"
)
"""Verbs in which MASAQ is wrong or silent. Before their subject: "or a sign come to us", "when a people thought", "as
long as the heavens last". Before their object: "and establish / prayer", "has made good / my dwelling" and the
like. And 26:19, "and thou didst / thy deed": a noun made from its own verb, as in "punish / twice" (9:101), has no mark
elsewhere, but here it is what was done. They were found in the reviews."""
_OF_ANOTHER = _places(
    "2:59:3 2:59:12 3:151:5 3:186:14 5:85:4 8:12:15 9:40:35 9:98:6 9:99:10 16:85:4 16:86:4 16:96:10 18:49:22 18:56:17"
    " 19:76:4 22:72:10 24:57:4 30:29:4 41:27:3 42:49:10 42:49:14 42:50:7 45:10:8 57:27:16 73:17:4 74:31:20 76:12:3"
    " 2:229:14 2:283:16 7:137:5 13:22:10 16:56:4 16:81:5 25:49:7 43:16:4"
    " 4:81:12 12:66:23 28:28:14 58:3:8 58:8:33"
)
"""Verbs before the object of an earlier one: "We shall cast into the hearts of those who disbelieve / terror" (3:151).
MASAQ does not say whose object a word is. The last five are verbs of saying at the end of "what they say"."""

_APART = {((20, 94), 2): 3, ((38, 26), 1): 2, ((72, 16), 1): 2}
"""Words that they write as so many, with other letters than the text: "O son of my mother", "O David", "and if"."""


def laid(quran: Quran, other: Quran) -> dict[str, list[str]]:
    """The words of another spelling, as many in each verse as the text has. It writes "O people" as two words, and the
    text as one. What is shown before a word, the sign of a section, stays there, as in the table that this replaces."""
    words = [shown.partition(word.split()[0])[0] + word for word, shown in zip(other.words, other.shown, strict=True)]
    return {
        f"{verse[0]}:{verse[1]}": _joined(
            verse, [quran.words[n] for n in quran.numbers(verse)], [words[n] for n in other.numbers(verse)]
        )
        for verse in quran.verses
    }


def _joined(verse: Verse, words: Sequence[str], others: Sequence[str]) -> list[str]:
    if len(words) == len(others):
        return list(others)
    found: list[str] = []
    at = 0
    for n, word in enumerate(words):
        one, two = (skeleton("".join(others[at : at + size])) for size in (1, 2))
        two_are_one = one != skeleton(word) == two
        size = _APART.get((verse, n + 1), 2 if two_are_one else 1)
        found.append(" ".join(others[at : at + size]))
        at += size
    if at != len(others) or not all(found):
        raise ValueError(f"{verse}: cannot be laid along each other: {' '.join(words)} / {' '.join(others)}")
    return found


def grammar(masaq: Path) -> dict[Verse, list[list[Part]]]:
    """For each verse its words, for each word the lines of its parts."""
    if hashlib.sha256(masaq.read_bytes()).hexdigest() != MASAQ_SUM:
        raise SystemExit(f"{masaq} is not MASAQ.csv of version 5")
    verses: defaultdict[Verse, dict[int, list[Part]]] = defaultdict(dict)
    with masaq.open(encoding="utf-8-sig", newline="") as file:
        for line in csv.DictReader(file):
            verse = verses[(int(line["Sura_No"]), int(line["Verse_No"]))]
            verse.setdefault(int(line["Word_No"]), []).append(line)
    return {verse: [words[n] for n in sorted(words)] for verse, words in verses.items()}


def bound(spelling: dict[str, list[str]], parsed: dict[Verse, list[list[Part]]]) -> dict[str, str]:
    """MASAQ writes "wherever" as one word and the text as two, and leaves out a word or two: a word that has no
    counterpart there gets no mark."""
    marks = {}
    for (surah, ayah), theirs in parsed.items():
        ours = [skeleton(word) for word in spelling[f"{surah}:{ayah}"]]
        counterpart = dict(enumerate(theirs))
        if len(ours) != len(theirs):
            blocks = SequenceMatcher(None, ours, [skeleton(word[0]["Word"]) for word in theirs], autojunk=False)
            counterpart = {
                first + n: theirs[start + n]
                for _, first, last, start, end in blocks.get_opcodes()
                if last - first == end - start
                for n in range(last - first)
            }
        marks[f"{surah}:{ayah}"] = "".join(
            str(
                int(
                    (place := ((surah, ayah), n + 1)) in _MISSED
                    or place not in _OF_ANOTHER
                    and (n in counterpart and n + 1 in counterpart and _binds(counterpart[n], counterpart[n + 1]))
                )
            )
            for n in range(len(ours))
        )
    return marks


def _binds(word: list[Part], after: list[Part]) -> bool:
    """Is the one a verb, and the next one a noun that is its subject, its object or what is said? When the verb has its
    subject joined to it, a subject is that of an earlier verb: "fair-seeming to those who disbelieve is the life of the
    world" (2:212)."""
    stem, next_ = _stem(word), _stem(after)
    if stem["Morph_Tag"] in VERBS and not next_["Morph_Tag"].startswith(NO_NOUNS):
        if next_["Syntactic_Role"] == "OBJ" and next_["Case_Mood"] == "ACCUSATIVE" and not _begins_anew(after):
            return True
        if stem["Segmented_Word"] in SAYING and next_["Case_Mood"] == "NOMINATIVE":
            return True
    has_one = any(part["Syntactic_Role"] in SUBJECTS for part in word)
    return not has_one and _is_verb(word) and _is_subject(after)


def _is_verb(word: list[Part]) -> bool:
    """Before a subject MASAQ calls some verbs a noun or a particle ("God knows", 2:187). Then it says no role of them,
    and no pronoun is joined to them."""
    stem = _stem(word)
    mistaken = not stem["Syntactic_Role"] and not any("PRON" in part["Morph_Tag"] for part in word)
    return stem["Morph_Tag"] in VERBS or mistaken


def _is_subject(word: list[Part]) -> bool:
    stem = _stem(word)
    nominative = stem["Case_Mood"] == "NOMINATIVE"
    if stem["Morph_Tag"].startswith(NO_NOUNS) or stem["Case_Mood"] == "ACCUSATIVE":
        return False
    if stem["Morph_Tag"] in VERBS and not nominative:
        return False
    if _begins_anew(word):
        return False
    roles = {part["Syntactic_Role"] for part in word if part is stem or part["Morph_Tag"] == "DET"} - {""}
    return bool(roles & SUBJECTS) or (not roles and nominative)  # of a few nouns it says no role


def _begins_anew(word: list[Part]) -> bool:
    """ "And God": something is joined before it, and not only the article."""
    return any(part["Morph_Type"] == "Prefix" and part["Morph_Tag"] != "DET" for part in word)


def _stem(word: list[Part]) -> Part:
    return next(part for part in word if part["Morph_Type"] == "Stem")


def notice() -> str:
    return "\n".join(
        line for text in (PLAIN, SIMPLE) for line in text.read_text(encoding="utf-8").splitlines() if line[:1] == "#"
    )


def everyday_spelling() -> dict[str, list[str]]:
    return laid(Quran(TEXT), Quran(PLAIN))


def spelling_of_reading() -> dict[str, list[str]]:
    return laid(Quran(TEXT), Quran(SIMPLE))


def write_table(folder: Path, name: str, table: dict[str, Any]) -> None:
    _write(folder / name, json.dumps(table, ensure_ascii=False, indent=0) + "\n")


def _write(file: Path, text: str) -> None:
    """In older folders of models one is a link, and who writes to a link writes to engine1-fork's own file."""
    file.unlink(missing_ok=True)
    file.write_text(text, encoding="utf-8")


def write_spellings(folder: Path) -> dict[str, dict[str, list[str]]]:
    """Both, with the notice that Tanzil wants beside them."""
    made = {"spelling.json": everyday_spelling(), "read_as.json": spelling_of_reading()}
    for name, table in made.items():
        write_table(folder, name, table)
    _write(folder / "tanzil.txt", notice())
    return made


def differ(made: dict[str, Any], there: dict[str, Any]) -> list[str]:
    """A line for each word that is other."""
    if made.keys() != there.keys():
        raise ValueError("other verses")
    return [
        f"{verse}:{n + 1}  {''.join(there[verse][n : n + 1])!r} there, {''.join(made[verse][n : n + 1])!r} here"
        for verse in made
        for n in range(max(len(made[verse]), len(there[verse])))
        if there[verse][n : n + 1] != made[verse][n : n + 1]
    ]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("masaq", type=Path)
    parser.add_argument("tables", type=Path)
    parser.add_argument("--beside", type=Path)
    asked = parser.parse_args()
    parsed = grammar(asked.masaq)
    asked.tables.mkdir(exist_ok=True)
    made: dict[str, dict[str, Any]] = {**write_spellings(asked.tables)}
    made["bound.json"] = bound(made["spelling.json"], parsed)
    write_table(asked.tables, "bound.json", made["bound.json"])
    for name, table in made.items():
        print(f"{name}: {len(table)} verses, {sum(map(len, table.values()))} words")
        if asked.beside:
            others = differ(table, json.loads((asked.beside / name).read_text(encoding="utf-8")))
            print(f"  {len(others)} words are other", *others, sep="\n  ")


if __name__ == "__main__":
    main()
