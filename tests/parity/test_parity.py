"""The comparison, on made-up differences of every class: one that never fails would prove nothing."""

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from projectq_contracts.recognition import Cut, Note, Recognition, Word

from tests.parity.compare import Difference, compare
from tests.parity.quran import arabic
from tests.parity.recordings import Recording, census, fast_set
from tests.parity.report import read_verdicts, report
from tests.parity.results import Result, read

EXAMPLES = Path(__file__).parents[2] / "packages/contracts/examples/recognition/good"
SOUND = "5e" * 32
Document = dict[str, Any]
Change = Callable[[Document], object]


def recognition(name: str, *changes: Change) -> Recognition:
    document = json.loads((EXAMPLES / f"{name}.json").read_text(encoding="utf-8"))
    for change in changes:
        change(document)
    return Recognition.model_validate_json(json.dumps(document))


def heard(r: Recognition, **more: Any) -> Result:
    return replace(Result(r, None, SOUND, frozenset()), **more)


def differences(name: str, *changes: Change, before: Change = lambda r: None) -> list[Difference]:
    """Between an example and the same one changed; `before` changes both."""
    return compare(heard(recognition(name, before)), heard(recognition(name, before, *changes)))


def later(where: str, n: int, field: str, ms: int) -> Change:
    def change(r: Document) -> None:
        r[where][n][field] += ms

    return change


def without_word(n: int) -> Change:
    """Word `n` is not recognised; the captions close up behind it."""

    def change(r: Document) -> None:
        del r["words"][n]
        for c in r["captions"]:
            c["first"] -= c["first"] > n
            c["last"] -= c["last"] >= n

    return change


def one_caption_of(first: int) -> Change:
    """The caption and the one after it become one."""

    def change(r: Document) -> None:
        one, two = r["captions"][first : first + 2]
        r["captions"][first : first + 2] = [{**one, "last": two["last"], "end": two["end"]}]

    return change


# weak-evidence: 23 words, no notes, 30020 long. Its captions, with the end of the last word and what comes next:
#   0: words 0-1    120 to 2000,   1960;  the next begins at 2000
#   1: words 2-6   2000 to 9130,   9000;                     9180
#   2: words 7-10  9180 to 13340, 12420;                    13750
#   5: word 22    29250 to 30020, 30060;  the last one, `weak_sound`: it ends 40 before its word does
# starts-inside-a-verse: 4 words and one note, verse_open_start from 0 to 300, of which 300 voiced.
# repeated-verse: 26:217 said twice, words 0-3 and 4-7.


def test_two_equal_results_are_the_same() -> None:
    for example in EXAMPLES.glob("*.json"):
        assert differences(example.stem) == []


@pytest.mark.parametrize(
    "change", [lambda r: r["made_by"].update(build="new"), lambda r: r["words"][0].update({"break": 0.5})]
)
def test_who_made_it_and_what_the_reference_does_not_write_are_no_difference(change: Change) -> None:
    assert differences("weak-evidence", change) == []


@pytest.mark.parametrize(
    ("name", "changes", "what"),
    [
        ("weak-evidence", [later("captions", 2, "end", 100)], ["a caption ends elsewhere"]),
        ("weak-evidence", [later("captions", 1, "end", -100)], ["a caption ends elsewhere"]),
        ("weak-evidence", [later("words", 0, "end", 100)], ["a word ends elsewhere"]),
        ("weak-evidence", [later("words", 0, "end", -100)], ["a word ends elsewhere"]),
        (  # the ends of two words moved by 30, so what they explain may change by that and a step of 10 for each
            "weak-evidence",
            [later("words", 0, "end", 10), later("words", 3, "end", -20), lambda r: r.update(unexplained=260)],
            ["how much is unexplained", "a word ends elsewhere", "a word ends elsewhere"],
        ),
        *(("starts-inside-a-verse", [later("notes", 0, t, 100)], ["a note moved"]) for t in ("start", "end", "voiced")),
    ],
)
def test_an_end_that_moved_a_little_is_timing_only(name: str, changes: list[Change], what: list[str]) -> None:
    assert [(d.kind, d.what) for d in differences(name, *changes)] == [("timing", w) for w in what]


