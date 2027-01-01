"""How the main model is asked, with a tiny one of random weights in its place. That the real one gives engine1-fork's
numbers to the bit is shown by `python -m tests.parity steps` (docs/engine.md)."""

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
import soundfile
import torch
from projectq_engine.listening.models import Numbers
from projectq_engine.listening.models.main import MainModel
from projectq_engine.listening.sound import RATE, Samples, read
from torch._dynamo.exc import FailOnRecompileLimitHit
from transformers import Wav2Vec2Config, Wav2Vec2ForCTC

CPU = torch.device("cpu")


class Compiled:
    """Stands in the place of what torch.compile gives, which takes minutes to make."""

    def __init__(self, model: Any, dynamic: bool) -> None:
        assert dynamic, "or it would be compiled for each length anew"
        self._model = model
        self.threads: list[int] = []
        """How many there were, each time it heard something."""

    def __call__(self, sound: torch.Tensor) -> Any:
        self.threads.append(torch.get_num_threads())
        return self._model(sound)


@pytest.fixture(scope="module")
def folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("main")
    layers: dict[str, Any] = {"num_hidden_layers": 1, "num_attention_heads": 2, "hidden_size": 16}
    kind: dict[str, Any] = {"feat_extract_norm": "layer", "do_stable_layer_norm": True}  # as the real one's
    config = Wav2Vec2Config(vocab_size=5, conv_dim=(16,) * 7, intermediate_size=16, **kind, **layers)
    torch.manual_seed(1)
    Wav2Vec2ForCTC(config).save_pretrained(folder)
    return folder


@pytest.fixture(scope="module")
def model(folder: Path) -> MainModel:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(torch, "compile", Compiled)
        return MainModel(folder, CPU)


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
    """A fault of engine1-fork's, kept while its code is moved: one row at each joint, and the last one or two
    (docs/engine.md)."""
    for seconds, empty in ((100, [1899, 3699, 4999]), (100.002, [1899, 3699, 4999, 5000])):
        assert np.flatnonzero((model.hear(noise(seconds)) == 0).all(1)).tolist() == empty


def test_what_fits_into_one_window_is_heard_at_once(model: MainModel) -> None:
    assert np.flatnonzero((model.hear(noise(40)) == 0).all(1)).tolist() == [1999]
    assert np.flatnonzero((model.hear(noise(41)) == 0).all(1)).tolist() == [1899, 2049]


def test_a_last_window_of_less_than_four_seconds_is_not_opened(model: MainModel) -> None:
    """The one before it has heard all of that."""
    for seconds, joints in ((76, [1899]), (76.02, [1899, 3699])):
        rows = np.flatnonzero((model.hear(noise(seconds)) == 0).all(1)).tolist()
        assert rows[:-1] == joints, seconds


def test_the_compiled_model_hears_every_window_with_two_threads(model: MainModel) -> None:
    """With another number of threads, or not compiled, the real model gives other numbers."""
    compiled = model._model
    assert isinstance(compiled, Compiled)
    compiled.threads.clear()
    torch.set_num_threads(5)  # as another library in the process may do
    parts: list[float] = []
    model.hear(noise(100), parts.append)
    assert parts == pytest.approx([1 / 3, 2 / 3, 1]), "and tells how far it is"
    assert compiled.threads == [2, 2, 2]


def test_on_a_gpu_it_is_not_compiled_and_hears_there(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`meta` stands for a GPU: it computes nothing, but it keeps account of where things are."""
    monkeypatch.setattr(torch, "compile", lambda *_, **__: pytest.fail("compiled"))
    gpu = torch.device("meta")
    model = MainModel(folder, gpu)
    asked = []

    def hear(sound: torch.Tensor) -> Any:
        asked.append(sound.device)
        return SimpleNamespace(logits=torch.zeros(1, 99, 32))

    assert {weights.device for weights in model._model.parameters()} == {gpu}  # type: ignore[attr-defined]
    model._model = hear
    model.hear(noise(2))
    assert asked == [gpu]


def test_it_does_not_go_on_with_a_model_that_is_not_compiled(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    told = "told not to compile"
    with torch._dynamo.config.patch(disable=True), pytest.raises(RuntimeError, match=told):  # TORCH_COMPILE_DISABLE
        MainModel(folder, CPU)
    with torch._dynamo.config.patch(suppress_errors=True), pytest.raises(AssertionError, match="suppress_error"):
        MainModel(folder, CPU)  # TORCHDYNAMO_SUPPRESS_ERRORS
    monkeypatch.setenv("TORCHDYNAMO_DISABLE", "1")
    with pytest.raises(RuntimeError, match=told):
        MainModel(folder, CPU)


@pytest.mark.filterwarnings("ignore:Dynamo detected a call")
def test_nor_when_torch_has_compiled_it_too_often(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Short sounds need another one. torch gives up at some number, and would go on without a word."""
    compile = torch.compile
    monkeypatch.setattr(torch, "compile", lambda model, dynamic: compile(model, dynamic=dynamic, backend="eager"))
    with torch._dynamo.config.patch(recompile_limit=1):
        model = MainModel(folder, CPU)
        model.hear(noise(2))
        with pytest.raises(FailOnRecompileLimitHit):
            model.hear(noise(0.5))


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


HEAVY = "{'torch', 'transformers', 'ctranslate2', 'onnxruntime', 'numba', 'scipy', 'soundfile'}"


def test_preparing_needs_none_of_the_models_libraries() -> None:
    """The light worker installs the package without the extra `listen` (docs/code-structure.md)."""
    assert said_by(f"import sys, projectq_engine; print(sorted({HEAVY} & sys.modules.keys()))") == "[]"


def test_intels_library_is_told_its_instructions_before_it_is_there() -> None:
    """It reads that once. Whatever a shell or a container says of it does not count."""
    told = """
import os, sys
class Told:
    def find_spec(self, name, *_):
        if name in ("torch", "ctranslate2"):
            print(name, os.environ["MKL_ENABLE_INSTRUCTIONS"])
sys.meta_path.insert(0, Told())
import projectq_engine.listening.models.main
"""
    assert said_by(told, MKL_ENABLE_INSTRUCTIONS="AVX2").splitlines()[0] == "torch AVX512"


def said_by(program: str, **environment: str) -> str:
    asked = subprocess.run(
        [sys.executable, "-c", program], env=os.environ | environment, capture_output=True, text=True
    )
    assert asked.returncode == 0, asked.stderr
    return asked.stdout.strip()
