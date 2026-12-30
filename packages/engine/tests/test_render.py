"""`render`, from a Recognition to captions, in a made-up translation: for each word of a verse it has one word, its
name. So a caption's text says by itself whether it is the right one. How a real translation is divided is in
test_dividing.py, and that it is divided as engine1-fork does in tests/parity/captions.py."""

import copy
import hashlib
import json
import shutil
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from made_source import make
from projectq_contracts.captions import Captions
from projectq_contracts.recognition import Note, Recognition
from projectq_engine import EngineError, Source, Sources, render
from projectq_engine.rendering.sources import letters

from tests.parity.quran import TEXT
from tests.parity.sums import write_sums

EDITION = {"edition": "tanzil uthmani 1.1", "checksum": hashlib.sha256(TEXT.read_bytes()).hexdigest()[:12]}


@pytest.fixture(scope="module")
def folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    made = tmp_path_factory.mktemp("sources")
    make(made)
    return made


@pytest.fixture(scope="module")
def names(folder: Path) -> Source:
    return Sources(folder)["names"]


def heard(*captions: str | dict[str, Any], **more: Any) -> Recognition:
    """captions: the words of each, such as "112:1:1-4 112:2:1". A word takes 100 ms, and a caption 100 ms more."""
    words: list[dict[str, Any]] = []
    cuts = []
    time = 0
    for caption in captions:
        said = {"words": caption} if isinstance(caption, str) else dict(caption)
        cut = {"first": len(words), "start": time}
        for run in said.pop("words").split():
            verse, _, numbers = run.rpartition(":")
            first, _, last = numbers.partition("-")
            for number in range(int(first), int(last or first) + 1):
                words.append({"ref": f"{verse}:{number}", "start": time, "end": time + 100})
                time += 100
        time += 100
        cuts.append(cut | {"last": len(words) - 1, "end": time} | said)
    made = {"format": 1, "text": EDITION, "made_by": {"engine": "0", "build": "b", "models": "m", "mode": "cpu"}}
    made |= {"duration": time, "sound": time, "unexplained": 0, "words": words, "captions": cuts, "notes": []}
    return Recognition.model_validate(made | more)


def texts(captions: Captions) -> list[str]:
    return [caption.text for caption in captions.captions]


def test_a_caption_has_the_words_that_were_recited(names: Source) -> None:
    made = render(heard("2:2:1-4", "2:2:5-7"), names)
    first, second = made.captions
    assert [(v.surah, v.ayah, v.words) for v in first.verses or []] == [(2, 2, [1, 4])]
    assert (first.arabic, first.text) == ("ذَٰلِكَ ٱلْكِتَـٰبُ لَا رَيْبَۛ", "2:2:1 2:2:2 2:2:3 2:2:4")
    assert (first.start, first.end, first.words) == (0, 500, [[0, 100], [100, 200], [200, 300], [300, 400]])
    assert (second.start, second.end, second.text) == (500, 900, "2:2:5 2:2:6 2:2:7")
    assert (first.formula, first.uncertain, first.quoted, first.repeated) == (None, None, None, None)
    assert made.arabic_credit == "Quran text: Tanzil Project, tanzil.net"
    assert (made.source.id, made.source.credit, made.duration) == ("names", "By nobody.", 900)


def test_a_verse_is_shown_to_its_end(names: Source) -> None:
    """engine1-fork showed "The mutual rivalry for piling" for all of 102:1."""
    assert texts(render(heard("102:1:1-2"), names)) == ["102:1:1 102:1:2"]
    assert texts(render(heard("102:1:1", "102:1:2"), names)) == ["102:1:1", "102:1:2"]


def test_a_formula_has_a_text_of_its_own(names: Source) -> None:
    made = render(heard("istiadha:1-5", "basmala:1-4", "112:1:1-4", "basmala:1-3"), names)
    assert texts(made) == ["I seek refuge", "In the name", "112:1:1 112:1:2 112:1:3 112:1:4", "In the name"]
    assert [caption.formula for caption in made.captions] == ["istiadha", "basmala", None, "basmala"]
    assert made.captions[0].arabic == "أَعُوذُ بِٱللَّهِ مِنَ ٱلشَّيْطَـٰنِ ٱلرَّجِيمِ"
    assert made.captions[3].arabic == made.captions[1].arabic  # it is shown whole
    assert made.captions[1].verses is None and made.captions[1].repeated is None
    assert [(s.surah, s.name, s.ayahs) for s in made.surahs] == [(112, "Surah 112", [1, 1])]


def test_a_caption_that_goes_on_into_the_next_verse(names: Source) -> None:
    (one,) = render(heard("112:1:3-4 112:2:1-2"), names).captions
    assert [(v.surah, v.ayah, v.words) for v in one.verses or []] == [(112, 1, [3, 4]), (112, 2, [1, 2])]
    assert one.text == "112:1:3 112:1:4 112:2:1 112:2:2"