@pytest.mark.parametrize(
    ("name", "changes", "what", "reference", "new"),
    [
        (
            "weak-evidence",
            [later("captions", 1, "end", -131)],
            "a caption vanishes before its last word is finished",
            "18:1:3-7 until 0:09.130, its last word 0:09.000",
            "18:1:3-7 until 0:08.999, its last word 0:09.000",
        ),
        (  # also when the new engine says that the word was finished by then
            "weak-evidence",
            [later("captions", 1, "end", -140), later("words", 6, "end", -50)],
            "a caption vanishes before its last word is finished",
            "18:1:3-7 until 0:09.130, its last word 0:09.000",
            "18:1:3-7 until 0:08.990, its last word 0:08.950",
        ),
        (  # also when the caption ends as before, and its word later
            "weak-evidence",
            [later("words", 1, "end", 50)],
            "a caption vanishes before its last word is finished",
            "18:1:1-2 until 0:02.000, its last word 0:01.960",
            "18:1:1-2 until 0:02.000, its last word 0:02.010",
        ),
        (  # also when the reference's vanished too, but by less
            "weak-evidence",
            [later("words", 22, "end", 10)],
            "a caption vanishes before its last word is finished",
            "18:2:4 until 0:30.020, its last word 0:30.060",
            "18:2:4 until 0:30.020, its last word 0:30.070",
        ),
        *(
            (
                "weak-evidence",
                [later("captions", n, "end", ms)],
                "a caption ends elsewhere",
                f"{words} until {before}",
                f"{words} until {after}",
            )
            for n, ms, words, before, after in (
                (2, 101, "18:1:8-11", "0:13.340", "0:13.441"),
                (1, -101, "18:1:3-7", "0:09.130", "0:09.029"),
            )
        ),
        (
            "weak-evidence",
            [later("words", 0, "end", 101)],
            "a word ends elsewhere",
            "18:1:1 until 0:00.880",
            "18:1:1 until 0:00.981",
        ),
        (
            "weak-evidence",
            [later("words", 0, "end", -101)],
            "a word ends elsewhere",
            "18:1:1 until 0:00.880",
            "18:1:1 until 0:00.779",
        ),
        (
            "weak-evidence",
            [later("captions", 0, "start", 10)],
            "a caption begins elsewhere",
            "18:1:1-2 at 0:00.120",
            "18:1:1-2 at 0:00.130",
        ),
        (
            "weak-evidence",
            [later("words", 1, "start", -10)],
            "a word begins elsewhere",
            "18:1:2 at 0:01.040",
            "18:1:2 at 0:01.030",
        ),
        (
            "weak-evidence",
            [later("captions", 0, "end", 10)],
            "a caption runs into the next one",
            "18:1:1-2: by 0 ms",
            "18:1:1-2: by 10 ms",
        ),
        (
            "weak-evidence",
            [without_word(3)],
            "other words",
            "18:1:3-7 from 0:02.000 to 0:09.130",
            "18:1:3 18:1:5-7 from 0:02.000 to 0:09.130",
        ),
        (
            "weak-evidence",
            [lambda r: r["words"][3].update(ref="18:4:4")],
            "other words",
            "18:1:3-7 from 0:02.000 to 0:09.130",
            "18:1:3 18:4:4 18:1:5-7 from 0:02.000 to 0:09.130",
        ),
        (
            "weak-evidence",
            [one_caption_of(0)],
            "another cut",
            "18:1:1-2 from 0:00.120 to 0:02.000 | 18:1:3-7 from 0:02.000 to 0:09.130",
            "18:1:1-7 from 0:00.120 to 0:09.130",
        ),
        (
            "weak-evidence",
            [lambda r: r["captions"][0].update(doubt=["too_fast"])],
            "another doubt",
            "18:1:1-2: none",
            "18:1:1-2: too_fast",
        ),
        (
            "weak-evidence",
            [lambda r: r["captions"][5].pop("doubt")],
            "another doubt",
            "18:2:4: weak_sound",
            "18:2:4: none",
        ),
        (
            "weak-evidence",
            [lambda r: r["captions"][0].update(quoted=True)],
            "another quoted",
            "18:1:1-2: none",
            "18:1:1-2: True",
        ),
        (
            "weak-evidence",
            [lambda r: r["notes"].append({"code": "words_skipped", "words": ["18:1:4"]})],
            "a new note",
            "",
            '{"code":"words_skipped","words":["18:1:4"]}',
        ),
        ("no-recitation", [lambda r: r["notes"].clear()], "a note is gone", '{"code":"no_recitation_found"}', ""),
        ("weak-evidence", [lambda r: r.update(sound=27640)], "how much sound", "27650 ms", "27640 ms"),
        ("weak-evidence", [lambda r: r.update(unexplained=220)], "how much is unexplained", "210 ms", "220 ms"),
        (  # one word's end moved by 20: 30 is the most that follows from it
            "weak-evidence",
            [later("words", 0, "end", 20), lambda r: r.update(unexplained=250)],
            "how much is unexplained",
            "210 ms",
            "250 ms",
        ),
        ("weak-evidence", [lambda r: r.update(duration=30030)], "the length", "30020 ms", "30030 ms"),
    ],
)
def test_anything_else_is_structural(name: str, changes: list[Change], what: str, reference: str, new: str) -> None:
    found = [d for d in differences(name, *changes) if d.kind == "structural"]
    assert [(d.what, d.reference, d.new) for d in found] == [(what, reference, new)]


