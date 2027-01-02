"""Whole caption files: does our `render` write what engine1-fork writes, of the same Recognitions?

    python -m tests.parity recognitions REFERENCE FOLDER            writes the Recognitions of both kinds to FOLDER
    /usr/bin/python3 -B -m tests.parity.render_engine1 REFERENCE FOLDER recordings|made-up [ID ...]
                                                                    engine1-fork's captions of them (see there)
    python -m tests.parity captions REFERENCE FOLDER SOURCES [--source ID ...]        ours beside them

The real ones are the reference's results, of the fast set or with `--census` of the census. In the Source that these
were written in, Yusuf Ali, ours are held against the results themselves too: that is what engine1-fork gave in one go,
without any code of ours in between. Not so when SOURCES were made of another reference, as the printed translations are
(learn_tables.py). The made-up ones take every verse of the Quran once, in captions of all sizes, and do what the real
ones do seldom or never: go back in the middle of a verse, leave words out, go on into the next verse within one
caption. Whatever a caption file holds is compared, and nothing may differ.

engine1-fork loses the end of a few short verses with a long translation, and `render` does not. So `render_engine1`
gives it that end, and the captions must be the same there too. The last made-up recitations are of these verses only:
each in every way in which it can be recited once or twice, whole or in part.
"""

import itertools
import json
import random
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from projectq_contracts.recognition import Recognition
from projectq_engine import EngineError, Sources, render
from projectq_engine.quran import Quran, Verse
from projectq_engine.rendering.sources import Source
from projectq_workers.engine1.recognition import ABOUT_THE_FILE, recognition
from projectq_workers.engine1.recognition import TEXT as EDITION

from tests.parity.make_sources import free_to_show
from tests.parity.quran import TEXT, same_writing
from tests.parity.recordings import Recording
from tests.parity.results import MADE_BY

MADE_UP = "made-up-"
ROUNDING = 0.11
"""Percent. A result adds up the captions' lengths before they are rounded, a caption file those that it shows. The most
that this made was 0.1, in 21 of the 514 recordings of the census."""
LOSES_THE_END = {
    "yusuf_ali": {(68, 20), (102, 1)},
    "french_hamidullah": {(56, 10)},
    "hindi_umari": {(77, 4)},
    "persian_rwwad": {(55, 64), (85, 3), (92, 7), (92, 10)},
    "russian_kuliev": {(81, 7), (83, 9), (83, 20), (89, 10), (94, 7), (101, 9)},
    "spanish_garcia": {(26, 60)},
}
"""The verses that engine1-fork cuts off. They are found by the cause (`cut_off`): one more or less is wrong."""
_SHOWN = 20
"""Differences of one file that are printed."""
_TOGETHER = 40
"""Verses of one made-up recitation."""


def results(reference: Path, recordings: Iterable[Recording]) -> Iterator[tuple[str, dict[str, Any]]]:
    """What engine1-fork gave for each recording that it did not refuse."""
    for recording in recordings:
        document = json.loads((reference / "results" / recording.name / "result.json").read_text(encoding="utf-8"))
        if "error" not in document["json"]:
            yield recording.name, document["json"]


def write_recognitions(reference: Path, recordings: Iterable[Recording], folder: Path) -> int:
    made = recognitions(dict(results(reference, recordings)))
    (folder / "recognitions").mkdir(parents=True, exist_ok=True)
    for name, heard in made.items():
        (folder / "recognitions" / f"{name}.json").write_text(heard.to_json(), encoding="utf-8")
    return len(made)


def recognitions(found: dict[str, dict[str, Any]]) -> dict[str, Recognition]:
    """The Recognitions of both kinds."""
    return {name: recognition(result, MADE_BY) for name, result in found.items()} | made_up()


