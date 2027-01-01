"""How the third model is asked, with a made-up one in its place. Whether the real one gives engine1-fork's numbers is
for tests/parity/heard_again.py."""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
import torch
from projectq_engine.listening.models.third import ThirdModel
from projectq_engine.listening.models.together import heard_by_third
from projectq_engine.listening.sound import RATE, Samples
from transformers.models.wav2vec2_bert import modeling_wav2vec2_bert as library

PLACED: Any = library._apply_relative_key_position_encoding
OWN = {"[PAD]": 0, "ا": 1, "ب": 2, "ي": 3, "\u06e6": 4, "\u064e": 5}
SYMBOLS = {"<pad>": 0, "|": 1, "ب": 2, "ي": 3, "ئ": 4, "ز": 5, "آ": 6, "\u064e": 7}


class Model:
    """In each row a ب is as likely as the sound there is loud, and all else is not."""

    def to(self, device: torch.device) -> "Model":
        return self

    def __call__(self, input_features: torch.Tensor, attention_mask: torch.Tensor) -> Any:
        assert attention_mask.shape == input_features.shape[:2] and input_features.shape[2] == 160
        loud = input_features[:, ::2].mean(2)  # the model gives one row for two of its features
        said = torch.full((*loud.shape, len(OWN)), -20.0)
        said[..., 0] = 0
        said[..., 2] = (loud - 1) * 10
        return SimpleNamespace(logits=said)


@pytest.fixture
def model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ThirdModel:
    monkeypatch.setattr("transformers.Wav2Vec2BertForCTC.from_pretrained", lambda *_, **__: Model())
    (tmp_path / "vocab.json").write_text(json.dumps({"phonemes": OWN}), encoding="utf-8")
    return ThirdModel(tmp_path, SYMBOLS, torch.device("cpu"))


def click(seconds: float, at: float) -> Samples:
    sound = np.random.default_rng(1).normal(0, 1e-3, round(seconds * RATE)).astype(np.float32)
    sound[round(at * RATE) : round((at + 0.2) * RATE)] *= 1000
    return sound


@pytest.mark.parametrize(("seconds", "at"), [(3, 1), (62, 2), (62, 28.6), (62, 57.5), (62, 61), (59, 58.5)])
def test_a_sound_is_found_where_it_is(model: ThirdModel, seconds: int, at: float) -> None:
    heard = model.hear(click(seconds, at))
    assert heard.shape == (round(seconds / 0.02), len(SYMBOLS)) and heard.dtype == np.float32
    there = np.flatnonzero(heard[:, 2] > np.log(0.5)) * 0.02
    assert abs(there.min() - at) < 0.1 and abs(there.max() - at - 0.2) < 0.1


def test_what_is_too_short_has_no_rows(model: ThirdModel) -> None:
    assert model.hear(click(0.49, 0)).shape == (0, len(SYMBOLS))
    assert len(model.hear(click(0.5, 0))) == 26


def test_a_letter_is_heard_as_any_sound_that_it_may_have(model: ThirdModel, monkeypatch: pytest.MonkeyPatch) -> None:
    likely = {"[PAD]": 0.1, "ا": 0.05, "ب": 0.2, "ي": 0.3, "\u06e6": 0.15, "\u064e": 0.2}

    def hear(sound: Samples) -> Any:
        return np.log(np.array([[likely[one] for one in OWN]] * 25, np.float32))

    monkeypatch.setattr(model, "_hear", hear)
    row = dict(zip(SYMBOLS, np.exp(model.hear(click(1, 0))[0]), strict=True))
    assert row["ب"] == pytest.approx(0.2, abs=1e-3) and row["آ"] == pytest.approx(0.05, abs=1e-3)
    assert row["ي"] == pytest.approx(0.45, abs=1e-3), "long or not"
    assert row["ئ"] == pytest.approx(0.3, abs=1e-3), "a hamza may be left out"
    assert row["<pad>"] == pytest.approx(0.3, abs=1e-3), "a short vowel is no letter"
    assert max(row["ز"], row["|"], row["\u064e"]) < 1e-12


def test_it_hears_a_second_more_on_both_sides() -> None:
    assert heard_by_third(3.14, 7.77) == (2.1, 8.8) and heard_by_third(0.3, 1) == (0, 2)


@pytest.mark.parametrize("rows", [1, 9, 120])
def test_the_rows_are_placed_as_the_library_does_it(model: ThirdModel, rows: int) -> None:
    layer = SimpleNamespace(left_max_position_embeddings=64, right_max_position_embeddings=8, scaling=0.5)
    layer.distance_embedding = torch.nn.Embedding(73, 16)
    query = torch.randn(1, 4, rows, 16, generator=torch.Generator().manual_seed(1))
    ours: Any = library._apply_relative_key_position_encoding
    assert ours is not PLACED, "the engine has put its own there"
    with torch.no_grad():
        assert torch.allclose(ours(layer, query, query)[1], PLACED(layer, query, query)[1], atol=1e-6)