@pytest.mark.parametrize("time", ["start", "end", "voiced"])
def test_a_note_does_not_move_far(time: str) -> None:
    [found] = differences("starts-inside-a-verse", later("notes", 0, time, 101))
    assert (found.kind, found.what) == ("structural", "a note moved")


@pytest.mark.parametrize("change", [{"probably_recited": True}, {"words": ["53:24:1"]}, {"code": "words_missing"}])
def test_a_note_about_something_else_is_another_note(change: Document) -> None:
    found = differences("starts-inside-a-verse", lambda r: r["notes"][0].update(change))
    assert [d.what for d in found] == ["a new note", "a note is gone"]


def test_of_two_notes_alike_the_nearer_one_is_meant() -> None:
    def two(r: Document) -> None:
        r["notes"] = [{"code": "sound_not_captioned", "start": t, "end": t + 500} for t in (1000, 9000)]

    assert [d.what for d in differences("weak-evidence", lambda r: r["notes"].pop(0), before=two)] == ["a note is gone"]
    found = differences("weak-evidence", lambda r: r["notes"].reverse(), before=two)
    assert [(d.kind, d.what) for d in found] == [("structural", "notes in another order")]


WORSE: list[Change] = [
    later("captions", 1, "end", -2000),
    later("captions", 0, "start", 700),
    later("captions", 1, "end", 60),
    lambda r: r["captions"][0].update(quoted=True),
    later("words", 1, "end", 50),
    lambda r: r.update(unexplained=9000),
    lambda r: r.update(duration=35000),
    lambda r: r["words"][15].update(ref="18:9:1"),
]


@pytest.mark.parametrize("found_already", [one_caption_of(0), without_word(3)])
@pytest.mark.parametrize("worse", WORSE)
def test_no_difference_hides_another(found_already: Change, worse: Change) -> None:
    """The verdict on a harmless cut must not cover what else is wrong there, or elsewhere."""

    def ids(*changes: Change) -> set[str]:
        return {d.id for d in differences("weak-evidence", *changes) if d.kind == "structural"}

    # The cut is made last: what `worse` did to its captions is inside it.
    assert ids(worse, found_already) - ids(found_already)


