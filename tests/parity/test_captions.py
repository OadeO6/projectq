"""The comparison of whole caption files, on a made-up translation: it sees what differs, and says what is missing."""

import json
from pathlib import Path
from typing import Any

import pytest
from made_source import make
from projectq_engine import EngineError, Sources, render
from projectq_engine.quran import Quran
from projectq_engine.rendering.sources import LIST, Known

from tests.parity import captions
from tests.parity.captions import _every_way, compare_captions, cut_off, differences, made_up, same_as_result, showing
from tests.parity.quran import TEXT
from tests.parity.sums import write_sums


@pytest.fixture(scope="module")
def sources(tmp_path_factory: pytest.TempPathFactory) -> Path:
    made = tmp_path_factory.mktemp("sources")
    make(made)
    (made / "made_by.json").write_text('{"reference": "6948987"}')
    write_sums(made, LIST)
    return made


@pytest.fixture
def reference(tmp_path: Path) -> Path:
    (tmp_path / "commit.txt").write_text("6948987\n")
    return tmp_path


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


def test_the_short_verses_are_recited_in_every_way() -> None:
    once = [[[0]], [[0], [1]], [[0, 1]], [[1]]]
    ways = _every_way(range(2))
    assert sorted(ways[:4]) == once and len(ways) == 20 and [[1], [0], [1]] in ways and [[0, 1], [0]] in ways
    made = [heard for name, heard in made_up().items() if name.startswith("made-up-short-")]
    of_three = {tuple(word.ref for word in heard.words if word.ref.startswith("94:7:")) for heard in made}
    assert len(made) == len(_every_way(range(3))) == 156 and ("94:7:3", "94:7:1", "94:7:3") in of_three


def test_a_difference_and_a_missing_file_are_counted(
    sources: Path, reference: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    two = {name: heard for name, heard in made_up().items() if name in ("made-up-154", "made-up-155")}
    monkeypatch.setattr(captions, "made_up", lambda: two)
    monkeypatch.setitem(captions.LOSES_THE_END, "names", {(102, 1)})
    (tmp_path / "names").mkdir()
    source = Sources(sources)["names"]
    for name, recognised in two.items():
        body = render(recognised, source).model_dump(by_alias=True, exclude_none=True)
        (tmp_path / f"names/{name}.json").write_text(json.dumps(body))

    def compared(*only: str) -> int:
        return compare_captions(reference, [], tmp_path, sources, only)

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
    (tmp_path / f"names/{name}.json").write_text(render(recognised, source).to_json())
    assert compared("names") == 1
    with monkeypatch.context() as cut:  # with engine1-fork's fault it does not pass
        cut.setattr(Known, "recited_to", lambda known, _: known)
        assert compared("names") == 2 and "102:1:2" in capsys.readouterr().out
    monkeypatch.setitem(captions.LOSES_THE_END, "names", set())
    assert compared("names") == 2 and "other verses than before: [(102, 1)]" in capsys.readouterr().out


def test_the_results_themselves_count_only_for_tables_of_the_same_texts(
    sources: Path, reference: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The results of the reference are in its own copy of Yusuf Ali, and the tables may be of the printed one."""
    name, heard = list(made_up().items())[-1]
    monkeypatch.setattr(captions, "results", lambda *_: [(name, {"translation": {"id": "names"}})])
    monkeypatch.setattr(captions, "recognitions", lambda _: {name: heard})
    monkeypatch.setattr(captions, "same_as_result", lambda *_: differences("ours", "theirs"))
    monkeypatch.setitem(captions.LOSES_THE_END, "names", {(102, 1)})
    (tmp_path / "names").mkdir()
    (tmp_path / f"names/{name}.json").write_text(render(heard, Sources(sources)["names"]).to_json())
    assert compare_captions(reference, [], tmp_path, sources, ["names"]) == 1
    assert "1 against the result itself too. DIFFERENT: 1" in capsys.readouterr().out
    (reference / "commit.txt").write_text("6948987 with another text\n")
    assert compare_captions(reference, [], tmp_path, sources, ["names"]) == 0
    assert "0 against the result itself too. DIFFERENT: 0" in capsys.readouterr().out


def test_the_verses_that_engine1_cuts_off(sources: Path) -> None:
    source = Sources(sources)["names"]
    assert (short := cut_off(source)) == {(102, 1)}
    known = source.known((102, 1))
    assert (known.recited_to(2).ends, known.recited_to(1).ends) == ([1, 2], [1, 1])
    shown = [[(102, 1)], [(102, 2)], [(1, 1), (102, 1)]]
    bodies = [{"verses": [{"surah": surah, "ayah": ayah} for surah, ayah in verses]} for verses in shown]
    assert showing({"captions": [*bodies, {"formula": "basmala"}]}, short) == [0, 2]


def test_a_recognition_that_cannot_be_rendered_is_counted(
    sources: Path, reference: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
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
    assert compare_captions(reference, [], tmp_path, sources, ["names"]) == 2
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


def test_a_text_that_is_cut_off_in_a_result_is_not_held_against_it() -> None:
    """It is compared in the caption file, where engine1-fork was given the end."""
    verses = [{"surah": 102, "ayah": 1}]
    ours = OURS | {"captions": [OURS["captions"][0] | {"verses": verses, "text": "one and all"}, OURS["captions"][1]]}
    assert list(same_as_result(ours, result(), {(102, 1)})) == []
    assert [found.at for found in same_as_result(ours, result(), set())] == ["texts[0]"]


def test_what_a_result_of_engine1_says_as_well() -> None:
    """What it says of the uploaded file is not in a caption file: `prepare` says it."""
    assert list(same_as_result(OURS, result(), set())) == []
    assert len(list(same_as_result(OURS, result(recitation_percent=50.3), set()))) == 1
    assert len(list(same_as_result(OURS, result(review_reasons=[]), set()))) == 2  # needed, and why
    assert len(list(same_as_result(OURS, result(surahs=[]), set()))) == 1
    for name, other in (("en", "two"), ("ar", "قَالَ"), ("repeat", 0)):
        found = result()
        found["segments"][1][name] = other
        assert len(list(same_as_result(OURS, found, set()))) == 1, name
