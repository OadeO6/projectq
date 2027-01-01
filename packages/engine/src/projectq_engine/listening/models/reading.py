"""The reading model: writes down the words of a stretch of sound.

A Whisper trained on recitation, small and quick. It hears words in long sung notes, in which the main model hears no
letters, but it knows the Quran by heart: it goes on with a verse that the reciter has left, and writes a usual phrase
where there is only noise. How sure it says it is does not tell the one from the other. So what it writes is taken only
where the words around it agree.
"""

from collections import Counter
from collections.abc import Sequence
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
import torch
from faster_whisper import WhisperModel
from faster_whisper.audio import pad_or_trim
from faster_whisper.tokenizer import Tokenizer

from projectq_engine.listening.models import THREADS
from projectq_engine.listening.sound import RATE, Samples
from projectq_engine.listening.sound.quiet import quiet_place

_FULL = 220
"""Tokens of one window of 30 s with which the model stops, whether the sound goes on or not. (Texts that were cut off
had 221 to 224.)"""
_PIECE, _SHORTEST_PIECE = 9 * RATE, 3 * RATE
_CUT_WITHIN = 0.3
"""The part of a piece within which a quiet place for the cut is looked for."""
_TIMES_CUT = 3


class ReadingModel:
    def __init__(self, folder: Path, device: torch.device) -> None:
        if not (folder / "tokenizer.json").exists():  # the library would take one from the network, or go without
            raise FileNotFoundError(f"{folder} has no tokenizer.json")
        # On a GPU with 32 bits: with 16 it wrote other texts on one kind of card than on another, and lost words.
        weights = "int8" if device.type == "cpu" else "float32"
        self._model = WhisperModel(str(folder), device=device.type, compute_type=weights, cpu_threads=THREADS)
        self._last: tuple[Samples, tuple[Any, int]] | None = None

    def read(self, sound: Samples, ways: int) -> str:
        """ways: how many readings are followed at once, of which the most likely one is given."""
        return " ".join(part.text for part in self._written(sound, ways))

    def _written(self, sound: Samples, ways: int) -> list[Any]:
        """Its texts, with the window and the tokens of each."""
        parts, _ = self._model.transcribe(
            sound,
            language="ar",
            beam_size=ways,
            condition_on_previous_text=False,  # what was written of the window before, as in engine1-fork
            # A text that goes round in circles, or of which it is not sure, the library would else throw away and draw
            # another at random, and the same sound would be read in other words each time. engine1-fork lets it.
            temperature=0,
        )
        return list(parts)

    def read_whole(self, sound: Samples, ways: int, cut: int = 0) -> tuple[str, str]:
        """What it writes, and then the same without a part that is missing because it stopped: for whoever takes it as
        a sign that a word is not in the text. Such parts are read again in pieces. cut: how often this was done."""
        parts = self._written(sound, ways)
        plain = " ".join(part.text for part in parts)
        tokens = Counter[int]()
        for part in parts:
            tokens[part.seek] += len(part.tokens)
        if cut >= _TIMES_CUT or len(sound) < 2 * _SHORTEST_PIECE or max(tokens.values(), default=0) < _FULL:
            return plain, plain
        texts = []
        windows = sorted(tokens)
        for window, following in zip(windows, [*windows[1:], None], strict=True):
            texts += [part.text for part in parts if part.seek == window]
            # A window is named by its beginning, in hundredths of a second.
            first = window * RATE // 100
            end = len(sound) if following is None else following * RATE // 100
            if tokens[window] >= _FULL and end - first >= 2 * _SHORTEST_PIECE:
                again = " ".join(self.read_whole(p, ways, cut + 1)[1] for p in _pieces(sound[first:end]))
                texts[-sum(part.seek == window for part in parts) :] = [again]
        return plain, " ".join(texts)

    def likely(self, sound: Samples, texts: Sequence[str], after: str = "") -> list[float]:
        """How likely each of these texts is for the sound, as a logarithm. In less than two seconds it writes something
        else or nothing, but it can still tell which of several texts the sound could be. after: what is said in the
        sound before the text."""
        model = self._model
        tokenizer = Tokenizer(model.hf_tokenizer, model.model.is_multilingual, task="transcribe", language="ar")
        encoded, frames = self._encoded(sound)
        start = [*tokenizer.sot_sequence, tokenizer.no_timestamps]
        before = tokenizer.encode(f" {after.strip()}") if after.strip() else []
        found = []
        for text in texts:
            tokens = tokenizer.encode(f" {text.strip()}")
            (aligned,) = model.model.align(encoded, start, [before + tokens], frames, median_filter_width=7)
            chances = np.asarray(aligned.text_token_probs, np.float64)[len(before) : len(before) + len(tokens)]
            found.append(float(np.log(np.clip(chances, 1e-9, 1.0)).sum()))
        return found

    def _encoded(self, sound: Samples) -> tuple[Any, int]:
        """What the model hears, and in how many of its frames. That takes most of the time, and the same sound is asked
        about several times in a row."""
        if self._last is None or not np.array_equal(self._last[0], sound):
            model = self._model
            features = model.feature_extractor(sound)
            frames = min(features.shape[-1], model.feature_extractor.nb_max_frames) // model.input_stride
            # A copy: the part of a long recording would hold all of it, 691 MB for three hours, beside the next one.
            self._last = sound.copy(), (model.encode(pad_or_trim(features)), frames)
        return self._last[1]


def _pieces(sound: Samples) -> list[Samples]:
    count = max(2, -(-len(sound) // _PIECE))
    step = len(sound) / count
    cuts = [0, *(quiet_place(sound, int(n * step), int(_CUT_WITHIN * step)) for n in range(1, count)), len(sound)]
    return [sound[first:end] for first, end in pairwise(cuts) if end > first]