def test_a_group_of_captions_tells_what_a_viewer_would_see() -> None:
    [found] = differences(
        "weak-evidence", later("captions", 1, "end", 60), later("captions", 5, "end", -20), one_caption_of(0)
    )[:1]
    assert found.new == "18:1:1-7 from 0:00.120 to 0:09.190 (runs 10 ms into the next one)"
    [found] = [d for d in differences("weak-evidence", one_caption_of(4)) if d.what == "another cut"]
    assert found.reference.split(" | ")[1] == (
        "18:2:4 from 0:29.250 to 0:30.020 (doubt: weak_sound; vanishes 40 ms before its last word is finished)"
    )


def test_a_caption_under_another_verse_stands_beside_the_one_it_replaces() -> None:
    def another_verse(r: Document) -> None:
        for n in range(7, 11):
            r["words"][n]["ref"] = f"20:3:{n}"

    [found] = differences("weak-evidence", another_verse)
    assert (found.start, found.end) == (9180, 13340)
    assert (found.reference[:9], found.new[:9]) == ("18:1:8-11", "20:3:7-10")


def test_other_words_in_two_places_are_two_differences() -> None:
    def in_two_places(r: Document) -> None:
        r["words"][3]["ref"] = "20:3:1"
        r["words"][18]["ref"] = "20:4:1"

    assert [(d.start, d.end) for d in differences("weak-evidence", in_two_places)] == [(2000, 9130), (21360, 28970)]


def test_what_the_reference_did_too_is_no_difference() -> None:
    """Captions of the reference overlap here and there, and end before their word: the same again is no worse."""
    overlapping = later("captions", 1, "end", 80)
    assert differences("weak-evidence", before=overlapping) == []
    [found] = differences("weak-evidence", later("captions", 1, "end", -10), before=overlapping)
    assert found.kind == "timing"  # it overlaps by less now
    [found] = differences("weak-evidence", later("words", 22, "end", -10))
    assert (found.kind, found.what) == ("timing", "a word ends elsewhere")


def test_a_repeat_that_moved_is_not_taken_for_the_other_copy() -> None:
    def said_elsewhere(ms: int) -> Change:
        def change(r: Document) -> None:
            for w in r["words"][4:8]:
                w["start"], w["end"] = w["start"] - ms, w["end"] - ms

        return change

    # A word that begins a second away may still be the one meant; further away it is another.
    assert {d.what for d in differences("repeated-verse", said_elsewhere(1000))} >= {"a word begins elsewhere"}
    [found] = differences("repeated-verse", said_elsewhere(1001))
    assert (found.what, found.reference[:10], found.new[:10]) == ("other words", "26:217:1-4", "26:217:1-4")


def test_of_a_word_said_twice_the_nearer_one_is_meant() -> None:
    def twice(r: Document) -> None:
        r["words"][3].update(ref="18:1:3")  # 18:1:3 from 2000, and again from 4700
        r["words"][3].update(start=2700, end=2900)

    [found] = differences("weak-evidence", without_word(2), before=twice)
    assert found.what == "other words"  # the first is gone; the second is where it was


def test_fields_the_contract_gets_later_are_compared() -> None:
    class NewerWord(Word):
        loud: int = 1

    class NewerCut(Cut):
        colour: str = "white"

    r = recognition("weak-evidence")
    word, cut = r.words[0], r.captions[0]
    newer = r.model_copy(
        update={
            "format": 2,
            "words": [NewerWord(**word.model_dump()), *r.words[1:]],
            "captions": [NewerCut(**cut.model_dump()), *r.captions[1:]],
        }
    )
    found = compare(heard(r), heard(newer))
    assert [(d.kind, d.what, d.new) for d in found] == [
        ("structural", "another format", "the result: 2"),
        ("structural", "another loud", "18:1:1: 1"),
        ("structural", "another colour", "18:1:1-2: white"),
    ]
    noted = recognition("no-recitation")
    other = noted.model_copy(
        update={"notes": [type("NewerNote", (Note,), {})(code="no_recitation_found", start=1, end=2)]}
    )
    assert [d.what for d in compare(heard(noted), heard(other))] == ["a note is gone", "a new note"]