def test_a_word_left_out_inside_a_caption(names: Source) -> None:
    (one,) = render(heard("112:1:1-2 112:1:4"), names).captions
    assert [v.words for v in one.verses or []] == [[1, 2], [4, 4]]
    assert one.text == "112:1:1 112:1:2 112:1:4"


def test_what_was_shown_before_is_repeated(names: Source) -> None:
    made = render(heard("112:1:1-3", "112:1:2-4", "112:1:4", "112:2:1-2", "112:1:1"), names)
    assert [caption.repeated for caption in made.captions] == [None, True, True, None, True]


def test_the_doubts_of_a_recognition_reach_the_reader(names: Source) -> None:
    made = render(heard({"words": "112:1:1-2", "doubt": ["weak_sound"]}, {"words": "112:1:3-4", "quoted": True}), names)
    assert [(c.uncertain, c.quoted) for c in made.captions] == [(True, None), (None, True)]
    assert (made.review.needed, made.review.reasons) == (True, ["low_confidence"])


def test_which_notes_ask_for_a_review(names: Source) -> None:
    """Each of them alone. One that is lost here is a caption that nobody looks at."""
    for code in (
        *("mostly_unexplained", "no_recitation_found", "sound_not_captioned", "third_ear_skipped_low_memory"),
        *("verse_open_end", "verse_open_start", "words_inferred", "words_missing", "correction_failed"),
    ):
        asked = render(heard("112:1:1-4").model_copy(update={"notes": [Note(code=code)]}), names).review
        assert (asked.needed, asked.reasons) == (True, [code])


def test_only_some_notes_ask_for_a_review(names: Source) -> None:
    notes = [{"code": code} for code in ("words_missing", "quoted_in_speech", "mostly_unexplained", "words_missing")]
    asked = render(heard("112:1:1-4", notes=notes), names).review
    assert (asked.needed, asked.reasons) == (True, ["mostly_unexplained", "words_missing"])
    quiet = render(heard("112:1:1-4", notes=[{"code": "words_skipped"}]), names).review
    assert (quiet.needed, quiet.reasons) == (False, [])


def test_what_part_is_recitation_and_which_ayahs(names: Source) -> None:
    made = render(heard("112:3:1-4", "2:255:1-2", "112:1:1-4", duration=4000), names)
    assert made.recitation_percent == 32.5  # 1300 of 4000 ms
    assert [(s.surah, s.ayahs) for s in made.surahs] == [(112, [1, 3]), (2, [255, 255])]


def test_captions_never_make_more_than_the_whole(names: Source) -> None:
    """Two that overlap, as in 8 of 14,218 real ones."""
    one = {"words": "112:1:1-4", "end": 1000}
    made = render(heard(one, {"words": "112:2:1-2", "start": 200, "end": 1000}, duration=1000), names)
    assert made.recitation_percent == 100.0


@pytest.mark.parametrize("duration", [0, 5000])
def test_nothing_recited(names: Source, duration: int) -> None:
    made = render(heard(duration=duration), names)
    assert (made.captions, made.surahs, made.recitation_percent, made.duration) == ([], [], 0.0, duration)


def test_a_recognition_of_another_text_is_refused(names: Source) -> None:
    """Its word numbers may be those of other words."""
    with pytest.raises(EngineError, match="another text") as refused:
        render(heard("112:1:1", text=EDITION | {"checksum": "0" * 12}), names)
    assert (refused.value.code, refused.value.retryable) == ("render_failed", False)


def test_a_word_that_the_quran_has_not_is_refused(names: Source) -> None:
    with pytest.raises(EngineError, match="no word '19:99:1'") as refused:
        render(heard("19:99:1"), names)
    assert (refused.value.code, refused.value.retryable) == ("render_failed", False)


def test_a_source_that_is_not_there(folder: Path) -> None:
    """Another machine may have it: this one's folder is older, perhaps."""
    sources = Sources(folder)
    assert sources.ids == ["names"]
    for name in ("nobody", "../sources", ""):
        with pytest.raises(EngineError, match="there is no Source") as refused:
            sources[name]
        assert (refused.value.code, refused.value.retryable) == ("internal", True)
    assert sources["names"] is sources["names"]


def test_no_memory_is_worth_another_try(names: Source, monkeypatch: pytest.MonkeyPatch) -> None:
    def full(*_: Any) -> None:
        raise MemoryError

    monkeypatch.setattr("projectq_engine.rendering.captions.caption_texts", full)
    with pytest.raises(EngineError) as failed:
        render(heard("112:1:1"), names)
    assert (failed.value.code, failed.value.retryable) == ("internal", True)


def test_a_damaged_folder_is_noticed(folder: Path, tmp_path: Path) -> None:
    copy = tmp_path / "copy"
    shutil.copytree(folder, copy)
    assert Sources(copy).name == Sources(folder).name
    text = (copy / "names/verses.json").read_text()
    (copy / "names/verses.json").write_text(text.replace("112:1:1", "112:1:9"))
    with pytest.raises(ValueError, match="names/verses.json"):
        Sources(copy)


