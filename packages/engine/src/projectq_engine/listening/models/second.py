"""The second acoustic model: a FastConformer trained on recitations. It is built differently from the main one, so it
is hard of hearing in other places. It is asked only where the main model is not sure.
"""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import onnxruntime
import torch
from numpy.typing import NDArray

from projectq_engine.listening.models import THREADS
from projectq_engine.listening.models.main import Numbers
from projectq_engine.listening.sound import RATE, Samples

_WINDOW, _STEP, _EDGE = 30 * RATE, 28 * RATE, 1.0
"""The model hears 30 s at a time. Of each window but the first, the first second is not used, and of each but the last,
the last one: at an edge it lacks what comes before or after."""
_LAST_STEP = 4 * RATE
"""A window that would begin in the last 4 s is not needed: another one that ends with the recording takes its place."""
_ROW = 0.04
"""Seconds. Twice that of the main model."""
_LATE = 3
"""Rows of 20 ms by which the model writes a letter later than the main one (measured on 58 beginnings of words)."""
_ALMOST_NEVER = -30.0
_SHORTEST_READ, _READ_AT_ONCE, _CUT_WITHIN = int(0.4 * RATE), 28 * RATE, 4 * RATE
_SHORTEST_PART = int(0.2 * RATE)
"""Samples. A longer sound than 28 s is read in parts, each cut at the quietest place of 8 s."""


class SecondModel:
    def __init__(self, folder: Path, symbols: dict[str, int]) -> None:
        """symbols: those of the main model, each with its number."""
        options = onnxruntime.SessionOptions()
        # One thread for a window, and several windows at once: so the numbers do not depend on how many there are.
        options.intra_op_num_threads = 1
        options.log_severity_level = 3
        # Exact whole numbers on processors without VNNI too: the same results on every machine.
        options.add_session_config_entry("session.x64quantprecision", "1")
        model = folder / "model.onnx"
        self._session = onnxruntime.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])
        bands = np.fromfile(folder / "bands.bin", dtype=np.float32).reshape(80, 257)
        self._bands = torch.from_numpy(bands)
        self._own: list[str] = json.loads((folder / "vocab.json").read_text(encoding="utf-8"))
        self._columns = _columns(symbols, self._own)

    def hear(self, sound: Samples, rows: int) -> Numbers:
        """As the main model does: the logarithm of how likely each of the main model's symbols is, for each 20 ms.
        A symbol that this model does not know is never there. rows: how many the main model has."""
        found = np.repeat(self._windows(sound), 2, axis=0)
        found = np.concatenate([found[_LATE:], np.repeat(found[-1:], _LATE, axis=0)])
        if len(found) < rows:
            found = np.concatenate([found, np.repeat(found[-1:], rows - len(found), axis=0)])
        return found[:rows].astype(np.float16).astype(np.float32)  # what engine1-fork kept, and so used, was rounded

    def read(self, sound: Samples) -> str:
        """The words that it writes by itself, in the everyday spelling. Of any length, but it writes none for less than
        0.4 s. It can leave out words of a longer sound."""
        cuts = [0]
        if len(sound) < _SHORTEST_READ:
            return ""
        while len(sound) - cuts[-1] > _READ_AT_ONCE:
            cuts.append(_quiet_place(sound, cuts[-1] + _READ_AT_ONCE - _CUT_WITHIN, _CUT_WITHIN))
        parts = [sound[first:end] for first, end in zip(cuts, [*cuts[1:], len(sound)], strict=True)]
        return everyday(" ".join(self._written(part) for part in parts if len(part) >= _SHORTEST_PART))

    def _written(self, sound: Samples) -> str:
        best = self._hear(sound).argmax(1).tolist()
        nothing = len(self._own)
        signs = [self._own[b] for before, b in zip([-1, *best], best, strict=False) if b not in (before, nothing)]
        return " ".join("".join(signs).split())

    def _windows(self, sound: Samples) -> Numbers:
        starts = [0]
        if len(sound) > _WINDOW:
            starts = list(range(0, max(1, len(sound) - _LAST_STEP), _STEP))
            if starts[-1] + _WINDOW < len(sound):
                starts.append(len(sound) - _WINDOW)
        with ThreadPoolExecutor(2 * THREADS) as several:
            heard = list(several.map(lambda start: self._hear(sound[start : start + _WINDOW]), starts))

        count = int(np.ceil(len(sound) / RATE / _ROW))
        numbers = np.full((count, heard[0].shape[1]), _ALMOST_NEVER, np.float32)
        numbers[:, -1] = 0.0  # "nothing" is its last symbol
        edge = int(_EDGE / _ROW)
        for n, (start, window) in enumerate(zip(starts, heard, strict=True)):
            begin = round(start / RATE / _ROW)
            first = 0 if n == 0 else edge
            end = min(len(window) - (0 if n == len(starts) - 1 else edge), count - begin)
            if end > first:
                numbers[begin + first : begin + end] = window[first:end]
        return _with_columns(numbers, self._columns)

    def _hear(self, sound: Samples) -> Numbers:
        features = self._features(sound)[None]
        length = np.array([features.shape[2]], np.int64)
        numbers: Numbers = self._session.run(None, {"features": features, "lengths": length})[0][0]
        return numbers

    def _features(self, sound: Samples) -> NDArray[np.float32]:
        """What the model was trained on (NVIDIA NeMo): the logarithm of the energy in 80 bands, for each 10 ms, each
        band measured against itself over the window."""
        samples = torch.from_numpy(np.ascontiguousarray(sound))
        samples = torch.cat([samples[:1], samples[1:] - 0.97 * samples[:-1]])
        fade = torch.hann_window(400, periodic=False)
        spectrum = torch.stft(samples, 512, 160, 400, fade, center=True, pad_mode="constant", return_complex=True)
        energy = torch.log(self._bands @ spectrum.abs().pow(2) + 2.0**-24)
        level, spread = energy.mean(1, keepdim=True), energy.std(1, keepdim=True)
        return np.asarray(((energy - level) / (spread + 1e-5)).numpy(), np.float32)


