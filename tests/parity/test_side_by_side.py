"""The comparison of single parts, with the package's own functions in the place of engine1-fork's: that it compares
what it says, that a rule which goes wrong is reported, and that the made-up words give every rule something to do."""

import json
import unicodedata
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from projectq_engine.listening.decoding.labels import place_phrases, place_verses, place_words
from projectq_engine.listening.decoding.prior import likely_verses
from projectq_engine.listening.decoding.search import Said, Stretch
from projectq_engine.listening.decoding.stretches import passages
from projectq_engine.listening.decoding.times import not_held_too_long, outside_pauses
from projectq_engine.listening.sound.flow import Flow
from projectq_engine.listening.sound.measured import Measured
from projectq_engine.listening.words import GAPS, LEAPS, SEARCH, UNITS, Passage, Word
from projectq_engine.quran import Quran

from tests.parity import side_by_side
from tests.parity.frozen import Round, StoodIn, Theirs
from tests.parity.kept import NotKept
from tests.parity.made_up import MadeUp
from tests.parity.quran import TEXT
from tests.parity.side_by_side import LEFT, Beside, Tally, words

ALL = {
    "the times of words",
    "the places of verses",
    "the places of words",
    "the places of phrases",
    "the likely surah",
    "the passages",
}


@pytest.fixture(scope="module")
def models(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The whole text, because only it has all its twins, spelled without marks."""
    folder = tmp_path_factory.mktemp("models")
    (folder / "main").mkdir()
    (folder / "quran.txt").symlink_to(TEXT)
    quran = Quran(TEXT)
    spelling = {f"{s}:{a}": [_letters(quran.words[n]) for n in quran.numbers((s, a))] for s, a in quran.verses}
    signs = sorted({c for spelled in spelling.values() for word in spelled for c in word})
    symbols = {sign: number for number, sign in enumerate(["<pad>", "<s>", "</s>", "<unk>", "|", *signs])}
    (folder / "main/vocab.json").write_text(json.dumps(symbols), encoding="utf-8")
    (folder / "spelling.json").write_text(json.dumps(spelling), encoding="utf-8")
    return folder


def _letters(word: str) -> str:
    return "".join(c for c in word.replace("ٱ", "ا") if unicodedata.category(c) == "Lo" and "ء" <= c <= "ي")


@pytest.fixture
def beside(models: Path, monkeypatch: pytest.MonkeyPatch) -> Beside:
    monkeypatch.setattr(side_by_side, "Frozen", lambda tree: None)
    b = Beside(models, models, seed=1)
    b.frozen = _mirrored(b)
    return b


def _mirrored(b: Beside) -> Any:
    """engine1-fork's modules, as far as `words` calls them, made of the package's functions."""

    def of(theirs: Theirs) -> list[Word]:
        return [Word(w["g"], w["start"], w["end"]) for w in theirs]

    def dicts(ours: list[Word]) -> Theirs:
        return [{"g": w.number, "start": w.start, "end": w.end} for w in ours]

    def in_place(rule: Callable[[list[Word]], None]) -> Callable[[Theirs], None]:
        def changed(theirs: Theirs) -> None:
            ours = of(theirs)
            rule(ours)
            for word, new in zip(theirs, ours, strict=True):
                word["g"] = new.number

        return changed

    def clean2(stretches: list[Any], flow: Flow) -> list[Any]:
        ours = [Stretch([Said(w["g"], w["f0"], w["f1"]) for w in s["words"]], s["f0"], s["f1"]) for s in stretches]
        return [[(w.number, w.start, w.end) for w in p.words] for p in passages(ours, flow, b.quran)]

    quran, writing = b.quran, b.writing
    return SimpleNamespace(
        qtext=SimpleNamespace(WORDS=quran.places),
        voiceflow=SimpleNamespace(VoiceFlow=lambda level, _: Flow(Measured(level, level, level))),
        twins=SimpleNamespace(relabel=in_place(lambda ours: place_verses(ours, quran))),
        repair=SimpleNamespace(
            clamp_pauses=lambda theirs, flow: dicts(outside_pauses(of(theirs), flow, quran)),
            cap_holds=lambda theirs: dicts(not_held_too_long(of(theirs), quran, writing)),
            relabel_orphans=in_place(lambda ours: place_words(ours, quran, writing)),
            relabel_chains=in_place(lambda ours: place_phrases(ours, quran, writing)),
        ),
        analysis2=SimpleNamespace(
            clean2=clean2,
            surah_prior_verses=lambda an, seconds: (
                likely_verses([Passage(of(span["words"])) for span in an["spans"]], seconds, quran) or None
            ),
        ),
    )


def test_the_same_rules_agree_and_each_had_something_to_do(beside: Beside) -> None:
    for _ in range(300):
        words(beside)
    tally = beside.tally
    assert set(tally.tried) == ALL and set(tally.tried.values()) == {300} and not tally.differ
    assert set(tally.changed) == ALL and min(tally.changed.values()) >= 5, tally.changed
    assert tally.answer() == 0


@pytest.mark.parametrize(
    ("module", "rule", "reported"),
    [
        ("twins", "relabel", "the places of verses"),
        ("repair", "relabel_orphans", "the places of words"),
        ("repair", "relabel_chains", "the places of phrases"),
        ("repair", "cap_holds", "the times of words"),
    ],
)
def test_a_rule_that_does_nothing_on_one_side_is_reported(
    beside: Beside, capsys: pytest.CaptureFixture[str], module: str, rule: str, reported: str
) -> None:
    setattr(getattr(beside.frozen, module), rule, lambda theirs: theirs)
    for _ in range(100):
        words(beside)
    assert beside.tally.differ[reported] and beside.tally.answer() == 1
    assert f"{reported} DIFFERS" in capsys.readouterr().out


def test_a_part_that_never_did_anything_is_no_pass() -> None:
    tally = Tally()
    assert tally.answer() == 1, "nothing was tried"
    tally.hold("a", [1], [1], [0])
    assert tally.answer() == 0
    tally.hold("b", [1], [1], [1])
    assert tally.answer() == 3
    tally.hold("b", [1], [2], [1])
    assert tally.answer() == 1


def test_each_pass_gets_the_words_that_the_one_before_left_in_engine1_fork(
    beside: Beside, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """So the second pass here is not called wrong because the first one is. And an answer that nobody kept is no
    difference, on whichever side it is missing."""

    def with_leaps(words: list[Word], _: Any) -> list[Word]:
        return [*words, Word(7, 5, 6, LEAPS)]

    def with_gaps(words: list[Word], _: Any) -> list[Word]:
        assert [(word.number, word.by) for word in words] == [(1, SEARCH), (8, LEAPS)]
        return [*words, Word(9, 7, 8, GAPS)]

    def with_read(words: list[Word], _: Any) -> list[Word]:
        raise NotKept("4-5 s")

    def noted(*_: Any) -> Theirs:
        stood_in.failed.append(NotKept("5-6 s"))
        return []

    monkeypatch.setattr(side_by_side, "FIRST", [with_leaps, with_gaps])
    monkeypatch.setattr(side_by_side, "LAST", [with_read])
    monkeypatch.setattr(side_by_side, "END", [])
    monkeypatch.setattr(side_by_side, "STEPS", {"with_leaps": "D", "with_gaps": "B", "with_read": "W"})
    theirs = {
        "D": lambda r, an, lp, words, k: [*words, {"g": 8, "start": 5, "end": 6, "src": "D"}],
        "B": lambda r, an, lp, words, k: [*words, {"g": 9, "start": 7, "end": 8, "src": "B"}],
        "W": noted,
    }
    monkeypatch.setattr(side_by_side, "THEIR_PASSES", theirs)
    stood_in, nothing = StoodIn(), np.zeros((1, 1), np.float32)
    first = Round("key", {"lpq": nothing}, [{"g": 1, "start": 0, "end": 1}])
    side_by_side._through_each_pass(beside, first, stood_in, SimpleNamespace(), "a recording")  # type: ignore[arg-type]
    tally = beside.tally
    assert (tally.tried, tally.differ, tally.not_tried) == ({"D": 1, "B": 1, LEFT: 2}, {"D": 1}, {"W": 1})
    assert "W is not compared: a recording: 5-6 s" in capsys.readouterr().out and not stood_in.failed


@pytest.mark.parametrize("copies", [True, False])
def test_what_a_pass_leaves_for_a_later_one_is_compared_too(
    beside: Beside, monkeypatch: pytest.MonkeyPatch, copies: bool
) -> None:
    """The words and their times are the same. But when the word that took the time goes, another half gets it back."""

    def split(words: list[Word], _: Any) -> list[Word]:
        long = words[0]
        half = replace(long, start=3, by=UNITS) if copies else Word(long.number, 3, long.end, UNITS)
        long.end = 2
        return [long, half, *words[1:]]

    def their_split(r: Any, an: Any, lp: Any, words: Theirs, k: str) -> Theirs:
        return [words[0] | {"end": 2}, words[0] | {"start": 3, "src": "U"}, *words[1:]]

    monkeypatch.setattr(side_by_side, "FIRST", [split])
    monkeypatch.setattr(side_by_side, "LAST", [])
    monkeypatch.setattr(side_by_side, "END", [])
    monkeypatch.setattr(side_by_side, "STEPS", {"split": "S"})
    monkeypatch.setattr(side_by_side, "THEIR_PASSES", {"S": their_split})
    gave = {"tag": 1, "side": "tail", "old": (0, 5), "new": (0, 4)}
    words = [{"g": 1, "start": 0, "end": 4, "u_rec": [gave]}, {"g": 2, "start": 4, "end": 5, "src": "U", "u_tag": 1}]
    first = Round("key", {"lpq": np.zeros((1, 1), np.float32)}, words)
    side_by_side._through_each_pass(beside, first, StoodIn(), SimpleNamespace(), "a recording")  # type: ignore[arg-type]
    assert beside.tally.differ == ({} if copies else {LEFT: 1}) and beside.tally.changed[LEFT] == 1


def test_a_made_up_reader_writes_what_is_said_there_and_always_the_same(beside: Beside) -> None:
    said = [(number, float(number), number + 0.9) for number in range(40)]
    texts = [(reader(10, 20, "a"), reader(10, 20, "a")) for reader in (beside.made_up.reader(said) for _ in range(40))]
    assert all(one == again for one, again in texts) and len({one for one, _ in texts}) > 5
    exactly = " ".join("".join(beside.writing.signs[s] for s in beside.writing.letters(n)) for n in range(10, 20))
    assert exactly in {one for one, _ in texts}


def test_the_same_seed_makes_up_the_same(beside: Beside) -> None:
    def made(seed: int) -> Any:
        made_up = MadeUp(beside.quran, beside.writing, seed)
        said = [made_up.recitation() for _ in range(5)]
        return said, [made_up.misheard(words, 0.5) for words in said], made_up.loudness(9).tolist()

    assert made(1) == made(1) != made(2)


def test_misheard_words_are_words_and_have_their_times(beside: Beside) -> None:
    for _ in range(200):
        said = beside.made_up.recitation()
        for number, start, end in [*said, *beside.made_up.misheard(said, 0.8)]:
            assert 0 <= number < len(beside.quran.words) and 0 <= start < end
        assert beside.made_up.misheard(said, 0)[0][0] == said[0][0]


def test_what_a_worse_model_hears_is_worse(beside: Beside) -> None:
    clear = np.zeros((50, 4), np.float32)
    heard = [beside.made_up.dull(clear) for _ in range(20)]
    assert {numbers.dtype for numbers in heard} == {np.dtype(np.float32)}
    assert any(numbers is clear for numbers in heard) and any(numbers.mean() < -0.5 for numbers in heard)
