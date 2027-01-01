"""How the reading model is asked, with one in its place that writes what it is told to. What the real one writes is for
tests/parity/heard_again.py."""

import weakref
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
import torch
from projectq_engine.listening.models.reading import ReadingModel
from projectq_engine.listening.sound import RATE, Samples
from projectq_engine.listening.sound.quiet import quiet_place

FULL = 220
"""Tokens with which it stops."""


class Whisper:
    """Writes in each window of 30 s how many seconds it hears, or what `texts` has for so many seconds."""

    def __init__(self, folder: str, **options: Any) -> None:
        self.reckons = options["device"], options["compute_type"]
        self.asked: list[int] = []
        self.encoded: list[int] = []
        self.texts: dict[int, list[tuple[int, str, int]]] = {}
        """For so many seconds of sound: when the window of a text begins, the text, and how many tokens it has."""
        self.hf_tokenizer, self.input_stride = None, 2
        self.model = SimpleNamespace(is_multilingual=True, align=self._align)
        self.feature_extractor = _Features()
        self.aligned: list[tuple[list[int], list[int], int]] = []

    def transcribe(self, sound: Samples, **how: Any) -> tuple[Any, None]:
        # Of every call, also for the pieces: with another temperature the library draws some texts at random.
        assert how == {"language": "ar", "beam_size": 5, "condition_on_previous_text": False, "temperature": 0}
        seconds = round(len(sound) / RATE)
        self.asked.append(seconds)
        texts = self.texts.get(seconds, [(0, str(seconds), 5)])
        return iter(SimpleNamespace(seek=at * 100, text=text, tokens=[0] * count) for at, text, count in texts), None

    def encode(self, features: Any) -> int:
        self.encoded.append(features.shape[-1])
        return len(self.encoded)

    def _align(self, encoded: int, start: list[int], texts: list[list[int]], frames: int, **_: Any) -> list[Any]:
        """A token is as likely as its number says: 50 is half certain."""
        self.aligned.append((start, texts[0], frames))
        return [SimpleNamespace(text_token_probs=[token / 100 for token in texts[0]] + [1.0])]


