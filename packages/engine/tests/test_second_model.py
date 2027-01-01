"""How the second model is asked, with one in its place that writes down when it heard what. That the real one gives
engine1-fork's numbers was compared once (docs/engine.md)."""

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from projectq_engine.listening.models.second import SecondModel
from projectq_engine.listening.sound import RATE, Samples

OWN = [" ", "ا", "ب", "ة", "ّ"]
SYMBOLS = {"<pad>": 0, "<s>": 1, "|": 2, "ب": 3, "آ": 4, "ا": 5, "ز": 6}


class Session:
    """Gives in each row the loudness of the sound there as the likelihood of ب, and an ا in the first and in the last
    second of what it hears."""

    def __init__(self, model: str, options: Any, providers: list[str]) -> None:
        assert model.endswith("model.onnx") and providers == ["CPUExecutionProvider"]
        assert options.intra_op_num_threads == 1

    def run(self, _: None, given: dict[str, Any]) -> list[Any]:
        features = given["features"]
        assert given["lengths"].tolist() == [features.shape[2]]
        rows = np.zeros((1, features.shape[2] // 4, len(OWN) + 1), np.float32)
        rows[0, :, 2] = features[0, 0, : 4 * rows.shape[1] : 4]
        rows[0, :, -1] = -1
        rows[0, :25, 1] = rows[0, -25:, 1] = 1
        return [rows]


@pytest.fixture
def model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SecondModel:
    monkeypatch.setattr("onnxruntime.InferenceSession", Session)
    np.full((80, 257), 1 / 257, np.float32).tofile(tmp_path / "bands.bin")
    (tmp_path / "vocab.json").write_text(json.dumps(OWN), encoding="utf-8")
    return SecondModel(tmp_path, SYMBOLS)


def click(seconds: float, at: float) -> Samples:
    sound = np.random.default_rng(1).normal(0, 1e-3, round(seconds * RATE)).astype(np.float32)
    sound[round(at * RATE) : round((at + 0.1) * RATE)] *= 1000
    return sound


@pytest.mark.parametrize(
    ("seconds", "at"),
    [
        *((62, at) for at in (2.0, 27.9, 28.5, 29.5, 33.0, 57.5, 61.0)),
        (59, 58.5),
    ],  # the last window ends with the sound
)
def test_a_sound_is_found_where_it_is_whatever_window_heard_it(model: SecondModel, seconds: int, at: float) -> None:
    rows = round(seconds / 0.02)
    heard = model.hear(click(seconds, at), rows)
    assert heard.shape == (rows, len(SYMBOLS)) and heard.dtype == np.float32
    # Three rows earlier than the middle of the sound: this model writes a letter later than the main one.
    assert int(heard[:, SYMBOLS["ب"]].argmax()) * 0.02 == pytest.approx(at + 0.05 - 0.06, abs=0.08)
    assert (heard[:, 0] == -1).all(), "every row comes from a window"
    edges = np.flatnonzero(heard[:, SYMBOLS["ا"]]) * 0.02
    assert edges.max() > seconds - 1.1 and not ((edges > 1) & (edges < seconds - 1.1)).any(), "but not from its edge"


@pytest.mark.parametrize("rows", [40, 50, 55])
def test_it_has_as_many_rows_as_the_main_model(model: SecondModel, rows: int) -> None:
    assert len(model.hear(click(1, 0.5), rows)) == rows


def test_its_symbols_stand_where_those_of_the_main_model_do(model: SecondModel) -> None:
    heard = model.hear(click(1, 0.5), 50)
    assert (heard[:, SYMBOLS["|"]] == 0).all() and (heard[:, SYMBOLS["آ"]] == heard[:, SYMBOLS["ا"]]).all()
    unknown = [SYMBOLS["ز"], SYMBOLS["<s>"]]
    assert (heard[:, unknown] == -30).all()


def test_a_long_sound_is_read_in_parts_that_end_where_it_is_quiet(
    model: SecondModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    read: list[float] = []

    def written(sound: Samples) -> str:
        read.append(len(sound) / RATE)
        return f"\u0671{len(read)}"

    monkeypatch.setattr(model, "_written", written)
    noise = np.random.default_rng(1).normal(0, 0.1, 60 * RATE).astype(np.float32)
    for quiet in (18.0, 22.0, 45.0):  # a part has at least 20 s, so the first one is too early
        noise[round((quiet - 0.1) * RATE) : round((quiet + 0.1) * RATE)] /= 100
    assert model.read(noise) == "\u06271 \u06272 \u06273", "in the everyday spelling"
    assert read == pytest.approx([22, 23, 15], abs=0.1)


@pytest.mark.parametrize(("seconds", "read"), [(0.39, []), (0.41, [0.41]), (28, [28])])
def test_what_is_too_short_is_not_read_and_28_seconds_are_read_at_once(
    model: SecondModel, monkeypatch: pytest.MonkeyPatch, seconds: float, read: list[float]
) -> None:
    asked: list[float] = []
    monkeypatch.setattr(model, "_written", lambda sound: str(asked.append(len(sound) / RATE)))  # type: ignore[func-returns-value]
    model.read(np.zeros(round(seconds * RATE), np.float32))
    assert asked == pytest.approx(read)