def test_the_file_itself_is_compared() -> None:
    r = recognition("weak-evidence")
    refused = Result(None, "not_audio", None, frozenset())
    assert compare(refused, refused) == []
    assert "refused" in {d.what for d in compare(heard(r), refused)}
    assert "refused" in {d.what for d in compare(refused, heard(r))}
    assert [(d.kind, d.what) for d in compare(heard(r), heard(r, sound="ab" * 32))] == [
        ("structural", "the sound itself")
    ]
    one, other = (
        heard(r, warnings=frozenset({"audio_very_short"})),
        heard(r, warnings=frozenset({"stereo_out_of_phase"})),
    )
    assert [(d.reference, d.new) for d in compare(one, other)] == [("audio_very_short", "stereo_out_of_phase")]
    newer = r.model_copy(update={"text": r.text.model_copy(update={"checksum": "0" * 12})})
    with pytest.raises(ValueError, match="editions"):
        compare(heard(r), heard(newer))


def test_the_text_of_each_caption_is_compared() -> None:
    r = recognition("opening-formula")
    shown = heard(r, texts={"yusuf_ali": (("بِسْمِ ٱللَّهِ ۖ", "In the name of Allah"),)})
    spaced = heard(r, texts={"yusuf_ali": (("بِسْمِ ٱللَّهِۖ", "In the name of Allah"),)})
    assert compare(shown, spaced) == []  # Tanzil's text has no space before a pause sign
    for arabic_, english in (("بِسْمِ ٱللَّهُ ۖ", "In the name of Allah"), ("بِسْمِ ٱللَّهِ ۖ", "In the name of God")):
        [found] = compare(shown, heard(r, texts={"yusuf_ali": ((arabic_, english),)}))
        assert found.kind == "structural"
        assert found.what == ("another text (yusuf_ali)" if "God" in english else "another text (Arabic)")


def test_what_the_main_model_gave_is_compared(tmp_path: Path) -> None:
    r = recognition("weak-evidence")
    lp = np.log(np.full((4, 5), 0.2, np.float32))
    other = lp.copy()
    other[2, 3] = np.log(0.3)
    for name, numbers in (("a", lp), ("b", lp), ("c", other), ("d", lp[:3])):
        np.save(tmp_path / f"{name}.npy", numbers)

    def against(name: str) -> list[Difference]:
        return compare(heard(r, logprobs=tmp_path / "a.npy"), heard(r, logprobs=tmp_path / f"{name}.npy"))

    assert against("b") == []
    [found] = against("c")
    assert (found.kind, found.new) == ("structural", "1 of 4 steps with another letter, a probability off by up to 0.1")
    [found] = against("d")
    assert (found.kind, found.reference, found.new) == ("structural", "(4, 5)", "(3, 5)")


@pytest.mark.parametrize(
    "wrong",
    [{"recognition": None}, {"error": "not_audio"}, {"sound": None}, {"texts": {"yusuf_ali": [["one", "text"]]}}],
)
def test_a_result_that_says_nothing_or_too_much_is_refused(tmp_path: Path, wrong: Document) -> None:
    document = as_written(recognition("weak-evidence"))
    (tmp_path / "result.json").write_text(json.dumps(document))
    assert read(tmp_path / "result.json").recognition is not None
    (tmp_path / "result.json").write_text(json.dumps(document | wrong))
    with pytest.raises(ValueError):
        read(tmp_path / "result.json")


@pytest.mark.parametrize("field", ["recognition", "error", "sound", "warnings", "texts"])
def test_every_field_of_a_result_is_needed(tmp_path: Path, field: str) -> None:
    document = as_written(recognition("weak-evidence"))
    del document[field]
    (tmp_path / "result.json").write_text(json.dumps(document))
    with pytest.raises(KeyError):
        read(tmp_path / "result.json")


def as_written(r: Recognition) -> Document:
    texts = {"yusuf_ali": [["…", "…"]] * len(r.captions)}
    return {"recognition": json.loads(r.to_json()), "error": None, "sound": SOUND, "warnings": [], "texts": texts}