def made_up() -> dict[str, Recognition]:
    """The same ones every time."""
    quran, chance = Quran(TEXT), random.Random(5)
    found = {}
    for first in range(0, len(quran.verses), _TOGETHER):
        longest = chance.choice([3, 6, 9, 14, 30])
        captions: list[list[int]] = []
        for verse in quran.verses[first : first + _TOGETHER]:
            words = list(quran.numbers(verse))
            if chance.random() < 0.1:
                captions.append(list(quran.formulas[chance.choice(["basmala", "istiadha"])]))
            cut = _cut(words, longest, chance)
            way = chance.random()
            if way < 0.15:  # the whole verse again, partly in the same captions
                again = cut if chance.random() < 0.5 else _cut(words, longest, chance)
                cut = cut + again[chance.randrange(len(again)) :]
            elif way < 0.3:  # back to an earlier caption, and on from there
                back = chance.randrange(len(cut))
                cut = cut[: chance.randrange(back, len(cut)) + 1] + cut[back:]
            elif way < 0.4 and len(cut) > 1:  # a part is never recited
                del cut[chance.randrange(len(cut))]
            elif way < 0.45 and len(words) > 4:  # a word is left out inside a caption
                cut = [words[:2] + words[3:]]
            elif way < 0.55 and captions and max(captions[-1]) < quran.count:  # on into this verse without a cut
                captions[-1] = captions[-1] + cut.pop(0)
            captions += cut
        found[f"{MADE_UP}{first // _TOGETHER:03}"] = _recited(quran, captions, chance)
    short = [_every_way(quran.numbers(verse)) for verse in sorted(set().union(*LOSES_THE_END.values()))]
    for n in range(max(map(len, short))):  # what is said of one verse changes nothing in another
        captions = [caption for ways in short for caption in ways[n % len(ways)]]
        found[f"{MADE_UP}short-{n:03}"] = _recited(quran, captions, chance)
    return found


def _every_way(words: range) -> list[list[list[int]]]:
    """All that can be said of a verse in one pass, words left out or not, and each of it after each other."""

    def after(at: int) -> Iterator[list[list[int]]]:
        for first, last in itertools.combinations(range(at, len(words) + 1), 2):
            caption = list(words[first:last])
            yield [caption]
            yield from ([caption, *more] for more in after(last))

    once = list(after(0))
    return once + [one + other for one, other in itertools.product(once, once)]


def _cut(words: Sequence[int], longest: int, chance: random.Random) -> list[list[int]]:
    found, at = [], 0
    while at < len(words):
        size = chance.randint(1, longest)
        found.append(list(words[at : at + size]))
        at += size
    return found


def _recited(quran: Quran, captions: list[list[int]], chance: random.Random) -> Recognition:
    words: list[dict[str, Any]] = []
    cuts: list[dict[str, Any]] = []
    time = 0
    for caption in captions:
        cut: dict[str, Any] = {"first": len(words), "start": time}
        for number in caption:
            words.append({"ref": quran.ref(number), "start": time, "end": time + 350})
            time += 10 * chance.randint(30, 90)
        cut |= {"last": len(words) - 1, "end": time - 10 * chance.randint(0, 20)}
        if chance.random() < 0.05:
            cut["doubt"] = ["weak_sound"]
        if chance.random() < 0.05:
            cut["quoted"] = True
        cuts.append(cut)
    codes = ["words_missing", "verse_open_end", "quoted_in_speech", "words_skipped", "mostly_unexplained"]
    notes = [{"code": code} for code in codes if chance.random() < 0.1]
    length = time + 10 * chance.randint(0, 3000)
    made = {"format": 1, "text": EDITION, "made_by": MADE_BY, "duration": length, "sound": time, "unexplained": 0}
    return Recognition.model_validate(made | {"words": words, "captions": cuts, "notes": notes})


class Difference(NamedTuple):
    at: str
    reference: Any
    new: Any


def differences(ours: Any, other: Any, at: str = "") -> Iterator[Difference]:
    """Every place where two documents are not the same."""
    if isinstance(ours, dict) and isinstance(other, dict):
        for name in sorted(ours.keys() | other.keys()):
            yield from differences(ours.get(name), other.get(name), f"{at}.{name}" if at else name)
    elif isinstance(ours, list) and isinstance(other, list) and len(ours) == len(other):
        for n, (one, two) in enumerate(zip(ours, other, strict=True)):
            yield from differences(one, two, f"{at}[{n}]")
    elif ours != other:
        yield Difference(at, other, ours)


def cut_off(source: Source) -> set[Verse]:
    """The verses of which engine1-fork loses the end: it gives an Arabic word 8 words of a translation at most."""
    return {verse for verse in source.texts if (known := source.known(verse)).ends[-1] < len(known.tokens)}


def showing(body: dict[str, Any], verses: set[Verse]) -> list[int]:
    """The captions of a file that show one of these verses."""
    return [
        n
        for n, caption in enumerate(body["captions"])
        if any((verse["surah"], verse["ayah"]) in verses for verse in caption.get("verses", ()))
    ]


