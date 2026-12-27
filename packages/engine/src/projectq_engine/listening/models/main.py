"""The main model: which letter is heard in each 20 ms of the whole sound.

A wav2vec 2.0 of 1.2 GB, trained on recitation. It knows the letters and marks of written Arabic and no words.
"""

import math
from pathlib import Path

import numpy as np
import torch
from numpy.typing import NDArray
from transformers import Wav2Vec2ForCTC

from projectq_engine.listening.sound import RATE, Samples

FRAME = 320
"""Samples that share one row of its numbers: 20 ms."""

Numbers = NDArray[np.float32]
"""A row for each 20 ms, and in it for each symbol the logarithm of how likely it is. The first symbol is no letter."""

_WINDOW, _STEP, _EDGE = 40 * RATE, 36 * RATE, 2 * RATE
"""A long sound is heard in windows that overlap by 4 s. Of these, each window gives the half that is further from its
own edge, where it knows what comes before and after."""


class MainModel:
    def __init__(self, folder: Path, threads: int) -> None:
        """threads: how many cores it takes. The model is compiled when it first hears something, which needs a C++
        compiler and takes a minute or two, once on a machine: torch keeps the result in a cache of its own."""
        torch.set_num_threads(threads)
        model: torch.nn.Module = Wav2Vec2ForCTC.from_pretrained(folder)
        model.train(False)
        self._model = torch.compile(model, dynamic=True)  # for windows of any length: compiled once, not for each

    def hear(self, sound: Samples) -> Numbers:
        """One window at a time. Several at once would be faster and give slightly other numbers, enough to turn a close
        decision between two verses."""
        starts = range(0, max(1, len(sound) - 4 * RATE), _STEP) if len(sound) > _WINDOW else range(1)
        windows = [self._window(sound[start : start + _WINDOW]) for start in starts]

        # Divided in this order: for some lengths it comes to one row more than there are 20 ms.
        numbers = np.zeros((math.ceil(len(sound) / RATE / 0.02), windows[0].shape[1]), np.float32)
        for start, heard in zip(starts, windows, strict=True):
            first = start // FRAME
            begin = first if start == starts[0] else first + _EDGE // FRAME
            end = first + len(heard) - (0 if start == starts[-1] else _EDGE // FRAME)
            end = min(end, len(numbers))
            numbers[begin:end] = heard[begin - first : end - first]
        return numbers

    def _window(self, sound: Samples) -> Numbers:
        loud_alike = (sound - sound.mean()) / (sound.std() + 1e-7)
        with torch.inference_mode():
            said = self._model(torch.from_numpy(loud_alike)[None]).logits[0]
            return np.asarray(torch.log_softmax(said, -1).numpy(), np.float32)