def test_a_result_is_read_as_it_was_written(tmp_path: Path) -> None:
    r = recognition("weak-evidence")
    (tmp_path / "result.json").write_text(
        json.dumps(as_written(r) | {"warnings": ["audio_very_short"], "sound": "ab" * 32})
    )
    (tmp_path / "logprobs-main.npy").touch()
    got = read(tmp_path / "result.json")
    assert got == heard(
        r,
        sound="ab" * 32,
        warnings=frozenset({"audio_very_short"}),
        texts={"yusuf_ali": (("…", "…"),) * 6},
        logprobs=tmp_path / "logprobs-main.npy",
    )
    refused: Document = {"recognition": None, "error": "not_audio", "sound": None, "warnings": [], "texts": {}}
    (tmp_path / "other").mkdir()
    (tmp_path / "other/result.json").write_text(json.dumps(refused))
    assert read(tmp_path / "other/result.json") == Result(None, "not_audio", None, frozenset())


def of_engine1_fork(segments: list[Document], warnings: list[Document]) -> Document:
    figures = {"duration": 4.06, "sound_seconds": 4.02, "unexplained_sound_seconds": 0.29}
    return {"segments": segments, "summary": {**figures, "warnings": warnings}, "translation": {"id": "yusuf_ali"}}


def converted(folder: Path, result: Document) -> Result:
    (folder / "result.json").write_text(json.dumps({"json": result, "about": {"sound": "ab" * 32}}))
    return read(folder / "result.json")


def test_a_result_of_engine1_fork_becomes_a_recognition(tmp_path: Path) -> None:
    """All its shapes: a formula, a caption that goes on through two more verses, and each kind of warning."""
    verse = {"type": "verse", "surah": 1, "ayah": 2, "word_range": [3, 4], "ar": "c", "en": "d"}
    on = [{"surah": 1, "ayah": 3, "word_range": [1, 2]}, {"surah": 1, "ayah": 4, "word_range": [1, 1]}]
    times = [[1.2, 1.5], [1.5, 1.9], [1.9, 2.0], [2.0, 2.01], [2.03, 2.3]]
    segments: list[Document] = [
        {"id": 1, "type": "basmala", "ar": "a", "en": "b", "start": 0.1, "end": 1.0, "words": [[0.1, 0.3], [0.3, 1.0]]},
        {**verse, "id": 2, "start": 1.2, "end": 2.29, "words": times, "continues": on}
        | {"doubt": ["too_fast"], "quoted": True},
    ]
    missing: Document = {
        "code": "words_missing",
        "missing": [[1, 2, 1], [1, 2, 2]],
        "from_s": 0.5,
        "to_s": 1.2,
        "voiced_s": 0.4,
    }
    warnings: list[Document] = [
        *(
            {"code": c, "message": "…"}
            for c in ("stereo_out_of_phase", "audio_very_short", "audio_shorter_than_declared")
        ),
        {"code": "quoted_in_speech", "ranges": [[1.2, 2.3], [3.0, 3.1]]},
        missing | {"probably_recited": False},
        {"code": "words_inferred", "words": [[1, 2, 3]], "from_s": 1.2, "to_s": 1.5},
        {"code": "mostly_unexplained"},
    ]
    got = converted(tmp_path, of_engine1_fork(segments, warnings))
    about_the_file = frozenset({"stereo_out_of_phase", "audio_very_short", "audio_shorter_than_declared"})
    assert (got.error, got.sound, got.warnings) == (None, "ab" * 32, about_the_file)
    assert got.texts == {"yusuf_ali": (("a", "b"), ("c", "d"))}
    assert got.recognition is not None
    assert got.recognition.text == recognition("weak-evidence").text
    r = json.loads(got.recognition.to_json())
    assert [(w["ref"], w["start"], w["end"]) for w in r["words"]] == [
        ("basmala:1", 100, 300),
        ("basmala:2", 300, 1000),
        ("1:2:3", 1200, 1500),
        ("1:2:4", 1500, 1900),
        ("1:3:1", 1900, 2000),
        ("1:3:2", 2000, 2010),
        ("1:4:1", 2030, 2300),
    ]
    assert r["captions"] == [
        {"first": 0, "last": 1, "start": 100, "end": 1000},
        {"first": 2, "last": 6, "start": 1200, "end": 2290, "doubt": ["too_fast"], "quoted": True},
    ]
    assert r["notes"] == [
        {"code": "quoted_in_speech", "start": 1200, "end": 2300},
        {"code": "quoted_in_speech", "start": 3000, "end": 3100},
        {"code": "words_missing", "start": 500, "end": 1200, "voiced": 400}
        | {"words": ["1:2:1", "1:2:2"], "probably_recited": False},
        {"code": "words_inferred", "start": 1200, "end": 1500, "words": ["1:2:3"]},
        {"code": "mostly_unexplained"},
    ]
    assert (r["duration"], r["sound"], r["unexplained"]) == (4060, 4020, 290)

    del segments[1]["words"][0]
    with pytest.raises(ValueError, match="5 words and 4 times"):
        converted(tmp_path, of_engine1_fork(segments, warnings))
    assert converted(tmp_path, {"error": {"code": "not_audio"}}).error == "not_audio"


