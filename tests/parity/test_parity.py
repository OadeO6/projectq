"""The comparison, on made-up differences of every class: one that never fails would prove nothing."""

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from projectq_contracts.recognition import Cut, Note, Recognition, Word

from tests.parity import __main__ as command_line
from tests.parity.compare import UNEXPLAINED, Difference, compare
from tests.parity.quran import arabic, same_writing, word_at
from tests.parity.recordings import Recording, census, fast_set
from tests.parity.report import Report, read_verdicts, report
from tests.parity.results import KEPT, Result, read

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
    given: Document = {"recognition": r, "error": None, "sound": SOUND, "warnings": frozenset()}
    return Result(**given | more)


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


def placed(time: str, ms: int) -> Change:
    """The note of starts-inside-a-verse lies elsewhere."""
    return lambda r: r["notes"][0].update({"start": 0, "end": 12000, time: ms})


def unexplained(ms: int) -> Change:
    return lambda r: r.update(unexplained=ms)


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
    "change", [lambda r: r["made_by"].update(models="others"), lambda r: r["words"][0].update({"break": 0.5})]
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
        (  # the last word of a caption ends 10 later: that explains 10 more of the sound, and a step of 10
            "weak-evidence",
            [later("words", 1, "end", 10), lambda r: r.update(unexplained=190)],
            ["how much is unexplained", "a word ends elsewhere"],
        ),
        (
            "weak-evidence",
            [later("words", 1, "end", -20), unexplained(240)],
            ["how much is unexplained", "a word ends elsewhere"],
        ),
        (  # what the later end of another caption explains is not held against it
            "weak-evidence",
            [later("words", 1, "end", -20), later("words", 6, "end", 50), unexplained(240)],
            ["how much is unexplained", "a word ends elsewhere", "a word ends elsewhere"],
        ),
        ("starts-inside-a-verse", [later("notes", 0, "voiced", 100)], ["a note moved"]),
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
            "18:1:3-7 from 0:02.000 to 0:09.130 | only here: 18:1:4 0:04.700 to 0:06.200",
            "18:1:3 18:1:5-7 from 0:02.000 to 0:09.130",
        ),
        (
            "weak-evidence",
            [lambda r: r["words"][3].update(ref="18:4:4")],
            "other words",
            "18:1:3-7 from 0:02.000 to 0:09.130 | only here: 18:1:4 0:04.700 to 0:06.200",
            "18:1:3 18:4:4 18:1:5-7 from 0:02.000 to 0:09.130 | only here: 18:4:4 0:04.700 to 0:06.200",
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
        *(
            (
                "weak-evidence",
                [later("words", n, "end", by), unexplained(ms)],
                "how much is unexplained",
                "210 ms",
                f"{ms} ms",
            )
            for n, by, ms in (
                (1, -20, 250),  # 30 is the most that follows from it
                (1, 20, 220),  # it explains more now, not less
                (0, -20, 220),  # a word inside a caption changes nothing
            )
        ),
        ("weak-evidence", [lambda r: r.update(duration=30030)], "the length", "30020 ms", "30030 ms"),
    ],
)
def test_anything_else_is_structural(name: str, changes: list[Change], what: str, reference: str, new: str) -> None:
    found = [d for d in differences(name, *changes) if d.kind == "structural"]
    assert [(d.what, d.reference, d.new) for d in found] == [(what, reference, new)]


def test_a_note_moves_with_the_end_it_is_placed_by() -> None:
    # The first caption ends at 2850, its word at 2500; the note begins at one of them, or up to 1500 later.
    for at, end in ((2850, "captions"), (4350, "captions"), (2500, "words")):
        moved = later(end, 0, "end", -100)
        found = differences("starts-inside-a-verse", moved, placed("start", at - 100), before=placed("start", at))
        assert [d.kind for d in found] == ["timing", "timing"]
        assert "a note moved" in {d.what for d in found}


@pytest.mark.parametrize(
    ("at", "changes"),
    [
        (0, [later("notes", 0, "voiced", 101)]),
        (0, [placed("start", 10)]),  # no end moved with it
        (0, [later("notes", 0, "end", 10)]),  # where a caption begins
        (2850, [later("captions", 0, "end", -40), placed("start", 2800)]),
        (2850, [later("captions", 0, "end", 101), placed("start", 2951)]),
        (4351, [later("captions", 0, "end", -40), placed("start", 4311)]),  # that end is too far away
    ],
)
def test_a_note_does_not_move_by_itself_or_far(at: int, changes: list[Change]) -> None:
    every = differences("starts-inside-a-verse", *changes, before=placed("start", at))
    assert [(d.kind, d.what) for d in every if "note" in d.what] == [("structural", "a note moved")]


@pytest.mark.parametrize("change", [{"probably_recited": True}, {"words": ["53:24:1"]}, {"code": "words_missing"}])
def test_a_note_about_something_else_is_another_note(change: Document) -> None:
    found = differences("starts-inside-a-verse", lambda r: r["notes"][0].update(change))
    assert [d.what for d in found] == ["a new note", "a note is gone"]