def test_numbers_that_are_not_those_of_the_text(folder: Path, tmp_path: Path) -> None:
    """Every number after would be that of another word."""
    copy = tmp_path / "copy"
    shutil.copytree(folder, copy)
    verses = json.loads((copy / "names/verses.json").read_text())
    verses[7] += " more"
    (copy / "names/verses.json").write_text(json.dumps(verses))
    write_sums(copy, "sources.json")
    with pytest.raises(ValueError, match="not those of its text"):
        Sources(copy)
    shutil.copyfile(folder / "names/verses.json", copy / "names/verses.json")
    with np.load(copy / "names/numbers.npz") as numbers:
        short = {name: values[:-1] if name == "ends" else values for name, values in numbers.items()}
    np.savez(copy / "names/numbers.npz", allow_pickle=False, **short)
    write_sums(copy, "sources.json")
    with pytest.raises(ValueError, match="not those of its text"):
        Sources(copy)


def test_each_number_comes_from_its_own_table(names: Source, folder: Path, tmp_path: Path) -> None:
    """In the made-up Source one token goes with each word, so both are counted alike."""
    own, quran, chance = tmp_path / "names", names.shared.quran, np.random.default_rng(1)
    shutil.copytree(folder / "names", own)
    cells = {name: chance.random(sum(n * n for n in quran.length.values())) for name in ("explained", "through")}
    for name, values in cells.items():
        np.save(own / f"{name}.npy", values)
    of_words = ("key", "strength", "joins", "object_of", "grammar", "leads", "ends", "word_leads", "meanings")
    small = {name: chance.integers(0, 2 if name in ("joins", "grammar") else 9, quran.count) for name in of_words}
    small["meaning"] = chance.integers(0, 999, small["meanings"].sum())
    np.savez(own / "numbers.npz", allow_pickle=False, **small)
    verse = (2, 255)
    words, length = quran.numbers(verse), quran.length[verse]
    texts, about = (json.loads((own / f"{name}.json").read_text()) for name in ("verses", "about"))
    texts[quran.verses.index(verse)] = "[((Mercy, ko) THE " + "glory " * (length - 3)
    (own / "verses.json").write_text(json.dumps(texts))
    about |= {"brackets": ["(", ")"]}
    about["words"] |= {"cannot_start": ["ko"], "light": ["the"]}
    (own / "about.json").write_text(json.dumps(about))
    shared = copy.copy(names.shared)
    shared.inner = chance.integers(0, 99, quran.count).tolist()
    shared.often = chance.integers(0, 2, quran.count).astype(bool).tolist()
    source = Source(own, shared)
    before = sum(quran.length[other] ** 2 for other in quran.verses[: quran.verses.index(verse)])
    known = source.known(verse)
    for name, values in cells.items():
        assert getattr(known, name) == values[before : before + length**2].reshape(length, length).tolist(), name
    for name in of_words[:-1]:
        meant = small[name][words.start : words.stop].tolist()
        assert getattr(known, name) == ([*meant, 0] if name == "strength" else meant), name  # none is bound at the end
    first = small["meanings"][: words.start].sum()
    assert [len(keys) for keys in known.meaning] == small["meanings"][words.start : words.stop].tolist()
    assert sum(known.meaning, []) == small["meaning"][first : first + sum(map(len, known.meaning))].tolist()
    assert (known.inner, known.often) == (
        shared.inner[words.start : words.stop],
        shared.often[words.start : words.stop],
    )
    others = length - 3
    assert known.letters == ["mercy", "ko", "the", *["glory"] * others]
    assert known.attaches == [False, True, False, *[False] * others]
    assert known.light == [False, False, True, *[False] * others]
    assert known.depth == [0, 2, 1, 1, *[1] * others]


@pytest.mark.parametrize(
    ("token", "word"),
    [
        ("(Mercy,", "mercy"),
        ("Don\u2019t", "don't"),
        ("2:255", "2255"),
        ("\u2014", ""),
        ("\u0939\u0942\u0901\u0964", "\u0939\u0942\u0901"),  # Hindi: the marks are part of the word
        ("\u0643\u062a\u0627\u0628\u064a", "\u06a9\u062a\u0627\u0628\u06cc"),  # Arabic kaf and ya in a Persian word
        ("\ufedb\ufe98\ufe8e\ufe8f", "\u06a9\u062a\u0627\u0628"),  # a typesetter's shapes
        ("\u0640\u0627", "\u0627"),  # a letter drawn long
    ],
)
def test_what_a_word_is_known_by(token: str, word: str) -> None:
    assert letters(token) == word


def test_a_word_is_known_well_enough_when_the_quran_has_it_three_times(names: Source) -> None:
    skeletons, often = names.shared.quran.skeletons, names.shared.often
    times = Counter(skeletons[: names.shared.quran.count])
    for count, enough in ((1, False), (2, False), (3, True), (9, True)):
        word = next(word for word, known in times.items() if known == count)
        assert often[skeletons.index(word)] is enough