def test_a_reference_is_shown_with_its_words() -> None:
    assert arabic("112:1:1-2 until 0:02.000") == "قُلْ هُوَ"  # without the basmala in front of the surah
    assert arabic("basmala:1 | 1:2:1 at 0:01.500") == "بِسْمِ | ٱلْحَمْدُ"
    assert arabic("2:181:3-4") == "بَعْدَ مَا سَمِعَهُۥ"  # "ba'da ma" has one number
    assert arabic("12:30:1-2") == "۞ وَقَالَ نِسْوَةٌۭ"  # the mark of a section, with the word after it
    assert arabic("210 ms, too_fast") == ""


def write(folder: Path, name: str, *changes: Change, ran: bool = True, **more: object) -> None:
    (folder / name).mkdir(parents=True, exist_ok=True)
    document = as_written(recognition("weak-evidence", *changes)) | more
    (folder / name / "result.json").write_text(json.dumps(document))
    if ran:
        np.save(folder / name / "logprobs-main.npy", np.zeros((2, 2)))


def recordings(*names: str) -> list[Recording]:
    return [Recording(n, Path(f"/{n}.wav"), "real videos") for n in names]


def test_only_a_judged_difference_passes(tmp_path: Path) -> None:
    a, b, verdicts = tmp_path / "a", tmp_path / "b", tmp_path / "verdicts.toml"
    some = recordings("equal", "ends", "word")
    changes: list[list[Change]] = [[], [later("captions", 2, "end", 10)], [without_word(3)]]
    for r, change in zip(some, changes, strict=True):
        write(a, r.name)
        write(b, r.name, *change)

    made = report(some, a, b, verdicts)
    [difference] = made.compared[some[2]]
    assert not made.passes
    text = made.text()
    head = "3 recordings compared: 1 the same, 1 timing only, 1 structural; 0 with something missing\nDOES NOT PASS\n"
    assert text.startswith(head)
    assert (
        f"NOT JUDGED: 1\nword   real videos   /word.wav\n  {difference.id}  0:02.000 to 0:09.130  other words\n" in text
    )
    assert "      reference: 18:1:3-7 from 0:02.000 to 0:09.130" in text
    assert "ends: 1, such as a caption ends elsewhere: 18:1:8-11 until 0:13.340 -> 18:1:8-11 until 0:13.350" in text

    for verdict, passes in (("worse", False), ("as good", True), ("better", True)):
        verdicts.write_text(f'[word.{difference.id}]\nverdict = "{verdict}"\nwhy = "heard it"\n')
        made = report(some, a, b, verdicts)
        assert (made.passes, verdict.upper() + ": 1" in made.text()) == (passes, True)
        assert "because:   heard it" in made.text()

    # The verdict was given to that difference: another one in its place is judged anew.
    write(b, "word", without_word(4))
    assert not report(some, a, b, verdicts).passes


