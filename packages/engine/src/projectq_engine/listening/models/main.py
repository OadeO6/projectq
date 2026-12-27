"""The main model: which letter is heard in each 20 ms of the whole sound.

A wav2vec 2.0 of 1.2 GB, trained on recitation. It knows the letters and marks of written Arabic and no words.
"""

import math
from pathlib import Path

import numpy as np
import torch
from numpy.typing import NDArray
from transformers import Wav2Vec2ForCTC

from projectq_engine.listening.models import THREADS
from projectq_engine.listening.sound import RATE, Samples

FRAME = 320
"""Samples that share one row of its numbers: 20 ms."""

Numbers = NDArray[np.float32]
"""A row for each 20 ms, and in it for each symbol the logarithm of how likely it is. The first symbol is no letter."""

_WINDOW, _STEP, _EDGE = 40 * RATE, 36 * RATE, 2 * RATE
"""A long sound is heard in windows that share 4 s with the next. Of these, each gives the 2 s that are further from its
own edge, where it knows what comes before and after."""


class MainModel:
    def __init__(self, folder: Path) -> None:
        """The model is compiled when it first hears something, and again for the first sound under 1.28 s, under 0.42 s
        and so on: five times at most. That needs a C++ compiler, and minutes on a machine that has never done it
        (docs/engine.md).

        Without compiling, the model gives slightly other numbers. So whatever makes torch go on without it is a
        failure here: a switch in the environment, an error of the compiler, too many kinds of length.
        """
        torch.compiler.config.fail_on_recompile_limit_hit = True  # torch refuses this together with hiding errors
        model: torch.nn.Module = Wav2Vec2ForCTC.from_pretrained(folder, local_files_only=True)
        self._model = torch.compile(model, dynamic=True)
        if self._model is model or torch._dynamo.config.disable:
            raise RuntimeError("torch is told not to compile (TORCHDYNAMO_DISABLE or TORCH_COMPILE_DISABLE)")

    def hear(self, sound: Samples) -> Numbers:
        """One window at a time. Several at once would be faster and give slightly other numbers, enough to turn a close
        decision between two verses."""
        torch.set_num_threads(THREADS)  # each time: it holds for the whole process, and other libraries set it too
        shared = _WINDOW - _STEP  # a window that would hold no more than this has nothing new to hear
        starts = range(0, max(1, len(sound) - shared), _STEP)
        windows = [self._window(sound[start : start + _WINDOW]) for start in starts]

        # Divided in this order: for some lengths it comes to one row more than there are 20 ms.
        numbers = np.zeros((math.ceil(len(sound) / RATE / 0.02), windows[0].shape[1]), np.float32)
        for start, heard in zip(starts, windows, strict=True):
            first = start // FRAME
            begin = first if start == starts[0] else first + _EDGE // FRAME
            end = first + len(heard) - (0 if start == starts[-1] else _EDGE // FRAME)
            numbers[begin:end] = heard[begin - first : end - first]
        return numbers

    def _window(self, sound: Samples) -> Numbers:
        loud_alike = (sound - sound.mean()) / (sound.std() + 1e-7)
        with torch.inference_mode():
            said = self._model(torch.from_numpy(loud_alike)[None]).logits[0]
            return np.asarray(torch.log_softmax(said, -1).numpy(), np.float32)
