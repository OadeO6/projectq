"""How the main model is asked, with a tiny one of random weights in its place. That the real one gives engine1-fork's
numbers to the bit is shown by `python -m tests.parity steps` (docs/engine.md)."""

import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import soundfile
import torch
from projectq_engine.listening.models.main import MainModel, Numbers
from projectq_engine.listening.sound import RATE, Samples, read
from transformers import Wav2Vec2Config, Wav2Vec2ForCTC


@pytest.fixture(scope="module")
def model(tmp_path_factory: pytest.TempPathFactory) -> MainModel:
    folder = tmp_path_factory.mktemp("main")
    layers: dict[str, Any] = {
        "num_hidden_layers": 1,
        "num_attention_heads": 2,
        "hidden_size": 16,
        "intermediate_size": 16,
    }
    torch.manual_seed(1)
    kind: dict[str, Any] = {"feat_extract_norm": "layer", "do_stable_layer_norm": True}  # as the real one's
    Wav2Vec2ForCTC(Wav2Vec2Config(vocab_size=5, conv_dim=(16,) * 7, **kind, **layers)).save_pretrained(folder)
    with pytest.MonkeyPatch.context() as patch:  # compiling it would take longer than all the rest
        patch.setattr(torch, "compile", lambda model, dynamic: model)
        return MainModel(folder)


def noise(seconds: float) -> Samples:
    return np.random.default_rng(1).normal(0, 0.1, round(seconds * RATE)).astype(np.float32)


def alone(model: MainModel, sound: Samples, start: int, end: int) -> Numbers:
    """What it gives for these seconds when nothing is around them."""
    return model.hear(sound[start * RATE : end * RATE])[:-1]  # the last row is nobody's


def test_a_long_sound_is_heard_in_windows_and_each_gives_its_middle(model: MainModel) -> None:
    sound = noise(100)
    numbers = model.hear(sound)
    first, second, third = (alone(model, sound, *w) for w in ((0, 40), (36, 76), (72, 100)))
    assert numbers.shape == (5000, 5) and numbers.dtype == np.float32
    assert np.array_equal(numbers[:1899], first[:1899])
    assert np.array_equal(numbers[1900:3699], second[100:1899])
    assert np.array_equal(numbers[3700:4999], third[100:])


def test_the_rows_that_no_window_gives_are_empty(model: MainModel) -> None:
    """A fault of engine1-fork's, kept while its code is moved: one row at each joint and the last (docs/engine.md)."""
    empty = np.flatnonzero((model.hear(noise(100)) == 0).all(1))
    assert empty.tolist() == [1899, 3699, 4999]


def test_what_fits_into_one_window_is_heard_at_once(model: MainModel) -> None:
    assert np.flatnonzero((model.hear(noise(40)) == 0).all(1)).tolist() == [1999]
    assert np.flatnonzero((model.hear(noise(41)) == 0).all(1)).tolist() == [1899, 2049]


def test_a_last_window_of_less_than_four_seconds_is_not_opened(model: MainModel) -> None:
    """The one before it has heard all of that."""
    for seconds, joints in ((76, [1899]), (76.02, [1899, 3699])):
        rows = np.flatnonzero((model.hear(noise(seconds)) == 0).all(1)).tolist()
        assert rows[:-1] == joints, seconds


def test_every_machine_takes_as_many_threads(model: MainModel) -> None:
    assert torch.get_num_threads() == 2, "with another number the real model gives other numbers"


def test_there_are_as_many_rows_as_engine1_fork_counts(model: MainModel) -> None:
    """It divides twice, and for some lengths that comes to one row more."""
    for rows, counted in ((55, 55), (56, 57), (57, 57), (111, 112)):
        assert len(model.hear(noise(rows * 0.02))) == counted


def test_how_loud_a_sound_is_does_not_matter(model: MainModel) -> None:
    sound = noise(5)
    for other in (sound * 0.1, sound + 0.2):
        assert np.allclose(model.hear(sound), model.hear(other), atol=1e-3)


def test_a_row_says_how_likely_each_symbol_is(model: MainModel) -> None:
    assert np.allclose(np.exp(model.hear(noise(5))[:-1]).sum(1), 1, atol=1e-5)


def test_a_sound_is_read_as_it_was_written(tmp_path: Path) -> None:
    samples = np.array([0, 1, -1, 32767, -32768], np.int16)
    soundfile.write(tmp_path / "sound.flac", samples, RATE, subtype="PCM_16")
    assert np.array_equal(read(tmp_path / "sound.flac") * 32768, samples)
    for rate, channels in ((8000, 1), (RATE, 2)):
        soundfile.write(tmp_path / "other.wav", np.zeros((100, channels)), rate)
        with pytest.raises(ValueError, match="not a sound that `prepare` made"):
            read(tmp_path / "other.wav")


def test_preparing_needs_none_of_the_models_libraries() -> None:
    """The light worker installs the package without the extra `listen` (docs/code-structure.md)."""
    heavy = "{'torch', 'transformers', 'ctranslate2', 'onnxruntime', 'numba', 'scipy', 'soundfile'}"
    asked = f"import sys, projectq_engine; print(sorted({heavy} & sys.modules.keys()))"
    assert subprocess.run([sys.executable, "-c", asked], check=True, capture_output=True, text=True).stdout == "[]\n"