class _Features:
    nb_max_frames = 3000

    def __call__(self, sound: Samples) -> Any:
        return np.zeros((80, len(sound) // 160))


class Tokens:
    """A letter is a token, whose number is its place in the alphabet."""

    sot_sequence, no_timestamps = [7, 8], 9

    def __init__(self, own: Any, several: bool, task: str, language: str) -> None:
        assert (several, task, language) == (True, "transcribe", "ar")

    def encode(self, text: str) -> list[int]:
        assert text.startswith(" ") and not text.startswith("  ")
        return [int(token) for token in text.split()]


@pytest.fixture
def reader(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[ReadingModel, Whisper]:
    made: list[Whisper] = []
    monkeypatch.setattr(
        "projectq_engine.listening.models.reading.WhisperModel",
        lambda *one, **options: made.append(Whisper(*one, **options)) or made[-1],  # type: ignore[func-returns-value]
    )
    monkeypatch.setattr("projectq_engine.listening.models.reading.Tokenizer", Tokens)
    (tmp_path / "tokenizer.json").write_text("{}")
    read = ReadingModel(tmp_path, torch.device("cpu"))
    ReadingModel(tmp_path, torch.device("cuda"))
    assert [whisper.reckons for whisper in made] == [("cpu", "int8"), ("cuda", "float32")]
    return read, made[0]


def sound(seconds: float, *quiet: float) -> Samples:
    """Noise, with 0.1 s at these seconds in which it is quieter."""
    noise = np.random.default_rng(1).normal(0, 0.1, round(seconds * RATE)).astype(np.float32)
    for at in quiet:
        noise[round((at - 0.1) * RATE) : round((at + 0.1) * RATE)] /= 100
    return noise


def test_without_its_tokens_it_does_not_start(tmp_path: Path) -> None:
    """Its library would fetch some from the network."""
    with pytest.raises(FileNotFoundError, match="tokenizer"):
        ReadingModel(tmp_path, torch.device("cpu"))


def test_what_it_writes_is_one_text(reader: tuple[ReadingModel, Whisper]) -> None:
    model, whisper = reader
    whisper.texts[40] = [(0, "a", 5), (30, "b", FULL)]
    assert model.read(sound(40), 5) == "a b" and whisper.asked == [40]


def test_a_window_in_which_it_stopped_is_read_again_in_pieces(reader: tuple[ReadingModel, Whisper]) -> None:
    model, whisper = reader
    whisper.texts[60] = [(0, "a", 100), (0, "b", FULL - 100), (30, "c", FULL - 1)]
    plain, whole = model.read_whole(sound(60, 7, 15, 23), 5)
    assert plain == "a b c" and whole == "7 8 8 7 c"
    assert whisper.asked == [60, 7, 8, 8, 7], "30 s are four pieces of 9 s at most"


@pytest.mark.parametrize(("seconds", "tokens", "again"), [(20, FULL, True), (20, FULL - 1, False), (5, FULL, False)])
def test_only_a_full_window_that_can_be_divided_is_read_again(
    reader: tuple[ReadingModel, Whisper], seconds: int, tokens: int, again: bool
) -> None:
    model, whisper = reader
    whisper.texts[seconds] = [(0, "a", tokens)]
    plain, whole = model.read_whole(sound(seconds), 5)
    assert plain == "a" and (whole != "a") is again and (len(whisper.asked) > 1) is again


def test_what_was_divided_three_times_is_not_divided_again(reader: tuple[ReadingModel, Whisper]) -> None:
    """Where it goes round in circles, it does so in the pieces too."""
    model, whisper = reader
    whisper.texts = {seconds: [(0, f"{seconds}", FULL)] for seconds in range(1, 40)}
    assert model.read_whole(sound(29), 5, cut=3) == ("29", "29") and whisper.asked == [29]
    assert model.read_whole(sound(29), 5, cut=2)[1] != "29"


def test_a_text_is_as_likely_as_its_own_tokens_together(reader: tuple[ReadingModel, Whisper]) -> None:
    model, whisper = reader
    likely = model.likely(sound(3), ["50 50", " 0 "], after="10 20")
    assert likely == pytest.approx([2 * np.log(0.5), np.log(1e-9)]), "what was said before it does not count"
    assert whisper.aligned[0] == ([7, 8, 9], [10, 20, 50, 50], 150)
    assert model.likely(sound(3), ["50"]) == pytest.approx([np.log(0.5)]) and whisper.aligned[-1][1] == [50]


def test_a_sound_is_encoded_once_as_long_as_it_is_asked_about(reader: tuple[ReadingModel, Whisper]) -> None:
    model, whisper = reader
    for seconds in (3, 3, 4, 3):
        model.likely(sound(seconds), ["50"])
    assert len(whisper.encoded) == 3


def test_a_recording_is_not_kept_for_the_part_of_it_that_was_asked_about(reader: tuple[ReadingModel, Whisper]) -> None:
    recording = sound(60)
    gone = weakref.ref(recording)
    reader[0].likely(recording[RATE : 3 * RATE], ["50"])
    del recording
    assert gone() is None


# Where a sound is cut


@pytest.mark.parametrize(
    ("quiet", "at", "within", "found"),
    [
        ([5.0], 6, 2, 5.0),
        ([4.5, 6.5], 6, 1, 6.5),
        ([3.0], 6, 2, None),  # too far away
        ([0.5], 0, 2, 0.5),
        ([9.5], 10, 2, 9.5),
    ],
)
def test_the_quietest_place_near_by(quiet: list[float], at: float, within: float, found: float | None) -> None:
    place = quiet_place(sound(10, *quiet), round(at * RATE), round(within * RATE)) / RATE
    if found is None:
        assert abs(place - at) <= within
    else:
        assert place == pytest.approx(found, abs=0.06)


def test_where_there_is_no_room_it_is_the_place_itself() -> None:
    assert quiet_place(sound(1), 8000, 900) == 8000
