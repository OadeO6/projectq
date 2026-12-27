"""The comparison, on made-up differences of every class: one that never fails would prove nothing."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from projectq_contracts.recognition import Recognition

from tests.parity.compare import END, Difference, compare
from tests.parity.quran import arabic
from tests.parity.recordings import Recording, fast_set
from tests.parity.report import read_verdicts, report
from tests.parity.results import Result, read

EXAMPLES = Path(__file__).parents[2] / "packages/contracts/examples/recognition/good"
Document = dict[str, Any]
Change = Callable[[Document], object]


def heard(name: str, change: Change = lambda r: None) -> Result:
    document = json.loads((EXAMPLES / f"{name}.json").read_text(encoding="utf-8"))
    change(document)
    return Result(Recognition.model_validate_json(json.dumps(document)), None, "5e" * 32, frozenset())


def differences(name: str, change: Change) -> list[Difference]:
    return compare(heard(name), heard(name, change))


def later(where: str, n: int, field: str, ms: int) -> Change:
    def change(r: Document) -> None:
        r[where][n][field] += ms

    return change


def both(*changes: Change) -> Change:
    return lambda r: [change(r) for change in changes]


def without_word(n: int) -> Change:
    """Word `n` is not recognised; the captions close up behind it."""

    def change(r: Document) -> None:
        del r["words"][n]
        for c in r["captions"]:
            c["first"] -= c["first"] > n
            c["last"] -= c["last"] >= n

    return change


def one_caption_of_the_first_two(r: Document) -> None:
    first, second = r["captions"][:2]
    r["captions"][:2] = [{**first, "last": second["last"], "end": second["end"]}]


def the_repeat_said_elsewhere(r: Document) -> None:
    """The second time 26:217 is said, seven seconds after the first, moves by more than a word can."""
    for w in r["words"][4:8]:
        w["start"], w["end"] = w["start"] - 1100, w["end"] - 1100


# weak-evidence: 23 words, no notes; its first caption is words 0 and 1, from 120 to 2000, and word 1 ends at 1960.
# starts-inside-a-verse: 4 words and one note, verse_open_start from 0 to 300.
# repeated-verse: 26:217 said twice, words 0-3 and 4-7.


def test_two_equal_results_are_the_same() -> None:
    for example in EXAMPLES.glob("*.json"):
        assert differences(example.stem, lambda r: None) == []


@pytest.mark.parametrize(
    "change", [lambda r: r["made_by"].update(build="new"), lambda r: r["words"][0].update({"break": 0.5})]
)
def test_who_made_it_and_what_the_reference_does_not_write_are_no_difference(change: Change) -> None:
    assert differences("weak-evidence", change) == []


@pytest.mark.parametrize(
    ("name", "change", "what"),
    [
        ("weak-evidence", later("captions", 0, "end", 10), "a caption ends elsewhere"),
        ("weak-evidence", later("captions", 0, "end", END), "a caption ends elsewhere"),
        ("weak-evidence", later("captions", 0, "end", -40), "a caption ends elsewhere"),  # its word ends at 1960 too
        ("weak-evidence", later("words", 0, "end", -20), "a word ends elsewhere"),
        ("weak-evidence", lambda r: r.update(unexplained=r["unexplained"] + 90), "how much is unexplained"),
        ("starts-inside-a-verse", later("notes", 0, "end", 20), "a note moved"),
    ],
)
def test_an_end_that_moved_a_little_is_timing_only(name: str, change: Change, what: str) -> None:
    assert [(d.kind, d.what) for d in differences(name, change)] == [("timing", what)]


@pytest.mark.parametrize(
    ("name", "change", "what", "reference", "new"),
    [
        (
            "weak-evidence",
            later("captions", 0, "end", -50),
            "a caption vanishes before its last word is finished",
            "18:1:1-2 until 0:02.000",
            "18:1:1-2 until 0:01.950",
        ),
        (  # also when the new engine says the word was finished by then
            "weak-evidence",
            both(later("captions", 0, "end", -50), later("words", 1, "end", -50)),
            "a caption vanishes before its last word is finished",
            "18:1:1-2 until 0:02.000",
            "18:1:1-2 until 0:01.950",
        ),
        (
            "weak-evidence",
            later("captions", 0, "end", END + 1),
            "a caption ends elsewhere",
            "18:1:1-2 until 0:02.000",
            "18:1:1-2 until 0:02.101",
        ),
        (
            "weak-evidence",
            later("captions", 0, "start", 10),
            "a caption begins elsewhere",
            "18:1:1-2 at 0:00.120",
            "18:1:1-2 at 0:00.130",
        ),
        (
            "weak-evidence",
            later("words", 1, "start", -10),
            "a word begins elsewhere",
            "18:1:2 at 0:01.040",
            "18:1:2 at 0:01.030",
        ),
        ("weak-evidence", without_word(3), "other words", "18:1:4", ""),
        ("weak-evidence", lambda r: r["words"][3].update(ref="18:4:4"), "other words", "18:1:4", "18:4:4"),
        ("weak-evidence", one_caption_of_the_first_two, "another cut", "18:1:2 | 18:1:3", "18:1:2 18:1:3"),
        (
            "weak-evidence",
            lambda r: r["captions"][0].update(doubt=["too_fast"]),
            "another doubt",
            "18:1:1-2: none",
            "18:1:1-2: too_fast",
        ),
        (
            "weak-evidence",
            lambda r: r["captions"][0].update(quoted=True),
            "another quoted",
            "18:1:1-2: none",
            "18:1:1-2: True",
        ),
        (
            "weak-evidence",
            lambda r: r["notes"].append({"code": "words_skipped", "words": ["18:1:4"]}),
            "a new note",
            "",
            '{"code":"words_skipped","words":["18:1:4"]}',
        ),
        ("no-recitation", lambda r: r["notes"].clear(), "a note is gone", '{"code":"no_recitation_found"}', ""),
        ("weak-evidence", lambda r: r.update(sound=27640), "how much sound", "27650 ms", "27640 ms"),
        ("weak-evidence", lambda r: r.update(unexplained=9000), "how much is unexplained", "210 ms", "9000 ms"),
        ("weak-evidence", lambda r: r.update(duration=30030), "the length", "30020 ms", "30030 ms"),
    ],
)
def test_anything_else_is_structural(name: str, change: Change, what: str, reference: str, new: str) -> None:
    found = [d for d in differences(name, change) if d.kind == "structural"]
    assert [(d.what, d.reference, d.new) for d in found] == [(what, reference, new)]


def test_a_repeat_that_moved_is_not_taken_for_the_other_copy() -> None:
    found = differences("repeated-verse", the_repeat_said_elsewhere)
    assert {d.kind for d in found} == {"structural"}
    assert [(d.reference, d.new) for d in found if d.what == "other words"] == [("26:217:1-4", "26:217:1-4")]


def test_words_that_are_lost_side_by_side_are_one_place_to_listen_to() -> None:
    found = differences("weak-evidence", both(without_word(4), without_word(3)))
    assert [(d.reference, d.start, d.end) for d in found] == [("18:1:4-5", 4700, 6700)]


def test_a_field_the_comparison_does_not_know_is_never_the_same(monkeypatch: pytest.MonkeyPatch) -> None:
    changed = heard("starts-inside-a-verse")
    assert changed.recognition is not None
    newer = changed.recognition.model_copy(update={"format": 2})  # stands for a field a later contract adds
    found = compare(changed, Result(newer, None, changed.sound, frozenset()))
    assert [(d.kind, d.what) for d in found] == [("structural", "something this comparison does not know")]


def test_the_file_itself_is_compared() -> None:
    one = heard("weak-evidence")
    refused = Result(None, "not_audio", None, frozenset())
    assert compare(refused, refused) == []
    assert [d.what for d in compare(one, Result(None, "no_audio_stream", one.sound, frozenset()))] == ["refused"]
    other_sound = Result(one.recognition, None, "ab" * 32, frozenset())
    assert [(d.kind, d.what) for d in compare(one, other_sound)] == [("structural", "the sound itself")]
    warned = Result(one.recognition, None, one.sound, frozenset({"stereo_out_of_phase"}))
    assert [(d.reference, d.new) for d in compare(one, warned)] == [("none", "stereo_out_of_phase")]


def test_a_result_of_engine1_fork_becomes_a_recognition(tmp_path: Path) -> None:
    """All its shapes: a verse, a caption that goes on into the next one, a formula, and each kind of warning."""
    verse = {"type": "verse", "surah": 1, "ayah": 2, "word_range": [3, 4], "ar": "…", "en": "…"}
    result = {
        "segments": [
            {"id": 1, "type": "basmala", "start": 0.1, "end": 1.0, "words": [[0.1, 0.3], [0.3, 1.0]]},
            {**verse, "id": 2, "start": 1.2, "end": 2.29, "words": [[1.2, 1.5], [1.5, 1.9], [1.9, 2.3]]}
            | {"continues": [{"surah": 1, "ayah": 3, "word_range": [1, 1]}], "doubt": ["too_fast"], "quoted": True},
        ],
        "summary": {
            "duration": 4.0,
            "sound_seconds": 3.5,
            "unexplained_sound_seconds": 0.29,
            "warnings": [
                {"code": "stereo_out_of_phase", "message": "…"},
                {"code": "quoted_in_speech", "ranges": [[1.2, 2.3], [3.0, 3.1]]},
                {"code": "words_missing", "missing": [[1, 2, 1], [1, 2, 2]], "from_s": 0.5, "to_s": 1.2}
                | {"voiced_s": 0.4, "probably_recited": True},
            ],
        },
    }
    (tmp_path / "result.json").write_text(json.dumps({"json": result, "about": {"sound": "ab" * 32}}))
    got = read(tmp_path / "result.json")
    assert (got.error, got.sound, got.warnings) == (None, "ab" * 32, frozenset({"stereo_out_of_phase"}))
    assert got.recognition is not None
    r = json.loads(got.recognition.to_json())
    assert [(w["ref"], w["start"], w["end"]) for w in r["words"]] == [
        ("basmala:1", 100, 300),
        ("basmala:2", 300, 1000),
        ("1:2:3", 1200, 1500),
        ("1:2:4", 1500, 1900),
        ("1:3:1", 1900, 2300),
    ]
    assert r["captions"] == [
        {"first": 0, "last": 1, "start": 100, "end": 1000},
        {"first": 2, "last": 4, "start": 1200, "end": 2290, "doubt": ["too_fast"], "quoted": True},
    ]
    assert r["notes"] == [
        {"code": "quoted_in_speech", "start": 1200, "end": 2300},
        {"code": "quoted_in_speech", "start": 3000, "end": 3100},
        {"code": "words_missing", "start": 500, "end": 1200, "voiced": 400}
        | {"words": ["1:2:1", "1:2:2"], "probably_recited": True},
    ]
    assert (r["duration"], r["sound"], r["unexplained"]) == (4000, 3500, 290)

    (tmp_path / "result.json").write_text(json.dumps({"json": {"error": {"code": "not_audio"}}, "about": {}}))
    assert read(tmp_path / "result.json") == Result(None, "not_audio", None, frozenset())


def test_a_reference_is_shown_with_its_words() -> None:
    assert arabic("112:1:1-2 until 0:02.000") == "قُلْ هُوَ"  # without the basmala in front of the surah
    assert arabic("basmala:1 | 1:2:1 at 0:01.500") == "بِسْمِ | ٱلْحَمْدُ"
    assert arabic("2:181:3-4") == "بَعْدَ مَا سَمِعَهُۥ"  # "ba'da ma" has one number
    assert arabic("210 ms, too_fast") == ""


def write(folder: Path, name: str, change: Change = lambda r: None) -> None:
    recognition = heard("weak-evidence", change).recognition
    assert recognition is not None
    (folder / name).mkdir(parents=True)
    document = {"recognition": json.loads(recognition.to_json()), "sound": "5e" * 32, "warnings": []}
    (folder / name / "result.json").write_text(json.dumps(document))


def test_only_a_judged_difference_passes(tmp_path: Path) -> None:
    a, b, verdicts = tmp_path / "a", tmp_path / "b", tmp_path / "verdicts.toml"
    recordings = [Recording(n, Path(f"/{n}.wav"), "real videos") for n in ("equal", "ends", "word")]
    changes: list[Change] = [lambda r: None, later("captions", 0, "end", 10), without_word(3)]
    for r, change in zip(recordings, changes, strict=True):
        write(a, r.name)
        write(b, r.name, change)

    made = report(recordings, a, b, verdicts)
    [difference] = made.compared[recordings[2]]
    assert not made.passes
    text = made.text()
    assert "3 recordings compared: 1 the same, 1 timing only, 1 structural; 0 without a result\nDOES NOT PASS" in text
    assert (
        f"NOT JUDGED: 1\nword   real videos   /word.wav\n  {difference.id}  0:04.700 to 0:06.200  other words" in text
    )
    assert "ends: 1, such as a caption ends elsewhere: 18:1:1-2 until 0:02.000 -> 18:1:1-2 until 0:02.010" in text

    for verdict, passes in (("worse", False), ("as good", True), ("better", True)):
        verdicts.write_text(f'[word.{difference.id}]\nverdict = "{verdict}"\nwhy = "heard it"\n')
        made = report(recordings, a, b, verdicts)
        assert (made.passes, verdict.upper() + ": 1" in made.text()) == (passes, True)

    # The verdict was given to that difference: another one in its place is judged anew.
    (b / "word/result.json").unlink()
    (b / "word").rmdir()
    write(b, "word", without_word(4))
    assert not report(recordings, a, b, verdicts).passes


def test_a_recording_without_a_result_does_not_pass(tmp_path: Path) -> None:
    write(tmp_path / "a", "one")
    made = report(
        [Recording("one", Path("/one.wav"), "real videos")], tmp_path / "a", tmp_path / "b", tmp_path / "none"
    )
    assert not made.passes
    assert "no result: one" in made.text()
    assert not report([], tmp_path, tmp_path, tmp_path / "none").passes  # nothing compared is no proof either


@pytest.mark.parametrize("given", ['verdict = "fine"\nwhy = "x"', 'verdict = "as good"\nwhy = " "'])
def test_a_verdict_needs_a_reason(tmp_path: Path, given: str) -> None:
    (tmp_path / "v.toml").write_text(f"[one.12345678]\n{given}\n")
    with pytest.raises(ValueError, match="needs a `why`"):
        read_verdicts(tmp_path / "v.toml")


def test_the_fast_set_can_be_read(tmp_path: Path) -> None:
    (tmp_path / "videos").mkdir()
    for name in ("a" * 32 + ".mp4", "a" * 32 + "::.mp4", "b" * 32 + ".mp4"):
        (tmp_path / "videos" / name).touch()
    listed = (Path(__file__).with_name("fast_set.toml")).read_text(encoding="utf-8")
    (tmp_path / "set.toml").write_text(listed.replace('"/home/ubuntu/samples"', f'"{tmp_path}/videos"'))
    found = fast_set(tmp_path / "set.toml")
    assert [r.name for r in found if r.kind == "real videos"] == ["video-aaaaaaaa", "video-bbbbbbbb"]
    assert [r.name for r in found if r.kind == "nothing recited"] == [
        "dev__nonspeech_dev_01",
        "ho2__nonspeech2_01",
        "ho2__nonspeech2_05",
    ]
