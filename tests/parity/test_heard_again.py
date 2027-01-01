"""The models that write words, asked again: with made-up ones, whose text says which samples they got."""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from projectq_engine.listening.models.loaded import Loaded
from projectq_engine.listening.sound import RATE

from tests.parity import run_package
from tests.parity.heard_again import Again, Listener
from tests.parity.kept import NotKept
from tests.parity.side_by_side import Tally

SOUND = np.repeat(np.arange(4, dtype=np.float32), RATE)
"""Its value says which second it is."""


def reads(sound: Any, ways: int = 0) -> str:
    return f"{sound[0]:.0f} {len(sound) / RATE:.1f} {ways}"


def _model(**says: Any) -> Any:
    return SimpleNamespace(**says)


@pytest.fixture
def results(tmp_path: Path) -> Path:
    results, work = tmp_path / "results", tmp_path / "tree/work"
    (results / "a").mkdir(parents=True)
    (results / "a/result.json").write_text(json.dumps({"about": {"key": "key"}}))
    np.save(results / "a/logprobs-main.npy", np.zeros((200, 3), np.float32))
    for kind, texts in (
        ("whisper_regions", {"1.00-2.50": "1 1.5 5", "1.00-2.50:full": "1 1.5 5 whole", "2.00-3.00": "other words"}),
        ("whisper_scores", {"1.00-3.00|before|a": 1.0, "1.00-3.00|before|b": 2.0, "R1.00-3.00||a": 2.5}),
        ("whisper_u1", {"1.30-2.70": "1 2.0 1", "fc:1.30-2.70": "1 2.0 0"}),
    ):
        (work / kind).mkdir(parents=True)
        (work / kind / "key.json").write_text(json.dumps(texts))
    return results


def test_a_text_that_is_another_one_now_is_reported_and_the_kept_one_goes_on(
    results: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tally, model = Tally(), _model(read=reads)
    asked = Again(results, "a", SOUND, model, model, lambda: model, tally)
    assert asked.read(1, 2.5, 5) == "1 1.5 5" and asked.read(1, 3, 1) == "1 2.0 1"
    assert asked.read_by_second(1, 3) == "1 2.0 0"
    assert tally.answer() == 0 and set(tally.tried.values()) == {1}
    assert asked.read(2, 3, 5) == "other words" and tally.answer() == 1
    said = capsys.readouterr().out
    assert "the reading model, 5 ways DIFFERS" in said and "a, 2.00 to 3.00 s" in said and "2 1.0 5" in said


def test_the_reading_model_is_asked_again_for_a_whole_text_and_as_a_judge(results: Path) -> None:
    def likely(sound: Any, texts: list[str], after: str) -> list[float]:
        return [sound[0] + n + len(after) for n in range(len(texts))]

    tally = Tally()
    model = _model(read=reads, read_whole=lambda *part: (reads(*part), f"{reads(*part)} whole"), likely=likely)
    asked = Again(results, "a", SOUND, model, model, lambda: model, tally)
    assert asked.read_whole(1, 2.5, 5) == ("1 1.5 5", "1 1.5 5 whole")
    assert not tally.differ and set(tally.tried) == {"the reading model, 5 ways", "the reading model, as a whole"}
    assert asked.likely(1, 3, ["a", "b"], "before") == [1, 2] and tally.differ == {"the reading model, as a judge": 1}
    assert asked.likely(1, 3, ["a"], "", backwards=True) == [2.5] and tally.tried["the reading model, as a judge"] == 2


def test_the_third_model_must_give_the_same_numbers(results: Path) -> None:
    def hear(sound: Any) -> Any:
        return np.array([[sound[0], len(sound) / RATE]], np.float32)

    (results.parent / "tree/work/ear3").mkdir()
    for name, kept in (("1.0_4.0", [[1, 3]]), ("0.0_3.5", [[0, 9]])):
        np.save(results.parent / f"tree/work/ear3/key_2422_{name}.npy", np.array(kept, np.float16))
    tally, model = Tally(), _model(hear=hear)
    asked = Again(results, "a", SOUND, model, model, lambda: model, tally)
    numbers, since = asked.third(2.0, 3.0)
    assert numbers.tolist() == [[1, 3]] and since == 1 and not tally.differ
    numbers, _ = asked.third(0.5, 2.5)
    assert numbers.tolist() == [[0, 9]] and tally.differ == {"the third model": 1}
    with pytest.raises(NotKept, match="third model about 0.00-2.00 s"):
        asked.third(0.5, 1)


def test_the_reference_may_have_rounded_its_seconds_otherwise(results: Path) -> None:
    """Two real cases: numpy made 50.4 of 50.45, and 25.0 of 24.95. Python makes 50.5 and 24.9."""
    (results.parent / "tree/work/ear3").mkdir()
    for name in ("50.4_55.5", "18.4_25.0", "1.4_4.0"):
        np.save(results.parent / f"tree/work/ear3/key_2422_{name}.npy", np.array([[7]], np.float16))
    heard: list[int] = []

    def hear(sound: Any) -> Any:
        heard.append(len(sound))
        return np.array([[7]], np.float32)

    model = _model(hear=hear)
    asked = Again(results, "a", SOUND, model, model, lambda: model, tally := Tally())
    assert asked.of_third(51.45, 54.5)[1] == (50.4, 55.5) and asked.of_third(19.4, 23.95)[1] == (18.4, 25.0)
    with pytest.raises(NotKept, match="third model about 50.55-55.50 s"):
        asked.of_third(51.55, 54.5)
    assert asked.third(2.45, 3.0)[1] == 1.4
    assert heard == [round(2.6 * RATE)] and not tally.differ, "the model is asked about the seconds of the reference"


def test_what_was_not_kept_is_counted_and_answered_by_the_model(results: Path) -> None:
    tally, model = Tally(), _model(read=reads)
    asked = Again(results, "a", SOUND, model, model, lambda: model, tally)
    assert asked.read_by_second(0, 1) == "0 1.0 0"
    assert tally.not_tried == {"the second model": 1} and not tally.tried


def test_the_whole_way_asks_them(results: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class Way:
        """In the place of `listen`."""

        writing = SimpleNamespace(symbols={})

        def __init__(self, *_: Any) -> None: ...

        def listen(self, sound: Any, asked: Any, *_: Any) -> Any:
            asked.main(lambda part: None)
            asked.read(1, 2.5, 5)
            return SimpleNamespace(notes=[])

    monkeypatch.setattr(run_package, "Listener", Way)
    for name in ("reading", "second", "third"):
        monkeypatch.setattr(Loaded, name, SimpleNamespace(read=reads))
    listener = Listener(results, results)
    listener.listen("a", SOUND)
    assert listener.tally.tried == {"the reading model, 5 ways": 1} and not listener.tally.differ
