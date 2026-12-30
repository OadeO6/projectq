"""The comparison of whole caption files, on a made-up translation: it sees what differs, and says what is missing."""

import json
from pathlib import Path
from typing import Any

import pytest
from made_source import make
from projectq_engine import EngineError, Sources, render
from projectq_engine.quran import Quran
from projectq_engine.rendering.sources import Known

from tests.parity import captions
from tests.parity.captions import (
    compare_captions,
    differences,
    made_up,
    same_as_result,
    showing,
    with_the_fault,
    wrongly_mended,
)
from tests.parity.quran import TEXT


@pytest.fixture(scope="module")
def sources(tmp_path_factory: pytest.TempPathFactory) -> Path:
    made = tmp_path_factory.mktemp("sources")
    make(made)
    return made


def test_every_place_that_differs() -> None:
    one = {"a": [1, {"b": "x"}], "c": True}
    assert list(differences(one, one)) == []
    assert [d.at for d in differences(one, {"a": [2, {"b": "y"}], "d": 1})] == ["a[0]", "a[1].b", "c", "d"]
    assert [d.at for d in differences({"a": [1]}, {"a": [1, 2]})] == ["a"]


def test_the_made_up_recitations_have_every_verse_and_every_oddity() -> None:
    made = made_up()
    assert {name: heard.to_json() for name, heard in made_up().items()} == {n: h.to_json() for n, h in made.items()}
    quran = Quran(TEXT)
    verses, crossing, left_out, back = set(), 0, 0, 0
    for heard in made.values():
        for cut in heard.captions:
            numbers = [quran.number(word.ref) for word in heard.words[cut.first : cut.last + 1]]
            if not quran.is_formula(numbers[0]):
                verses |= {quran.verse(number) for number in numbers}
                crossing += quran.verse(numbers[0]) != quran.verse(numbers[-1])
                left_out += numbers[-1] - numbers[0] >= len(numbers)
        said = [quran.number(word.ref) for word in heard.words]
        back += sum(b < a < quran.count for a, b in zip(said, said[1:], strict=False))
    assert len(verses) == 6236 and min(crossing, left_out, back) > 100
    ways = [name for name in made if name.startswith("made-up-94-7-")]  # of three words
    assert len(ways) == 11 and len({made[way].to_json() for way in ways}) == 11


