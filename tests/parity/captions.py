"""Whole caption files: does our `render` write what engine1-fork writes, of the same Recognitions?

    python -m tests.parity recognitions REFERENCE FOLDER            writes the Recognitions of both kinds to FOLDER
    /usr/bin/python3 -B -m tests.parity.render_engine1 REFERENCE FOLDER recordings|made-up [ID ...]
                                                                    engine1-fork's captions of them (see there)
    python -m tests.parity captions REFERENCE FOLDER SOURCES [--source ID ...]        ours beside them

The real ones are the reference's results, of the fast set or with `--census` of the census. In the Source that these
were written in, Yusuf Ali, ours are held against the results themselves too: that is what engine1-fork gave in one go,
without any code of ours in between. The made-up ones take every verse of the Quran once, in captions of all sizes, and
do what the real ones do seldom or never: go back in the middle of a verse, leave words out, go on into the next verse
within one caption. Whatever a caption file holds is compared, and nothing may differ, but for one thing: engine1-fork
loses the end of a few short verses with a long translation, and `render` does not. The text of a caption that shows one
of them must be the one that `render` gives when it has that fault too (`with_the_fault`), and the answer names them. A
caption of ours that shows such a verse alone and whole must have all of its translation.
"""

import copy
import json
import random
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from projectq_contracts.recognition import Recognition
from projectq_engine import EngineError, Sources, render
from projectq_engine.quran import Quran, Verse
from projectq_engine.rendering.sources import Known, Source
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
"""The verses that engine1-fork cuts off. They are found by the cause: one more or less is told, and is wrong."""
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
    return found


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


class _WithTheFault(Known):
    def recited_to(self, _: int) -> Known:
        return self


def with_the_fault(source: Source) -> tuple[Source, set[Verse]]:
    """The same Source as engine1-fork divides it, and the verses of which it loses the end: it gives an Arabic word 8
    words of a translation at most, and shows "The mutual rivalry for piling" for all of 102:1 in Yusuf Ali."""
    faulty = copy.copy(source)
    faulty.known = lambda verse: _WithTheFault(**vars(source.known(verse)))  # type: ignore[assignment]
    return faulty, {verse for verse in source.texts if (known := source.known(verse)).ends[-1] < len(known.tokens)}


def not_whole(body: dict[str, Any], source: Source, captions: list[int]) -> Iterator[Difference]:
    """Those of these captions of ours that show one verse alone and whole, and not all of its translation."""
    for n in captions:
        shown = [(verse["surah"], verse["ayah"], *verse["words"]) for verse in body["captions"][n]["verses"]]
        surah, ayah, first, last = shown[0]
        whole = len(shown) == 1 and (first, last) == (1, source.shared.quran.length[surah, ayah])
        if whole and body["captions"][n]["text"] != source.texts[surah, ayah]:
            yield Difference(f"captions[{n}].text, mended", source.texts[surah, ayah], body["captions"][n]["text"])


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


def same_as_result(ours: dict[str, Any], found: dict[str, Any]) -> Iterator[Difference]:
    said = {
        "texts": [c["text"] for c in ours["captions"]],
        "repeated": [c.get("repeated", False) for c in ours["captions"]],
        "surahs": ours["surahs"],
        "review": ours["review"],
    }
    yield from differences(said, from_result(found))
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
    heard = recognitions(of_result)
    wrong = 0
    for id_ in only or free_to_show(reference / "tree"):
        if id_ not in tables.ids:
            print(f"{id_}: MISSING: it has no tables")
            wrong += 1
            continue
        faulty, short = with_the_fault(tables[id_])
        if other := short ^ LOSES_THE_END.get(id_, set()):
            print(f"{id_}: engine1-fork loses the end of other verses than before: {sorted(other)}")
            wrong += 1
        differ = absent = with_result = captions = mended = 0
        for name, recognised in heard.items():
            file = folder / id_ / f"{name}.json"
            if not file.exists():
                absent += 1
                continue
            try:
                ours = render(recognised, tables[id_]).model_dump(by_alias=True, exclude_none=True)
                again = showing(ours, short)
                as_there = render(recognised, faulty).captions if again else []
            except EngineError as error:
                print(f"  {id_} {name}: {error}")
                differ += 1
                continue
            captions += len(ours["captions"])
            mended += len(again)
            found = list(not_whole(ours, tables[id_], again))
            for n in again:
                ours["captions"][n]["text"] = as_there[n].text
            found += differences(ours, json.loads(file.read_text(encoding="utf-8")))
            if name in of_result and of_result[name]["translation"]["id"] == id_:
                with_result += 1
                found += same_as_result(ours, of_result[name])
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
            f"COMPARED WITH engine1-fork's FAULT PUT BACK: the text of {mended} captions that show a verse of which it "
            f"loses the end: {', '.join(f'{surah}:{ayah}' for surah, ayah in sorted(short)) or 'there is none'}",
            flush=True,
        )
        wrong += differ + absent
    return wrong