@pytest.mark.parametrize("side", ["a", "b"])
def test_a_recording_without_a_result_does_not_pass(tmp_path: Path, side: str) -> None:
    write(tmp_path / side, "one")
    for other in ("a", "b"):
        write(tmp_path / other, "two")
    made = report(recordings("one", "two"), tmp_path / "a", tmp_path / "b", tmp_path / "none")
    assert not made.passes
    assert "missing: one: " in made.text()
    assert not report([], tmp_path, tmp_path, tmp_path / "none").passes  # nothing compared is no proof either


def test_what_was_not_compared_is_said(tmp_path: Path) -> None:
    a, b, none = tmp_path / "a", tmp_path / "b", tmp_path / "none"
    write(a, "one")
    write(b, "one", ran=False, texts={})
    made = report(recordings("one"), a, b, none)
    assert not made.passes
    assert "missing: one: the texts of yusuf_ali\n  missing: one: what the main model gave\n" in made.text()
    assert not report(recordings("one"), a, b, none, without=["texts"]).passes
    made = report(recordings("one"), a, b, none, without=["texts", "main-model"])
    assert made.passes
    assert "PASSES, NOT COMPARED: main-model, NOT COMPARED: texts\n" in made.text()


@pytest.mark.parametrize("given", ['verdict = "fine"\nwhy = "x"', 'verdict = "as good"\nwhy = " "'])
def test_a_verdict_needs_a_reason(tmp_path: Path, given: str) -> None:
    (tmp_path / "v.toml").write_text(f"[one.12345678]\n{given}\n")
    with pytest.raises(ValueError, match="needs a `why`"):
        read_verdicts(tmp_path / "v.toml")


def test_the_lists_can_be_read(tmp_path: Path) -> None:
    """The real lists, on folders and hashes made up here: the recordings are on one server only."""
    for name in ("a" * 32 + ".mp4", "a" * 32 + "::.mp4", "b" * 32 + ".mp4"):
        (tmp_path / "videos").mkdir(exist_ok=True)
        (tmp_path / "videos" / name).touch()
    (tmp_path / "made").mkdir()
    (tmp_path / "made/empty.mp3").touch()
    listed = (Path(__file__).with_name("fast_set.toml")).read_text(encoding="utf-8")
    for real, here in (
        ("/home/ubuntu/samples", "videos"),
        ("/home/ubuntu/projectq-engine-reference/files", "made"),
        ("/home/ubuntu/projectq-engine-reference/tree/scripts/census_716.txt", "716.txt"),
        ("/home/ubuntu/quran_exp_r25/census/keys.json", "keys.json"),
    ):
        assert f'"{real}"' in listed
        listed = listed.replace(f'"{real}"', f'"{tmp_path}/{here}"')
    (tmp_path / "set.toml").write_text(listed)
    found = fast_set(tmp_path / "set.toml")
    assert [r.name for r in found if r.kind == "real videos"] == ["video-aaaaaaaa", "video-bbbbbbbb"]
    assert [r.name for r in found if r.kind == "files that need care"] == ["empty"]
    [tight] = [r.file.name for r in found if r.name == "dev__tight_dev_01__hard_combo"]

    sounds = {"vid__a.mp4.flac": "1", "dev__own_a__clean.flac": "1", tight: "2", "t__tight.flac": "2"}
    sounds |= {"t__qab_fatir-b4.flac": "3", "dev__new.flac": "4", "t__new.flac": "4", "dev__new__pa_mosque.flac": "5"}
    (tmp_path / "keys.json").write_text(json.dumps({name: [key, 60.0] for name, key in sounds.items()}))
    (tmp_path / "716.txt").write_text("\n".join(sounds))
    assert [r.name for r in census(tmp_path / "set.toml")] == ["dev__new", "dev__new__pa_mosque"]

    (tmp_path / "made/empty.mp3").unlink()
    with pytest.raises(ValueError, match="no recordings in"):
        fast_set(tmp_path / "set.toml")