def from_result(found: dict[str, Any]) -> dict[str, Any]:
    """What a result of engine1-fork says that a caption file says as well, in the caption file's words."""
    summary = found["summary"]
    reasons = [r for r in summary["review_reasons"] if r not in ABOUT_THE_FILE]  # `prepare` says these of an upload
    return {
        "texts": [s["en"] for s in found["segments"]],
        "repeated": [bool(s.get("repeat")) for s in found["segments"]],
        "surahs": [{"surah": s["surah"], "name": s["name_en"], "ayahs": s["ayahs"]} for s in summary["surahs"]],
        "review": {"needed": bool(reasons), "reasons": reasons},
    }


def same_as_result(ours: dict[str, Any], found: dict[str, Any], short: set[Verse]) -> Iterator[Difference]:
    """short: the verses that are cut off in a result. The text of a caption that shows one is compared in the file."""
    said = {
        "texts": [c["text"] for c in ours["captions"]],
        "repeated": [c.get("repeated", False) for c in ours["captions"]],
        "surahs": ours["surahs"],
        "review": ours["review"],
    }
    not_here = {f"texts[{n}]" for n in showing(ours, short)}
    yield from (difference for difference in differences(said, from_result(found)) if difference.at not in not_here)
    percent = "recitation_percent"
    if abs(ours[percent] - found["summary"][percent]) > ROUNDING:
        yield Difference(percent, found["summary"][percent], ours[percent])
    for n, (caption, segment) in enumerate(zip(ours["captions"], found["segments"], strict=True)):
        if not same_writing(caption["arabic"], segment["ar"]):
            yield Difference(f"arabic[{n}]", segment["ar"], caption["arabic"])


def compare_captions(
    reference: Path, recordings: Sequence[Recording], folder: Path, sources: Path, only: Sequence[str]
) -> int:
    """How many caption files differ or are missing. Prints each difference, and what was compared. only: these Sources,
    and not all that engine1-fork may show."""
    tables = Sources(sources)
    print(f"the tables: {tables.name}, of {len(tables.ids)} Sources")
    of_result = dict(results(reference, recordings))
    made_of = json.loads((sources / "made_by.json").read_text(encoding="utf-8"))["reference"]
    same_texts = made_of == (reference / "commit.txt").read_text(encoding="utf-8").strip()
    heard = recognitions(of_result)
    wrong = 0
    for id_ in only or free_to_show(reference / "tree"):
        if id_ not in tables.ids:
            print(f"{id_}: MISSING: it has no tables")
            wrong += 1
            continue
        short = cut_off(tables[id_])
        if other := short ^ LOSES_THE_END.get(id_, set()):
            print(f"{id_}: engine1-fork loses the end of other verses than before: {sorted(other)}")
            wrong += 1
        differ = absent = with_result = captions = given = 0
        for name, recognised in heard.items():
            file = folder / id_ / f"{name}.json"
            if not file.exists():
                absent += 1
                continue
            try:
                ours = render(recognised, tables[id_]).model_dump(by_alias=True, exclude_none=True)
            except EngineError as error:
                print(f"  {id_} {name}: not rendered: {error}")
                differ += 1
                continue
            captions += len(ours["captions"])
            given += len(showing(ours, short))
            found = list(differences(ours, json.loads(file.read_text(encoding="utf-8"))))
            if same_texts and name in of_result and of_result[name]["translation"]["id"] == id_:
                with_result += 1
                found += same_as_result(ours, of_result[name], short)
            differ += bool(found)
            for difference in found[:_SHOWN]:
                print(f"  {id_} {name}: {difference.at}")
                print(f"      reference: {difference.reference!r}\n      new:       {difference.new!r}")
            if len(found) > _SHOWN:
                print(f"  {id_} {name}: and {len(found) - _SHOWN} more differences")
        real = len(of_result)
        print(
            f"{id_}: {len(heard) - absent} files, of {real} recordings and {len(heard) - real} made up; "
            f"{captions} captions; {with_result} against the result itself too. "
            f"DIFFERENT: {differ}. MISSING: {absent}. "
            f"{given} captions show a verse whose end engine1-fork loses, and was given: "
            f"{', '.join(f'{surah}:{ayah}' for surah, ayah in sorted(short)) or 'there is none'}",
            flush=True,
        )
        wrong += differ + absent
    return wrong