def _quiet_place(sound: Samples, at: int, within: int) -> int:
    """The sample in the middle of the quietest 0.1 s, near this one."""
    step = int(0.02 * RATE)
    first, end = max(0, at - within), min(len(sound), at + within)
    loud = np.array([float(np.mean(sound[n : n + step] ** 2)) for n in range(first, max(first, end - step), step)])
    if len(loud) < 6:
        return at
    around = np.convolve(loud, np.ones(5) / 5, mode="same")[2:-2]
    return first + (int(np.argmin(around)) + 2) * step + step // 2


_KASRA_YA = re.compile("(\u0650\u0651?|\u0651\u0650)\u0649")
_LAST_ALEF = re.compile("\u0649([\u064b-\u065f]*)\u0670[\u064b-\u065f]*$")
_ALEF_WITHIN = re.compile("\u0649([\u064b-\u065f]*)\u0670(?=[^\u064b-\u065f])")
_ALEF, _MAQSURA, _YA = "\u0627", "\u0649", "\u064a"
_FIRST_TO_ALEF = str.maketrans({"\u0671": _ALEF, "\u0640": None, "\u06e5": None, "\u06e6": None})
"""An alef that joins words (wasla) is an alef. The line that joins letters, and small signs for a long vowel, go."""


def everyday(text: str) -> str:
    """Words in the Uthmani spelling, which this model writes, in the everyday one, which the main model and the reading
    model write. Of the Quran's words 96 in 100 then have the same letters, instead of 82."""
    return " ".join(_everyday(word.translate(_FIRST_TO_ALEF)) for word in text.split())


def _everyday(word: str) -> str:
    word = _KASRA_YA.sub(lambda m: m[0][:-1] + _YA, word)  # a ya without dots after an i is a ya
    word = _LAST_ALEF.sub(
        lambda m: _MAQSURA + m[1], word
    )  # with a small alef it is a long a: at the end written so ...
    word = _ALEF_WITHIN.sub(lambda m: _ALEF + m[1], word)  # ... and within a word as an alef
    word = word.replace("\u0648\u0670", _ALEF).replace("\u0670", _ALEF)  # so is a waw with one, and one alone
    return word.replace("\u0621\u064e" + _ALEF, "\u0622")  # a hamza, a and an alef are one letter


def _columns(symbols: dict[str, int], own: list[str]) -> list[int | None]:
    """For each symbol of the main model, the number of the same one in this model."""
    number = {symbol: n for n, symbol in enumerate(own)}
    same = {"|": " ", "آ": "ا"}  # an alef with madda is an alef here
    columns: list[int | None] = [None] * len(symbols)
    for symbol, at in symbols.items():
        columns[at] = number.get(same.get(symbol, symbol)) if len(symbol) == 1 else None
    columns[0] = len(own)
    return columns


def _with_columns(numbers: Numbers, columns: list[int | None]) -> Numbers:
    found = np.full((len(numbers), len(columns)), _ALMOST_NEVER, np.float32)
    for at, column in enumerate(columns):
        if column is not None:
            found[:, at] = numbers[:, column]
    return found
