"""The third acoustic model: a w2v-BERT of 2.4 GB that was trained on recitations with echo. In a hall with loudspeakers
it hears words that the other two do not: of 32 such words it found 28, and the others together 21. It is slow, a second
for each second. And where the text does not say which words to expect, it hears the next verse in a held note. So it is
asked only about words that their neighbours make likely.
"""

import json
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import torch
from transformers import Wav2Vec2BertForCTC
from transformers.models.wav2vec2_bert import modeling_wav2vec2_bert

from projectq_engine.listening.models import ALMOST_NEVER, THREADS, Numbers
from projectq_engine.listening.models.windows import ROW, join, windows
from projectq_engine.listening.sound import RATE, Samples

_SHORTEST = int(0.5 * RATE)
_FRAME, _HOP, _SIZE = 400, 160, 512
"""Samples that are measured together, from one such frame to the next, and with the zeros after them."""
_BANDS, _LOWEST = 80, 20.0
_LEAST = 1.1920928955078125e-07
"""Of a loudness, before its logarithm is taken: the smallest step of a 32-bit number, as in Kaldi."""


class ThirdModel:
    def __init__(self, folder: Path, symbols: dict[str, int]) -> None:
        """symbols: those of the main model, each with its number."""
        if not hasattr(modeling_wav2vec2_bert, "_apply_relative_key_position_encoding"):
            raise RuntimeError("the library has another way to place the rows: see `_placed_apart`")
        modeling_wav2vec2_bert._apply_relative_key_position_encoding = _placed_apart
        self._model: torch.nn.Module = Wav2Vec2BertForCTC.from_pretrained(folder, local_files_only=True)
        own: dict[str, int] = json.loads((folder / "vocab.json").read_text(encoding="utf-8"))["phonemes"]
        self._columns = _columns(symbols, own)
        self._bands = _bands()

    def hear(self, sound: Samples) -> Numbers:
        """As the main model does, for a part of a recording. No rows for less than half a second."""
        if len(sound) < _SHORTEST:
            return np.zeros((0, len(self._columns)), np.float32)
        torch.set_num_threads(THREADS)  # each time, as in `main`
        parts = windows(sound)
        heard = [self._hear(part) for _, part in parts]
        count = int(np.ceil(len(sound) / RATE / ROW))
        numbers = np.full((count, heard[0].shape[1]), np.log(1 / heard[0].shape[1]), np.float32)
        join([start for start, _ in parts], heard, numbers)
        own = torch.from_numpy(numbers)
        found = torch.full((count, len(self._columns)), ALMOST_NEVER)
        for at, columns in enumerate(self._columns):
            if columns:
                found[:, at] = torch.logsumexp(own[:, columns], -1)
        each_twice = np.repeat(found.numpy(), 2, axis=0)
        return each_twice.astype(np.float16).astype(np.float32)  # what engine1-fork kept, and so used, was rounded

    def _hear(self, sound: Samples) -> Numbers:
        features, there = self._features(sound)
        with torch.inference_mode():
            said = self._model(input_features=features, attention_mask=there).logits[0]
            return np.asarray(torch.log_softmax(said.float(), -1).numpy(), np.float32)

    def _features(self, sound: Samples) -> tuple[torch.Tensor, torch.Tensor]:
        """What the model was trained on (Kaldi's filter bank): the logarithm of the energy in 80 bands, for each 10 ms,
        each band measured against itself, and two such rows side by side. And which rows are of the sound."""
        samples = torch.as_tensor(np.ascontiguousarray(sound, dtype=np.float32)) * 32768.0
        frames = torch.as_strided(samples, (1 + (len(samples) - _FRAME) // _HOP, _FRAME), (_HOP, 1))
        frames = frames - frames.mean(1, keepdim=True)
        before = torch.nn.functional.pad(frames.unsqueeze(0), (1, 0), mode="replicate").squeeze(0)
        frames = frames - 0.97 * before[:, :-1]
        frames = frames * torch.hann_window(_FRAME, periodic=False).pow(0.85)
        spectrum = torch.fft.rfft(torch.nn.functional.pad(frames, (0, _SIZE - _FRAME)))
        energy = torch.log(torch.clamp(spectrum.abs().pow(2) @ self._bands.T, min=_LEAST))
        spread = energy.var(0, keepdim=True, unbiased=True)
        spread = spread.clamp(min=float(spread.median()))
        energy = (energy - energy.mean(0, keepdim=True)) / torch.sqrt(spread + 1e-7)
        count = len(energy)
        features = torch.ones(1, count + count % 2, _BANDS)
        there = torch.zeros(1, count + count % 2, dtype=torch.long)
        features[0, :count], there[0, :count] = energy, 1
        return features.reshape(1, -1, 2 * _BANDS), there[:, 1::2]


def _bands() -> torch.Tensor:
    """How much of each of the 257 pitches is in each band (Kaldi's mel scale)."""

    def mel(pitch: torch.Tensor) -> torch.Tensor:
        return 1127.0 * torch.log(1.0 + pitch / 700.0)

    lowest, highest = float(mel(torch.tensor(_LOWEST))), float(mel(torch.tensor(RATE / 2.0)))
    width = (highest - lowest) / (_BANDS + 1)
    band = torch.arange(_BANDS).unsqueeze(1)
    left, middle, right = (lowest + (band + n) * width for n in (0.0, 1.0, 2.0))
    pitch = mel(RATE / _SIZE * torch.arange(_SIZE // 2)).unsqueeze(0)
    rising, falling = (pitch - left) / (middle - left), (right - pitch) / (right - middle)
    return torch.nn.functional.pad(torch.clamp(torch.minimum(rising, falling), min=0.0), (0, 1))


def _placed_apart(module, query, key):  # type: ignore[no-untyped-def]
    """The library's own function builds a table of all pairs of rows in each layer. The rows are at most 72 different
    distances apart, so here each is reckoned once. The numbers are the same, for a small part of the memory."""
    rows, others = query.shape[2], key.shape[2]
    furthest = module.left_max_position_embeddings
    by_distance = torch.matmul(query, module.distance_embedding.weight.to(query.dtype).t())
    apart = torch.arange(others)[None, :] - torch.arange(rows)[:, None]
    place = torch.clamp(apart, -furthest, module.right_max_position_embeddings) + furthest
    return query, torch.gather(by_distance, 3, place.expand(*query.shape[:2], rows, others)) * module.scaling


# Its symbols are sounds, and not letters

_NO_LETTER = "\u064e\u064f\u0650\u0640\u0687\u0619\u06ea\u06dc"
"""Short vowels and how they are said. The passes look at letters only, so where one of these is, there is none."""
_SOUNDS = {
    "ء": "ءأإؤئٲ",
    "أ": "أا",
    "إ": "إا",
    "آ": "آا",
    "ٱ": "ٱا",
    "ا": "ا",
    "ى": "ىيا",
    "ي": "يئى\u06e6",
    "ئ": "ئيء",
    "ؤ": "ؤوء",
    "و": "وؤ\u06e5",
    "ه": "هة",
    "ة": "ةهت",
    "ت": "تة",
    "م": "م\u06fe",
    "ن": "ن\u06ba",
}
"""How a letter may sound. Any other letter sounds as it is written."""


def _columns(symbols: dict[str, int], own: dict[str, int]) -> list[Sequence[int]]:
    """For each symbol of the main model, the numbers of this model's symbols that count as it."""
    columns: list[Sequence[int]] = [[] for _ in symbols]
    for symbol, at in symbols.items():
        if len(symbol) == 1 and ("ء" <= symbol <= "ي" or symbol == "ٱ"):
            columns[at] = [own[sound] for sound in _SOUNDS.get(symbol, symbol) if sound in own]
    columns[0] = [0, *(number for symbol, number in own.items() if symbol in _NO_LETTER)]
    return columns
