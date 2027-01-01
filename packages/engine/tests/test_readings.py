"""What the passes ask the models about a recording, and which of them they ask."""

from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from projectq_engine.failure import EngineError
from projectq_engine.listening.decoding.heard import Tables
from projectq_engine.listening.models.together import Models
from projectq_engine.listening.passes.readings import Readings
from projectq_engine.listening.sound import RATE
from voices import Answers, Voice

from tests.parity.quran import letters


def test_each_model_gets_its_part_of_the_sound() -> None:
    asked: list[Any] = []

    def noted(name: str) -> Any:
        return lambda sound, *more: asked.append((name, float(sound[0]), len(sound) / RATE, *more))

    sound = np.repeat(np.arange(10, dtype=np.float32), RATE)  # its value says which second it is
    main = SimpleNamespace(hear=noted("main"))
    second = SimpleNamespace(hear=noted("second"), read=noted("second reads"))
    third, reading = SimpleNamespace(hear=noted("third")), SimpleNamespace(read=noted("reading"))
    models: Any = Models(sound, main, second, third, reading)  # type: ignore[arg-type]
    part_done: Any = object()
    models.main(part_done)
    models.of_copy(sound[RATE:])
    models.second()
    models.read(2, 4.5, 5)
    models.read_by_second(-0.3, 1)
    assert models.third(3.0, 4.5)[1] == 2 and asked.pop() == ("third", 2, 3.5)
    assert asked == [
        ("main", 0, 10, part_done),
        ("main", 1, 9),
        ("second", 0, 10, 500),
        ("reading", 2, 2.5, 5),
        ("second reads", 0, 1),
    ]


@pytest.mark.parametrize("backwards", [False, True])
def test_the_reading_model_judges_a_sound_backwards_too(backwards: bool) -> None:
    """As loud and as high, and no word is in it: what is likely there is likely by chance."""
    asked: list[Any] = []

    def likely(*given: Any) -> list[float]:
        asked.append(given)
        return [0.5]

    reading: Any = SimpleNamespace(likely=likely)
    sound = np.arange(3 * RATE, dtype=np.float32)
    models = Models(sound, reading, reading, reading, reading)
    assert models.likely(1, 2, ["a"], "before", backwards) == [0.5]
    ((heard, *texts),) = asked
    part = sound[RATE : 2 * RATE]
    assert np.array_equal(heard, part[::-1] if backwards else part) and texts == [["a"], "before"]


def test_a_model_that_fails_ends_the_attempt() -> None:
    """Its library says in words of its own that it got no memory, and the words without its answer would be others."""

    def fails(*_: Any) -> Any:
        raise RuntimeError("DefaultCPUAllocator: not enough memory")

    broken: Any = SimpleNamespace(hear=fails, read=fails, read_whole=fails, likely=fails)
    models = Models(np.zeros(RATE, np.float32), broken, broken, broken, broken)
    copy = np.zeros(9, np.float32)
    for ask in (
        lambda: models.main(lambda _: None),
        lambda: models.of_copy(copy),
        models.second,
        lambda: models.third(0, 1),
        lambda: models.read(0, 1, 5),
        lambda: models.read_whole(0, 1, 5),
        lambda: models.read_by_second(0, 1),
        lambda: models.likely(0, 1, ["a"]),
    ):
        with pytest.raises(EngineError, match="model failed: RuntimeError: DefaultCPUAllocator") as failed:
            ask()
        assert failed.value.retryable


def test_the_same_part_is_read_once(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12)
    asked = Answers(voice)
    readings = Readings(asked, [(0, voice.now)], tables.writing)
    for _ in range(2):
        readings.of_part(0, 2)
        readings.of_part(0.001, 2.004)  # the same to a hundredth of a second
        readings.of_unit((0, 3))
    assert asked.times == {"reading": 1, "reading by second": 1}


@pytest.mark.parametrize(
    ("length", "with_word", "reads", "by"),
    [
        (3, True, "", "second"),
        (3, False, "", "reading"),  # talk, or a prayer
        (9, True, "", "reading"),
        (3, True, "قل هو", "reading"),  # so few letters for 3 s: it left words out
    ],
)
def test_who_reads_a_unit(tables: Tables, length: float, with_word: bool, reads: str, by: str) -> None:
    voice = Voice(tables).verse(36, 12)
    asked = Answers(voice, reads=reads)
    Readings(asked, [(1, 1.5)] if with_word else [(1, 1.1)], tables.writing).of_unit((0, length))
    assert asked.times["reading"] == (by == "reading")


def test_doubted_words_must_be_written_beside_what_the_others_explain(tables: Tables) -> None:
    """112:1 has `huwa` and `ahad`; one that is said beside a doubted word does not speak for it."""
    words = tables.quran.numbers((112, 1))
    texts = {n: letters(tables.quran.words[n]) for n in words}
    whole = " ".join(texts.values())
    without_last = " ".join(texts[n] for n in words[:-1])
    voice = Voice(tables).verse(112, 1)
    for text, written in ((whole, True), (without_last, False)):
        asked = Answers(voice, reads=text)
        assert Readings(asked, [], tables.writing).are_written(words, [len(words) - 1], 0, 1) is written
        assert asked.times["reading"] == written, "one model that does not write it is enough"
