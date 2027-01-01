"""Makes a recording clearer that has much echo or noise: the voice, without the hall and the background.

It helps the noisiest recordings (one had 72 words in 100 right, then 90) and harms clean ones (98, then 87). So it is
only for sound that was not understood.
"""

import numpy as np
from numpy.typing import NDArray
from scipy.signal import fftconvolve, filtfilt, istft, stft

from projectq_engine.listening.sound import RATE, Samples

_LOUDEST = 0.9


def enhanced(sound: Samples) -> Samples:
    clear = _without_background(_without_echo(sound))
    clear = (clear / (np.abs(clear).max() + 1e-9) * _LOUDEST).astype(np.float32)
    # Rounded as libsndfile does it, first to 32 bits and then down to 16: engine1-fork wrote and read a file here.
    rounded: Samples = (np.floor(np.rint(clear * 2**31) / 2**16) / 2**15).astype(np.float32)
    return rounded + np.float32(0)  # a file knows no -0.0, which is the same number and other bytes


_ECHO_AT_ONCE = 60 * RATE
_WINDOW, _OVERLAP = 512, 384
_LATER, _EARLIER = 3, 10
"""Frames of 8 ms: an echo is what can be predicted from the 10 frames that end 3 before it. What is nearer is the voice
itself."""
_ROUNDS = 3


def _without_echo(sound: Samples) -> Samples:
    """Weighted prediction error (Nakatani and others 2010), as in the package nara_wpe, a minute at a time."""
    clear = np.zeros(len(sound), np.float32)
    for first in range(0, len(sound), _ECHO_AT_ONCE):
        part = sound[first : first + _ECHO_AT_ONCE]
        if len(part) < 4 * _WINDOW:
            clear[first : first + len(part)] = part
            continue
        heard = stft(part, RATE, nperseg=_WINDOW, noverlap=_OVERLAP)[2].astype(np.complex64)
        # Each pitch by itself would give the same. All at once would take 600 MB.
        voice = np.concatenate([_voice(heard[n : n + _PITCHES]) for n in range(0, len(heard), _PITCHES)])
        found = istft(voice, RATE, nperseg=_WINDOW, noverlap=_OVERLAP)[1][: len(part)]
        clear[first : first + len(found)] = found
    return clear


_PITCHES = 32


def _voice(heard: NDArray[np.complex64]) -> NDArray[np.complex64]:
    """For some pitches, a row for each: what cannot be predicted from earlier frames."""
    pitches, frames = heard.shape
    earlier = np.zeros((pitches, _EARLIER, frames), np.complex64)
    for n in range(_EARLIER):
        if _LATER + n < frames:
            earlier[:, n, _LATER + n :] = heard[:, : frames - _LATER - n]
    voice = heard
    for _ in range(_ROUNDS):
        power = np.abs(voice) ** 2
        weight = 1.0 / np.maximum(power, 1e-10 * power.max(axis=1, keepdims=True) + 1e-30)
        weighted = earlier * weight[:, None, :]
        among = np.einsum("fkt,fjt->fkj", weighted, np.conj(earlier))
        with_heard = np.einsum("fkt,ft->fk", weighted, np.conj(heard))
        size = np.maximum(np.real(np.einsum("fkk->f", among)), 1e-12)[:, None, None]
        among = among + 1e-8 * np.eye(_EARLIER, dtype=np.complex64)[None] * size
        filters = np.linalg.solve(among, with_heard[..., None])[..., 0]
        voice = heard - np.einsum("fk,fkt->ft", np.conj(filters), earlier)
    return voice


_BACKGROUND_AT_ONCE, _MORE = 300 * RATE, 10 * RATE
"""Five minutes at a time, each with ten seconds more on both sides."""
_BLOCK, _HOP = 1024, 256
_USUAL = 2.0
"""Seconds over which it is measured how loud a pitch usually is."""
_ABOVE = 2.0
"""How far above its usual level, in parts of it, a pitch must be to be let through half."""
_STEEP = 10.0
_LET_MORE = 0.9
"""Of the background a tenth is let through, and of the rest so much more."""
_SMOOTH = 16, 3
"""Pitches and frames, 500 Hz and 50 ms, over which the decision is smoothed on each side."""


def _without_background(sound: Samples) -> Samples:
    if len(sound) <= _BACKGROUND_AT_ONCE + _MORE:
        return _gated(sound)
    clear = np.zeros(len(sound), np.float32)
    for first in range(0, len(sound), _BACKGROUND_AT_ONCE):
        end = min(len(sound), first + _BACKGROUND_AT_ONCE)
        since = max(0, first - _MORE)
        clear[first:end] = _gated(sound[since : min(len(sound), end + _MORE)])[first - since : end - since]
    return clear


def _gated(sound: Samples) -> Samples:
    """A gate for each pitch, as in the package noisereduce: what is not louder than usual is background."""
    heard = stft(sound, RATE, nperseg=_BLOCK, noverlap=_BLOCK - _HOP, padded=False)[2]
    level = np.abs(heard)
    frames = _USUAL * RATE / float(_HOP)
    new = (np.sqrt(1 + 4 * frames**2) - 1) / (2 * frames**2)
    usual = filtfilt([new], [1, new - 1], level, axis=-1, padtype=None)
    above = (level - usual) / np.maximum(usual, 1e-12)
    open_by = fftconvolve(1.0 / (1.0 + np.exp(-(above - _ABOVE) * _STEEP)), _smoothing(*_SMOOTH), mode="same")
    open_by = open_by * _LET_MORE + (1.0 - _LET_MORE)
    found = istft(heard * open_by, RATE, nperseg=_BLOCK, noverlap=_BLOCK - _HOP)[1][: len(sound)]
    return np.pad(found, (0, len(sound) - len(found))).astype(np.float32)


def _smoothing(pitches: int, frames: int) -> NDArray[np.float64]:
    def slope(n: int) -> NDArray[np.float64]:
        return np.concatenate([np.linspace(0, 1, n + 2)[1:-1], [1], np.linspace(1, 0, n + 2)[1:-1]])

    weights = np.outer(slope(pitches), slope(frames))
    return weights / weights.sum()