def test_of_two_notes_alike_the_nearer_one_is_meant() -> None:
    def two(r: Document) -> None:
        r["notes"] = [{"code": "sound_not_captioned", "start": t, "end": t + 500} for t in (1000, 9000)]

    assert [d.what for d in differences("weak-evidence", lambda r: r["notes"].pop(0), before=two)] == ["a note is gone"]
    found = differences("weak-evidence", lambda r: r["notes"].reverse(), before=two)
    assert [(d.kind, d.what, d.end) for d in found] == [("structural", "notes in another order", 30020)]


WORSE: list[Change] = [
    later("captions", 1, "end", -2000),
    later("captions", 0, "start", 700),
    later("captions", 1, "end", 60),
    lambda r: r["captions"][0].update(quoted=True),
    later("words", 6, "end", 200),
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


def test_a_difference_shows_all_that_its_verdict_covers() -> None:
    """Whoever is asked anew must see what is new; and what harms nobody asks nobody."""

    def shown(*changes: Change) -> dict[str, tuple[str, str]]:
        found = differences("weak-evidence", *changes)
        return {d.id: (d.reference, d.new) for d in found if d.kind == "structural"}

    for harmless in (later("words", 1, "end", 30), later("words", 4, "end", -20)):  # words inside the longer caption
        assert shown(harmless, one_caption_of(0)) == shown(one_caption_of(0))
    before, after = shown(without_word(3)), shown(without_word(3), later("words", 4, "end", 200))
    assert set(before) < set(after)
    moved = (
        shown(lambda r: r["words"][3].update(ref="18:4:4")),
        shown(lambda r: r["words"][3].update(ref="18:4:4", end=6300)),
    )
    assert set(moved[0].values()).isdisjoint(moved[1].values())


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


def test_a_word_only_the_new_engine_heard() -> None:
    [found] = compare(heard(recognition("weak-evidence", without_word(3))), heard(recognition("weak-evidence")))
    assert (found.what, found.reference) == ("other words", "18:1:3 18:1:5-7 from 0:02.000 to 0:09.130")
    assert found.new == "18:1:3-7 from 0:02.000 to 0:09.130 | only here: 18:1:4 0:04.700 to 0:06.200"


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
    [found] = [d for d in compare(refused, heard(r)) if d.what == "refused"]
    assert (found.reference, found.new[:43]) == ("not_audio", "18:1:1-2 from 0:00.120 to 0:02.000 | 18:1:3")
    [back] = [d for d in compare(heard(r), refused) if d.what == "refused"]
    assert (back.reference, back.new) == (found.new, "not_audio")
    # Accepting an answer where there was none covers that answer, not any.
    for change in (
        later("words", 3, "end", 10),
        lambda r: r["notes"].append({"code": "words_skipped"}),
        unexplained(9),
    ):
        [another] = [d for d in compare(refused, heard(recognition("weak-evidence", change))) if d.what == "refused"]
        assert (another.id == found.id, another.new == found.new) == (False, False)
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


BASMALA = "بِسْمِ ٱللَّهِ ٱلرَّحْمَـٰنِ ٱلرَّحِيمِ"


def rendered(r: Recognition, *captions: tuple[str, str]) -> Result:
    return heard(r, texts={"yusuf_ali": captions})


def test_the_translation_of_each_caption_is_compared() -> None:
    r = recognition("opening-formula")
    one = rendered(r, (BASMALA, "In the name of Allah"))
    assert compare(one, one) == []
    [found] = compare(one, rendered(r, (BASMALA, "In the name of God")))
    assert (found.kind, found.what) == ("structural", "another text (yusuf_ali)")
    assert (found.reference, found.new) == ("basmala:1-4: In the name of Allah", "basmala:1-4: In the name of God")


PILING = "The mutual rivalry for piling"
GARDEN = "So the (garden) became, by the morning, like a dark and desolate spot, (whose fruit had…)"


@pytest.mark.parametrize(
    ("verse", "theirs", "ours", "same"),
    [
        ("102:1", PILING, f"{PILING} up (the good things of this world)", True),
        ("102:1", PILING, "The mutual rivalry (for the good things)", False),
        ("103:1", "By (the Token of)", "By (the Token of) Time", False),
        ("68:20", GARDEN, GARDEN.replace("…)", " been gathered)."), True),
        ("68:20", GARDEN.replace("dark", "deep"), GARDEN.replace("…)", " been gathered)."), False),
        ("68:20", f"{GARDEN} and more", GARDEN.replace("…)", " been gathered)."), False),
    ],
    ids=["the lost end", "something else", "another verse", "inside a bracket", "a word before it", "words after it"],
)
def test_the_end_of_a_verse_that_engine1_loses_is_no_difference(verse: str, theirs: str, ours: str, same: bool) -> None:
    def of_this_verse(r: Document) -> None:
        r["words"] = [word | {"ref": f"{verse}:1"} for word in r["words"][:1]]
        r["captions"] = [r["captions"][0] | {"first": 0, "last": 0}]

    r, word = recognition("opening-formula", of_this_verse), word_at(f"{verse}:1")
    one, other = rendered(r, (word, theirs)), rendered(r, (word, ours))
    assert (compare(one, other) == []) is same
    # Our own engine loses none, so between two runs of it another end is another text.
    made_by = r.made_by.model_copy(update={"build": "1234567"})
    own = replace(one, recognition=r.model_copy(update={"made_by": made_by}), build="1234567")
    assert [found.what for found in compare(own, other)] == ["another text (yusuf_ali)"]


@pytest.mark.parametrize("wrong", ["", BASMALA.replace(" ", ""), BASMALA[2:], BASMALA.replace("ٱللَّهِ", "ٱللَّهُ")])
def test_the_arabic_is_that_of_the_captions_words(wrong: str) -> None:
    r = recognition("opening-formula")
    one = rendered(r, (BASMALA, "In the name of Allah"))
    [found] = compare(one, rendered(r, (wrong, "In the name of Allah")))
    assert (found.kind, found.what) == ("structural", "another Arabic than its words")
    assert (found.reference, found.new) == (BASMALA, f"basmala:1-4: {wrong or 'nothing'}")
    assert found in compare(Result(None, "not_audio", None, frozenset()), rendered(r, (wrong, "…")))


def test_wrong_arabic_shows_in_a_caption_cut_elsewhere_too() -> None:
    def shown(r: Recognition, wrong: int = -1) -> Result:
        cuts = [" ".join(word_at(w.ref) for w in r.words[c.first : c.last + 1]) for c in r.captions]
        return rendered(r, *(("" if n == wrong else cut, "…") for n, cut in enumerate(cuts)))

    before, after = recognition("weak-evidence"), recognition("weak-evidence", one_caption_of(0))
    assert [d.what for d in compare(shown(before), shown(after))] == ["another cut"]
    assert {d.what for d in compare(shown(before), shown(after, 0))} == {"another cut", "another Arabic than its words"}


@pytest.mark.parametrize(
    ("one", "other", "same"),
    [
        ("ٱللَّهِ ۖ", "ٱللَّهِۖ", True),  # Tanzil's text has no space before a pause sign
        ("ٱللَّهِ مَا", "ٱللَّهِمَا", False),
        ("بِسْمِ", "بِ سْمِ", False),
        ("\u0644\u064e\u0651", "\u0644\u0651\u064e", True),  # the same marks in another order
        ("لَّهِ", "لَهِ", False),
    ],
)
def test_the_same_writing(one: str, other: str, same: bool) -> None:
    assert same_writing(one, other) == same


def test_what_the_main_model_gave_is_compared(tmp_path: Path) -> None:
    r = recognition("weak-evidence")
    lp = np.log(np.full((4, 5), 0.2, np.float32))
    other = lp.copy()
    other[2, 3] = np.log(0.3)
    for name, numbers in (("a", lp), ("b", lp), ("c", other), ("d", lp[:3]), ("e", lp[:3] - 1)):
        np.save(tmp_path / f"{name}.npy", numbers)

    def ran(**sounds: str) -> Result:
        return heard(r, logprobs={which: tmp_path / f"{name}.npy" for which, name in sounds.items()})

    assert compare(ran(main="a", enhanced="d"), ran(main="b", enhanced="d")) == []
    [found] = compare(ran(main="a"), ran(main="c"))
    assert (found.kind, found.reference[:14]) == ("structural", "4 steps of 5, ")
    assert found.new.endswith(": 1 steps with another letter, a probability off by up to 0.1")
    [found] = compare(ran(main="a"), ran(main="d"))
    assert (found.kind, found.new[:14]) == ("structural", "3 steps of 5, ")
    [found] = compare(ran(enhanced="d"), ran(enhanced="e"))
    assert found.what == "the main model's numbers for the enhanced sound"
    # Other numbers, another difference: also where the shape is another one, or where the reference has none.
    for one, two, three in (
        (ran(main="a"), ran(main="d"), ran(main="e")),
        (ran(), ran(enhanced="d"), ran(enhanced="e")),
    ):
        [found], [other_numbers] = compare(one, two), compare(one, three)
        assert found.new != other_numbers.new
    for one, two, side in ((ran(enhanced="d"), ran(), "new"), (ran(), ran(enhanced="d"), "reference")):
        [found] = compare(one, two)
        assert (found.kind, found.what) == ("structural", "an enhanced copy was heard")
        assert getattr(found, side) == "none"


def test_an_enhanced_copy_whose_numbers_are_the_references_own_is_only_known_to_be_made(tmp_path: Path) -> None:
    """A run with the answers that the reference kept."""
    a, b, none = tmp_path / "a", tmp_path / "b", tmp_path / "none"
    write(a, "one")
    write(b, "one", ran=False, numbers=KEPT, copy=True)
    there_only = report(recordings("one"), a, b, none, without=["main-model"]).compared
    [[found]] = there_only.values()
    assert (found.what, found.reference) == ("an enhanced copy was heard", "none")
    np.save(a / "one/logprobs-enhanced.npy", np.zeros((2, 2)))
    made = report(recordings("one"), a, b, none, without=["main-model"])
    assert made.passes and "the enhanced copies of 1 recordings, but that both engines made one" in made.answer
    write(b, "one", ran=False, numbers=KEPT, copy=False)
    assert not report(recordings("one"), a, b, none, without=["main-model"]).passes


@pytest.mark.parametrize(
    "wrong",
    [
        {"recognition": None},
        {"error": "not_audio"},
        {"sound": None},
        {"build": ""},
        {"build": "7654321"},
        {"texts": {"yusuf_ali": [["one", "text"]]}},
    ],
)
def test_a_result_that_says_nothing_or_too_much_is_refused(tmp_path: Path, wrong: Document) -> None:
    document = as_written(recognition("weak-evidence"))
    (tmp_path / "result.json").write_text(json.dumps(document))
    assert read(tmp_path / "result.json").recognition is not None
    (tmp_path / "result.json").write_text(json.dumps(document | wrong))
    with pytest.raises(ValueError):
        read(tmp_path / "result.json")


def test_a_refusal_says_who_refused(tmp_path: Path) -> None:
    refused: Document = {
        "build": "",
        "recognition": None,
        "error": "not_audio",
        "sound": None,
        "warnings": [],
        "texts": {},
    }
    (tmp_path / "result.json").write_text(json.dumps(refused))
    with pytest.raises(ValueError, match="made by build ''"):
        read(tmp_path / "result.json")


@pytest.mark.parametrize("field", ["build", "recognition", "error", "sound", "warnings", "texts"])
def test_every_field_of_a_result_is_needed(tmp_path: Path, field: str) -> None:
    document = as_written(recognition("weak-evidence"))
    del document[field]
    (tmp_path / "result.json").write_text(json.dumps(document))
    with pytest.raises(KeyError):
        read(tmp_path / "result.json")


def as_written(r: Recognition, build: str = "1234567") -> Document:
    cuts = [" ".join(word_at(w.ref) for w in r.words[c.first : c.last + 1]) for c in r.captions]
    made = r.model_copy(update={"made_by": r.made_by.model_copy(update={"build": build})})
    result = {"build": build, "recognition": json.loads(made.to_json()), "error": None, "sound": SOUND, "warnings": []}
    return result | {"texts": {"yusuf_ali": [[cut, "…"] for cut in cuts]}}


def test_a_result_is_read_as_it_was_written(tmp_path: Path) -> None:
    r = recognition("weak-evidence")
    (tmp_path / "result.json").write_text(
        json.dumps(as_written(r) | {"warnings": ["audio_very_short"], "sound": "ab" * 32})
    )
    (tmp_path / "logprobs-main.npy").touch()
    (tmp_path / "logprobs-enhanced.npy").touch()
    got = read(tmp_path / "result.json")
    made_by = r.made_by.model_copy(update={"build": "1234567"})
    assert got == heard(
        r.model_copy(update={"made_by": made_by}),
        sound="ab" * 32,
        warnings=frozenset({"audio_very_short"}),
        texts={"yusuf_ali": tuple((cut, "…") for cut, _ in as_written(r)["texts"]["yusuf_ali"])},
        logprobs={"main": tmp_path / "logprobs-main.npy", "enhanced": tmp_path / "logprobs-enhanced.npy"},
        build="1234567",
    )
    refused: Document = {
        "build": "1234567",
        "recognition": None,
        "error": "not_audio",
        "sound": None,
        "warnings": [],
        "texts": {},
    }
    (tmp_path / "other").mkdir()
    (tmp_path / "other/result.json").write_text(json.dumps(refused))
    assert read(tmp_path / "other/result.json") == Result(None, "not_audio", None, frozenset(), build="1234567")


def of_engine1_fork(segments: list[Document], warnings: list[Document]) -> Document:
    figures = {"duration": 4.06, "sound_seconds": 4.02, "unexplained_sound_seconds": 0.29}
    return {"segments": segments, "summary": {**figures, "warnings": warnings}, "translation": {"id": "yusuf_ali"}}


def converted(folder: Path, result: Document, **made_by: str) -> Result:
    (folder / "result.json").write_text(json.dumps({"json": result, "about": {"sound": "ab" * 32}} | made_by))
    return read(folder / "result.json")


def test_engine1_fork_may_have_heard_on_a_gpu(tmp_path: Path) -> None:
    """Its results of 2026-12-27 say nothing of it, and all of them are of a processor."""
    for made_by, said in (({}, ("cpu", "")), ({"mode": "gpu", "machine": "A10 with one"}, ("gpu", "A10 with one"))):
        got = converted(tmp_path, of_engine1_fork([], []), **made_by)
        assert got.recognition and got.of_engine1
        assert (got.recognition.made_by.mode, got.machine) == said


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
    assert (got.error, got.sound, got.warnings, got.build) == (None, "ab" * 32, about_the_file, "6948987")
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
    refused = converted(tmp_path, {"error": {"code": "not_audio"}})
    assert (refused.error, refused.build) == ("not_audio", "6948987")


def test_a_reference_is_shown_with_its_words() -> None:
    assert arabic("112:1:1-2 until 0:02.000") == "قُلْ هُوَ"  # without the basmala in front of the surah
    assert arabic("basmala:1 | 1:2:1 at 0:01.500") == "بِسْمِ | ٱلْحَمْدُ"
    assert arabic("2:181:3-4") == "بَعْدَ مَا سَمِعَهُۥ"  # "ba'da ma" has one number
    assert arabic("12:30:1-2") == "۞ وَقَالَ نِسْوَةٌۭ"  # the mark of a section, with the word after it
    assert arabic("210 ms, too_fast") == ""
    # The contract lets such numbers through: the report has to show them.
    assert arabic("19:99:1") == "(no such word)"
    assert arabic("112:1:4-5") == "أَحَدٌ (no such word)"


def write(folder: Path, name: str, *changes: Change, ran: bool = True, build: str = "", **more: object) -> None:
    """In the folder `a` as the reference's, in any other as a run of the package's."""
    (folder / name).mkdir(parents=True, exist_ok=True)
    document = as_written(
        recognition("weak-evidence", *changes), build or ("6948987" if folder.name == "a" else "1234567")
    )
    (folder / name / "result.json").write_text(json.dumps(document | {"about": {}} | more))
    (folder / name / "passes.json").write_text('{"diag": []}')
    for which in ("main", "enhanced"):
        (folder / name / f"logprobs-{which}.npy").unlink(missing_ok=True)
    if ran:
        np.save(folder / name / "logprobs-main.npy", np.zeros((2, 2)))


def ON_A_GPU(r: Document) -> None:
    r["made_by"]["mode"] = "gpu"


def recordings(*names: str) -> list[Recording]:
    return [Recording(n, Path(f"/{n}.wav"), "real videos") for n in names]


HEARD = """verdict = "{0}"
by = "me"
on = 2026-12-27
heard = [2.0, 9.5]
why = "the word is not said there"
"""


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
    head = """3 recordings compared: 1 the same, 1 timing only, 1 structural; 0 with something missing
reference: build 6948987 (3); models 3f9a1c07b2de on cpu (3)
new: build 1234567 (3); models 3f9a1c07b2de on cpu (3)
"""
    assert text.startswith(head)
    assert text.splitlines()[-1] == made.answer
    assert made.answer.startswith("DOES NOT PASS. ")
    assert (
        f"NOT JUDGED: 1\nword   real videos   /word.wav\n  {difference.id}  0:02.000 to 0:09.130  other words\n" in text
    )
    assert "      reference: 18:1:3-7 from 0:02.000 to 0:09.130" in text
    assert "ends: 1, such as a caption ends elsewhere: 18:1:8-11 until 0:13.340 -> 18:1:8-11 until 0:13.350" in text

    for verdict, passes in (("worse", False), ("as good", True), ("better", True)):
        verdicts.write_text(f"[word.{difference.id}]\n" + HEARD.format(verdict))
        made = report(some, a, b, verdicts)
        assert (made.passes, verdict.upper() + ": 1" in made.text()) == (passes, True)
        assert "because:   the word is not said there (me, 2026-12-27, heard 2 to 9.5 s)" in made.text()

    # The verdict was given to that difference: another one in its place is judged anew.
    write(b, "word", without_word(4))
    assert not report(some, a, b, verdicts).passes


def test_a_verdict_is_for_what_was_listened_to(tmp_path: Path) -> None:
    """The place is from 2.0 to 9.13, and the recording 30.02 long."""
    write(tmp_path / "a", "word")
    write(tmp_path / "b", "word", without_word(3))
    where = tmp_path / "a", tmp_path / "b", tmp_path / "verdicts.toml"
    [difference] = report(recordings("word"), *where).compared[recordings("word")[0]]
    for heard_, enough in (
        ("[2.0, 9.13]", True),
        ("[0.0, 30.02]", True),
        ("[2.01, 9.13]", False),
        ("[2.0, 9.12]", False),
        ("[0.0, 30.03]", False),
    ):
        where[2].write_text(f"[word.{difference.id}]\n" + HEARD.format("better").replace("[2.0, 9.5]", heard_))
        if enough:
            assert report(recordings("word"), *where).passes
        else:
            with pytest.raises(ValueError, match="is at 0:02.000 to 0:09.130 of 0:30.020: that is what"):
                report(recordings("word"), *where)


def test_only_a_figure_may_follow_from_what_was_listened_to(tmp_path: Path) -> None:
    write(tmp_path / "a", "word")
    write(tmp_path / "b", "word", without_word(3), unexplained(900))
    where = tmp_path / "a", tmp_path / "b", tmp_path / "verdicts.toml"
    figure, word = report(recordings("word"), *where).compared[recordings("word")[0]]
    assert figure.what == UNEXPLAINED

    def judged(of_figure: str, of_word: str) -> Report:
        lines = (HEARD.format("as good").replace("heard = [2.0, 9.5]", how) for how in (of_figure, of_word))
        where[2].write_text("".join(f"[word.{d.id}]\n{v}" for d, v in zip((figure, word), lines, strict=True)))
        return report(recordings("word"), *where)

    heard_, follows = "heard = [2.0, 9.5]", 'follows = "{}"'
    made = judged(follows.format(word.id), heard_)
    assert made.passes
    assert f"(me, 2026-12-27, follows from {word.id})" in made.text()
    for of_figure, of_word, why in (
        (follows.format("0000beef"), heard_, "follows from 0000beef, which nobody listened to"),
        (follows.format(figure.id), heard_, "which nobody listened to"),
        ("heard = [0.0, 30.02]", follows.format(figure.id), f"word.{word.id} has a place of its own"),
        ("", heard_, "or what it `follows` from"),
        (heard_ + "\n" + follows.format(word.id), heard_, "or what it `follows` from"),
    ):
        with pytest.raises(ValueError, match=why):
            judged(of_figure, of_word)

    # The word is as it was again, and its verdict was left behind: nobody has judged why the figure changed.
    judged(follows.format(word.id), heard_)
    write(tmp_path / "b", "word", unexplained(900))
    with pytest.raises(ValueError, match=f"follows from {word.id}, which nobody listened to"):
        report(recordings("word"), *where)


def test_why_a_file_was_refused_follows_from_nothing(tmp_path: Path) -> None:
    for folder, code in (("a", "not_audio"), ("b", "empty_file")):
        refused: Document = {"recognition": None, "error": code, "sound": None, "texts": {}}
        write(tmp_path / folder, "word", ran=False, **refused)
    where = tmp_path / "a", tmp_path / "b", tmp_path / "verdicts.toml"
    [difference] = report(recordings("word"), *where).compared[recordings("word")[0]]
    verdict = f"[word.{difference.id}]\n" + HEARD.format("as good")
    where[2].write_text(verdict)
    assert report(recordings("word"), *where).passes
    where[2].write_text(verdict.replace("heard = [2.0, 9.5]", 'follows = "0000beef"'))
    with pytest.raises(ValueError, match="has a place of its own"):
        report(recordings("word"), *where)


def test_the_last_word_may_end_after_the_recording(tmp_path: Path) -> None:
    write(tmp_path / "a", "word")
    write(tmp_path / "b", "word", later("words", 22, "end", 500))  # to 30.56
    where = tmp_path / "a", tmp_path / "b", tmp_path / "verdicts.toml"
    found = report(recordings("word"), *where).compared[recordings("word")[0]]
    verdict = HEARD.format("better").replace("[2.0, 9.5]", "[20.0, 30.02]")
    where[2].write_text("".join(f"[word.{d.id}]\n{verdict}" for d in found))
    assert report(recordings("word"), *where).passes


def test_the_reference_is_the_reference_and_counts(tmp_path: Path) -> None:
    a, b, none = tmp_path / "a", tmp_path / "b", tmp_path / "none"
    write(a, "one")
    write(b, "one")
    with pytest.raises(ValueError, match="a/one/result.json is of engine1-fork, .* Are the folders swapped"):
        report(recordings("one"), b, a, none)
    for itself in ((b, b), (a, a), (a, tmp_path / "b/../a")):
        with pytest.raises(ValueError, match="is compared with itself"):
            report(recordings("one"), *itself, none)
    write(tmp_path / "again", "one", build="6948987")
    assert report(recordings("one"), a, tmp_path / "again", none).passes  # the reference heard a second time
    (a / "one/passes.json").write_text('{"diag": [{"p": "Z-error", "error": "KeyError: 3"}]}')
    made = report(recordings("one"), a, b, none)
    assert not made.passes
    assert "missing: one: a reference that counts (pass Z-error: KeyError: 3)\n" in made.text()


@pytest.mark.parametrize("side", ["a", "b"])
def test_a_recording_without_a_result_does_not_pass(tmp_path: Path, side: str) -> None:
    write(tmp_path / side, "one")
    for other in ("a", "b"):
        write(tmp_path / other, "two")
    made = report(recordings("one", "two"), tmp_path / "a", tmp_path / "b", tmp_path / "none")
    assert not made.passes
    assert "missing: one: " in made.text()
    assert not report(
        [], tmp_path / "a", tmp_path / "b", tmp_path / "none"
    ).passes  # nothing compared is no proof either


def test_what_was_not_compared_stands_in_the_answer(tmp_path: Path) -> None:
    a, b, none = tmp_path / "a", tmp_path / "b", tmp_path / "none"
    rest = "break, which engine1-fork does not write"
    write(a, "one")
    write(b, "one")
    made = report(recordings("one"), a, b, none)
    assert made.answer == f"PASSES. NOT COMPARED: {rest}"
    assert "kinds of machine" not in made.text(), "engine1-fork's results never say, and that is known"
    made = report(recordings("one"), a, b, none, left_out=3)
    assert made.answer == f"PASSES IN PART. NOT COMPARED: 3 other recordings of the list; {rest}"

    write(b, "one", ran=False, texts={})
    made = report(recordings("one"), a, b, none)
    assert not made.passes
    assert "missing: one: the texts of yusuf_ali\n  missing: one: the main model's numbers\n" in made.text()
    assert not report(recordings("one"), a, b, none, without=["texts"]).passes
    made = report(recordings("one"), a, b, none, without=["texts", "main-model"])
    assert made.answer == f"PASSES IN PART. NOT COMPARED: the main model's numbers; the texts; {rest}"
    # The enhanced copy is another matter: whether one was made, the engine decided.
    np.save(a / "one/logprobs-enhanced.npy", np.zeros((2, 2)))
    assert not report(recordings("one"), a, b, none, without=["texts", "main-model"]).passes

    # The census: the main model did not run for the reference. Whether it ran for the new one changes nothing.
    write(a, "one", ran=False)
    for ran in (False, True):
        write(b, "one", ran=ran)
        answer = f"PASSES. NOT COMPARED: {rest}; the main model's numbers of 1 recordings"
        assert report(recordings("one"), a, b, none).answer == answer


def test_the_new_results_are_all_made_the_same_way(tmp_path: Path) -> None:
    for name in ("one", "two"):
        write(tmp_path / "a", name)
        write(tmp_path / "b", name)
    where = tmp_path / "a", tmp_path / "b", tmp_path / "none"
    assert report(recordings("one", "two"), *where).passes
    write(tmp_path / "b", "two", build="7654321")
    made = report(recordings("one", "two"), *where)
    assert not made.passes
    assert "\nnew: build 1234567 (1) AND 7654321 (1); models 3f9a1c07b2de on cpu (2)\n" in made.text()
    write(tmp_path / "b", "two", lambda r: r["made_by"].update(models="others"))
    made = report(recordings("one", "two"), *where)
    assert not made.passes
    assert "\nnew: build 1234567 (2); models 3f9a1c07b2de on cpu (1) AND others on cpu (1)\n" in made.text()
    write(tmp_path / "b", "two", ON_A_GPU)
    made = report(recordings("one", "two"), *where)
    assert not made.passes
    assert "\nnew: build 1234567 (2); models 3f9a1c07b2de on cpu (1) AND 3f9a1c07b2de on gpu (1)\n" in made.text()


def test_the_main_models_numbers_are_compared_within_one_mode_only(tmp_path: Path) -> None:
    """A GPU and a processor never give the same to the bit. All else is compared, and the answer names the numbers."""
    a, b, gpu, none = (tmp_path / name for name in ("a", "b", "gpu", "none"))
    for folder, changes in ((a, []), (b, []), (gpu, [ON_A_GPU])):
        write(folder, "one", *changes)
        for which in ("main", "enhanced"):
            np.save(folder / f"one/logprobs-{which}.npy", np.full((2, 2), float(folder == gpu)))
    for reference, first in ((a, "break, which engine1-fork does not write; "), (b, "")):
        made = report(recordings("one"), reference, gpu, none)
        other_modes = "the main model's numbers of 1 recordings: one side is of a GPU, and the other of a processor"
        assert made.answer == f"PASSES. NOT COMPARED: {first}{other_modes}"
    write(tmp_path / "again", "one", ON_A_GPU)
    for which in ("main", "enhanced"):
        np.save(tmp_path / f"again/one/logprobs-{which}.npy", np.zeros((2, 2)))
    [found] = report(recordings("one"), gpu, tmp_path / "again", none).compared.values()
    assert [d.what[-14:] for d in found] == ["enhanced sound", "the main sound"]
    # Whether there was a clearer copy is no question of the last bits.
    (gpu / "one/logprobs-enhanced.npy").unlink()
    [[missing]] = report(recordings("one"), a, gpu, none).compared.values()
    assert (missing.what, missing.new) == ("an enhanced copy was heard", "none")


def test_an_earlier_run_of_the_package_can_be_the_reference(tmp_path: Path) -> None:
    before, after, none = tmp_path / "before", tmp_path / "after", tmp_path / "none"
    for name in ("one", "two"):
        write(before, name)
        (before / name / "passes.json").unlink()  # it has no diagnostics: what failed has no result
        write(after, name, build="7654321")
    made = report(recordings("one", "two"), before, after, none)
    assert made.answer == "PASSES. Everything was compared."
    assert "\nreference: build 1234567 (2); models 3f9a1c07b2de on cpu (2)\nnew: build 7654321 (2); " in made.text()

    def likelier(r: Document) -> None:
        r["words"][0]["break"] = 0.25

    write(after, "two", likelier, build="7654321")
    made = report(recordings("one", "two"), before, after, none)
    assert made.passes
    assert "\n`break` is another for 1 words of 1 recordings, by up to 0.25. No caption shows it.\n" in made.text()

    write(before, "two", build="7777777")
    assert not report(recordings("one", "two"), before, after, none).passes  # a reference of two builds is none


def test_texts_that_the_reference_does_not_have_are_named(tmp_path: Path) -> None:
    """Else every translation could change, and the answer would be that everything was compared."""
    before, after, none = tmp_path / "before", tmp_path / "after", tmp_path / "none"
    write(before, "one", texts={})
    write(after, "one")
    made = report(recordings("one"), before, after, none)
    assert made.answer == "PASSES. NOT COMPARED: the texts in yusuf_ali of 1 recordings"
    write(after, "one", texts={})
    made = report(recordings("one"), before, after, none)
    assert made.answer == "PASSES. NOT COMPARED: the texts in any Source of 1 recordings"
    (after / "one/result.json").unlink()
    assert report(recordings("one"), before, after, none).answer == "DOES NOT PASS."


def test_two_kinds_of_machine_are_told(tmp_path: Path) -> None:
    before, after, none = tmp_path / "before", tmp_path / "after", tmp_path / "none"
    for name, machine in (("one", "AuthenticAMD 25 1"), ("two", "GenuineIntel 6 106")):
        write(before, name, machine="GenuineIntel 6 106")
        write(after, name, machine=machine)
    made = report(recordings("one", "two"), before, after, none)
    assert made.passes
    assert "; heard on AuthenticAMD 25 1 (1) AND GenuineIntel 6 106 (1)\n" in made.text()
    assert "\n1 recordings were heard on two kinds of machine: the second model may write other" in made.text()
    write(before, "one")
    made = report(recordings("one", "two"), before, after, none)
    assert "\n1 recordings may have been heard on two kinds of machine: one side does not say on which" in made.text()
    write(before, "one", build="6948987", machine="AuthenticAMD 25 17")  # engine1-fork, where it says it
    made = report(recordings("one"), before, after, none)
    assert "\n1 recordings were heard on two kinds of machine: " in made.text()


def test_an_enhanced_copy_of_which_neither_side_kept_the_numbers(tmp_path: Path) -> None:
    """Two runs of the package, both with the answers that engine1-fork's results have."""
    b, c, none = tmp_path / "b", tmp_path / "c", tmp_path / "none"
    for folder in (b, c):
        write(folder, "one", ran=False, numbers=KEPT, copy=True)
    answer = report(recordings("one"), b, c, none).answer
    assert answer.startswith("PASSES. NOT COMPARED: ") and "the enhanced copies of 1 recordings" in answer
    write(c, "one")
    np.save(c / "one/logprobs-enhanced.npy", np.zeros((2, 2)))  # one side has them: they are still not compared
    assert "the enhanced copies of 1 recordings" in report(recordings("one"), b, c, none).answer
    write(c, "one", ran=False, numbers=KEPT, copy=False)
    [[found]] = report(recordings("one"), b, c, none).compared.values()
    assert (found.what, found.new) == ("an enhanced copy was heard", "none")


@pytest.mark.parametrize(
    ("field", "value", "why"),
    [
        ("verdict", '"fine"', "the verdict is one of"),
        ("by", '" "', "who gave it"),
        ("on", '"yesterday"', "who gave it"),
        ("heard", "[]", "which seconds"),
        ("heard", "[9.0, 9.0]", "which seconds"),
        ("heard", "[2.0, inf]", "which seconds"),
        ("on", "2999-01-01", "a date that has been"),
        ("why", '"a b c d"', "in a sentence"),
        ("on", None, "missing 1 required positional argument: 'on'"),
        ("heard", None, "which seconds"),
    ],
)
def test_a_verdict_says_who_when_what_and_why(tmp_path: Path, field: str, value: str | None, why: str) -> None:
    lines = [line for line in HEARD.format("better").splitlines() if not line.startswith(f"{field} =")]
    lines += [f"{field} = {value}"] if value else []
    (tmp_path / "v.toml").write_text("[one.12345678]\n" + "\n".join(lines))
    with pytest.raises(ValueError, match=f"one.12345678: .*{why}"):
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
    with pytest.raises(ValueError, match="67 recordings, and fast_set.toml says 174"):  # 98 videos and 8 files are gone
        (tmp_path / "set.toml").write_text(listed)
        fast_set(tmp_path / "set.toml")
    (tmp_path / "set.toml").write_text(listed.replace("= 174", "= 67").replace("= 514", "= 2"))
    found = fast_set(tmp_path / "set.toml")
    assert [r.name for r in found if r.kind == "real videos"] == ["video-aaaaaaaa", "video-bbbbbbbb"]
    assert [r.name for r in found if r.kind == "files that need care"] == ["empty"]
    [tight] = [r.file.name for r in found if r.name == "dev__tight_dev_01__hard_combo"]

    sounds = {"vid__a.mp4.flac": "1", "dev__own_a__clean.flac": "1", tight: "2", "t__tight.flac": "2"}
    sounds |= {"t__qab_fatir-b4.flac": "3", "dev__new.flac": "4", "t__new.flac": "4", "dev__new__pa_mosque.flac": "5"}
    (tmp_path / "keys.json").write_text(json.dumps({name: [key, 60.0] for name, key in sounds.items()}))
    (tmp_path / "716.txt").write_text("\n".join(sounds))
    assert [r.name for r in census(tmp_path / "set.toml")] == ["dev__new", "dev__new__pa_mosque"]

    (tmp_path / "716.txt").write_text("dev__new.flac")
    with pytest.raises(ValueError, match="1 recordings, and fast_set.toml says 2"):
        census(tmp_path / "set.toml")

    (tmp_path / "made/empty.mp3").unlink()
    with pytest.raises(ValueError, match="no recordings in"):
        fast_set(tmp_path / "set.toml")


def test_the_command_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(command_line, "fast_set", lambda: recordings("one", "two", "three"))
    for name in ("one", "two"):
        write(tmp_path / "a", name)
        write(tmp_path / "b", name, ran=False)

    def called(*args: str) -> tuple[int, str]:
        monkeypatch.setattr("sys.argv", ["parity", *args])
        return command_line.main(), capsys.readouterr().out

    folders = str(tmp_path / "a"), str(tmp_path / "b")
    assert called("--only", "two", "--only", "one", "list") == (0, "one\t/one.wav\ntwo\t/two.wav\n")
    assert called("--only", "one", "compare", *folders)[0] == 1
    code, out = called("--only", "one", "compare", *folders, "--without", "main-model")
    assert code == 3
    answer = "PASSES IN PART. NOT COMPARED: the main model's numbers; 2 other recordings of the list; "
    assert out.splitlines()[-1].startswith(answer)
    for name in ("one", "two", "three"):
        write(tmp_path / "a", name)
        write(tmp_path / "b", name)
    assert called("compare", *folders)[0] == 0
    with pytest.raises(SystemExit):
        called("--only", "one", "--only", "four", "list")
    assert "not in the list: four" in capsys.readouterr().err