def test_a_difference_and_a_missing_file_are_counted(
    sources: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    two = {name: heard for name, heard in made_up().items() if name in ("made-up-154", "made-up-155")}
    monkeypatch.setattr(captions, "made_up", lambda: two)
    monkeypatch.setitem(captions.LOSES_THE_END, "names", {(102, 1)})
    (tmp_path / "names").mkdir()
    source = Sources(sources)["names"]
    faulty, _ = with_the_fault(source)
    for name, recognised in two.items():
        body = render(recognised, faulty).model_dump(by_alias=True, exclude_none=True)
        (tmp_path / f"names/{name}.json").write_text(json.dumps(body))

    def compared(*only: str) -> int:
        return compare_captions(tmp_path, [], tmp_path, sources, only)

    assert compared("names") == 0 and "DIFFERENT: 0. MISSING: 0" in capsys.readouterr().out
    assert compared("names", "other") == 1 and "other: MISSING" in capsys.readouterr().out
    for caption in body["captions"][:21]:
        caption["text"] += "."
    (tmp_path / f"names/{name}.json").write_text(json.dumps(body))
    assert compared("names") == 1
    said = capsys.readouterr().out
    assert "captions[3].text" in said and "and 1 more differences" in said
    (tmp_path / f"names/{name}.json").unlink()
    assert compared("names") == 1 and "DIFFERENT: 0. MISSING: 1" in capsys.readouterr().out
    name, recognised = next((n, r) for n, r in two.items() if any(word.ref == "102:1:2" for word in r.words))
    mended = render(recognised, source).to_json()  # it is not engine1-fork's text, and may not pass for it
    (tmp_path / f"names/{name}.json").write_text(mended)
    assert compared("names") == 2 and "102:1:2" in capsys.readouterr().out
    (tmp_path / f"names/{name}.json").write_text(render(recognised, faulty).to_json())
    assert compared("names") == 1
    with monkeypatch.context() as unmended:  # `render` with engine1-fork's fault does not pass for ours
        unmended.setattr(Known, "recited_to", lambda known, _: known)
        assert compared("names") == 2 and "text, mended" in capsys.readouterr().out
    monkeypatch.setitem(captions.LOSES_THE_END, "names", set())
    assert compared("names") == 2 and "other verses than before: [(102, 1)]" in capsys.readouterr().out


def test_the_verses_that_engine1_cuts_off(sources: Path) -> None:
    source = Sources(sources)["names"]
    faulty, short = with_the_fault(source)
    assert short == {(102, 1)}
    known, there = source.known((102, 1)), faulty.known((102, 1))
    assert (known.recited_to(2).ends, known.recited_to(1).ends, there.recited_to(2).ends) == ([1, 2], [1, 1], [1, 1])
    shown = [[(102, 1)], [(102, 2)], [(1, 1), (102, 1)]]
    bodies = [{"verses": [{"surah": surah, "ayah": ayah} for surah, ayah in verses]} for verses in shown]
    assert showing({"captions": [*bodies, {"formula": "basmala"}]}, short) == [0, 2]


@pytest.mark.parametrize(
    ("captions", "wrong"),
    [
        ([([(1, 1, 2)], "102:1:1 102:1:2")], 0),
        ([([(1, 1, 2)], "102:1:1")], 1),
        ([([(1, 1, 1)], "102:1:1"), ([(1, 2, 2)], "102:1:2")], 0),
        ([([(1, 1, 1)], "102:1:1"), ([(1, 2, 2)], "102:1:1 102:1:2")], 1),  # shown twice
        ([([(1, 1, 1)], "as there")], 0),  # it stops before the last word
        ([([(1, 1, 1)], "102:1:1")], 1),
        ([([(1, 2, 2)], "(\u2026102:1:2)")], 0),
        ([([(1, 2, 2)], "102:1:1")], 1),
        ([([(1, 1, 2), (2, 1, 1)], "102:1:1 102:1:2 102:2:1")], 0),
        ([([(1, 1, 2), (2, 1, 1)], "102:1:1 102:2:1")], 1),
        ([([(1, 2, 2), (2, 1, 1)], "102:2:1")], 0),  # known, and as in engine1-fork
        ([([(2, 1, 1)], "anything")], 0),
    ],
)
def test_what_ours_must_say_of_the_verses_that_engine1_cuts_off(
    sources: Path, captions: list[tuple[list[tuple[int, int, int]], str]], wrong: int
) -> None:
    body = {
        "captions": [
            {"text": text, "verses": [{"surah": 102, "ayah": ayah, "words": [a, b]} for ayah, a, b in shown]}
            for shown, text in captions
        ]
    }
    found = wrongly_mended(body, ["as there"] * len(captions), Sources(sources)["names"], {(102, 1)})
    assert len(list(found)) == wrong


def test_a_recognition_that_cannot_be_rendered_is_counted(
    sources: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def fails(*_: Any) -> None:
        raise EngineError("render_failed", "ValueError: min() of nothing", retryable=False)

    two = dict(list(made_up().items())[-2:])
    monkeypatch.setattr(captions, "made_up", lambda: two)
    monkeypatch.setitem(captions.LOSES_THE_END, "names", {(102, 1)})
    monkeypatch.setattr(captions, "render", fails)
    (tmp_path / "names").mkdir()
    for name in two:
        (tmp_path / f"names/{name}.json").write_text("{}")
    assert compare_captions(tmp_path, [], tmp_path, sources, ["names"]) == 2
    assert "min() of nothing" in capsys.readouterr().out


OURS: dict[str, Any] = {
    "captions": [{"text": "one", "arabic": "قُلْ"}, {"text": "one", "arabic": "قُلْ", "repeated": True}],
    "surahs": [{"surah": 112, "name": "Al-Ikhlas", "ayahs": [1, 1]}],
    "review": {"needed": True, "reasons": ["words_missing"]},
    "recitation_percent": 50.1,
}


def result(**summary: Any) -> dict[str, Any]:
    said = {"review_reasons": ["audio_shorter_than_declared", "words_missing"], "recitation_percent": 50.12}
    said |= {"surahs": [{"surah": 112, "name_en": "Al-Ikhlas", "ayahs": [1, 1]}]} | summary
    return {"summary": said, "segments": [{"en": "one", "ar": "قُلْ"}, {"en": "one", "ar": "قُلْ", "repeat": 1}]}


def test_what_a_result_of_engine1_says_as_well() -> None:
    """What it says of the uploaded file is not in a caption file: `prepare` says it."""
    assert list(same_as_result(OURS, result())) == []
    assert len(list(same_as_result(OURS, result(recitation_percent=50.3)))) == 1
    assert len(list(same_as_result(OURS, result(review_reasons=[])))) == 2  # needed, and why
    assert len(list(same_as_result(OURS, result(surahs=[])))) == 1
    for name, other in (("en", "two"), ("ar", "قَالَ"), ("repeat", 0)):
        found = result()
        found["segments"][1][name] = other
        assert len(list(same_as_result(OURS, found))) == 1, name
