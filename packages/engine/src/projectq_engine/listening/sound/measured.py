"""How loud a sound is, how high its voice and how steady, a hundred times a second."""

from dataclasses import dataclass

import numpy as np
import torch
from numpy.typing import NDArray

from projectq_engine.listening.failures import trouble_if_it_fails
from projectq_engine.listening.sound import RATE, Samples

STEP = 0.01
"""Seconds from one frame to the next."""
_HOP = 160
"""The same in samples."""


@dataclass(frozen=True)
class Measured:
    level: NDArray[np.float32]
    """Decibels, over 25 ms from the frame's beginning. 0 is as loud as a sample can be."""
    pitch: NDArray[np.float32]
    """Hertz. Where there is no voice it is any number."""
    steadiness: NDArray[np.float32]
    """About 1 in a note that is held, about 0 in noise, breath and silence."""


@trouble_if_it_fails("measuring the sound")
def measured(sound: Samples) -> Measured:
    level = _level(sound)
    steadiness = _steadiness(sound)
    ends_earlier = max(0, len(level) - len(steadiness))  # its window is longer
    return Measured(level, _pitch(sound)[: len(level)], np.pad(steadiness, (0, ends_earlier))[: len(level)])


def in_a_row(frames: NDArray[np.bool_], count: int) -> int | None:
    """The first of so many frames, one after the other, for which it is true."""
    since = 0
    for at, value in enumerate(frames):
        if not value:
            since = at + 1
        elif at + 1 - since == count:
            return since
    return None


_LEVEL_WINDOW = 400
_LEVEL_FRAMES = 6000
"""Frames at a time, a minute: of the whole recording at once they would take 0.36 GB for each minute."""


def _level(sound: Samples) -> NDArray[np.float32]:
    count = max(0, (len(sound) - _LEVEL_WINDOW) // _HOP)
    level = np.zeros(count, np.float32)
    for first in range(0, count, _LEVEL_FRAMES):
        end = min(count, first + _LEVEL_FRAMES)
        part = sound[first * _HOP : (end - 1) * _HOP + _LEVEL_WINDOW]
        frames = np.lib.stride_tricks.sliding_window_view(part, _LEVEL_WINDOW)[::_HOP]
        level[first:end] = 20 * np.log10(np.sqrt((frames**2).mean(1)) + 1e-6)
    return level


_FRAMES = 1000
"""Frames at a time, ten seconds, for the same reason."""
_PITCH_WINDOW = 1024
_LOWEST, _HIGHEST = 70, 500
"""Hertz: the voices of reciters."""
_REPEATS = 0.1
"""How much a stretch may differ from itself, one period later, to count as a repetition. The usual value of YIN."""


def _pitch(sound: Samples) -> NDArray[np.float32]:
    """YIN (de Cheveigné and Kawahara 2002), as librosa defines it: the shortest period after which the sound repeats
    itself. Frame n has its middle at sample 160 n, with silence before the beginning and after the end."""
    count = len(sound) // _HOP + 1
    pitch = np.zeros(count, np.float32)
    padded = torch.from_numpy(np.pad(sound, _PITCH_WINDOW // 2))
    for first in range(0, count, _FRAMES):
        end = min(count, first + _FRAMES)
        part = padded[first * _HOP : (end - 1) * _HOP + _PITCH_WINDOW]
        pitch[first:end] = _yin(part.unfold(0, _PITCH_WINDOW, _HOP))
    return pitch


def _yin(frames: torch.Tensor) -> NDArray[np.float32]:
    shortest = RATE // _HIGHEST
    longest = -(-RATE // _LOWEST)
    # The difference between a frame and itself, shifted by 0 to `longest` samples, from its autocorrelation ...
    alike = _autocorrelation(frames, 2 * _PITCH_WINDOW)[:, : longest + 1]
    energy = torch.cumsum(frames[:, : longest + 1].double() ** 2, 1).float()
    difference = torch.zeros_like(alike)
    difference[:, 1:] = 2 * (alike[:, 0:1] - alike[:, 1:]) - energy[:, :longest]
    # ... in proportion to its mean over all shorter shifts.
    mean = torch.cumsum(difference[:, 1:], 1) / torch.arange(1, longest + 1, dtype=torch.float32)
    differs = difference[:, shortest:] / (mean[:, shortest - 1 :] + torch.finfo(torch.float32).tiny)

    # The first dip that is deep enough, or the deepest place of all; between two shifts, where a parabola has its foot.
    before, here, after = differs[:, :-2], differs[:, 1:-1], differs[:, 2:]
    dip = torch.zeros_like(differs, dtype=torch.bool)
    dip[:, 1:-1] = (here < before) & (here <= after)
    dip[:, 0] = differs[:, 0] < differs[:, 1]
    dip[:, -1] = differs[:, -1] < differs[:, -2]
    deep = dip & (differs < _REPEATS)
    period = torch.where(deep.any(1), torch.argmax(deep.int(), 1), torch.argmin(differs, 1))
    curve, slope = after + before - 2 * here, (after - before) / 2
    foot = -slope / curve
    shift = torch.zeros_like(differs)
    shift[:, 1:-1] = torch.where(torch.abs(slope) >= torch.abs(curve), torch.zeros_like(foot), foot)
    return np.asarray((RATE / (shortest + period + shift.gather(1, period[:, None])[:, 0])).numpy(), np.float32)


_STEADY_WINDOW = 640


def _steadiness(sound: Samples) -> NDArray[np.float32]:
    """How much 40 ms resemble themselves one period later, for the period that fits best."""
    count = max(0, (len(sound) - _STEADY_WINDOW) // _HOP)
    steadiness = np.zeros(count, np.float32)
    samples, size = torch.from_numpy(sound), 2048  # the power of two that holds two windows
    fade = torch.from_numpy(np.hanning(_STEADY_WINDOW).astype(np.float32))
    # The longer the shift, the less of the window is left to compare: that is reckoned out.
    left = _autocorrelation(fade[None], size)[0, :_STEADY_WINDOW]
    left = left / left[0]
    shortest, longest = RATE // _HIGHEST, RATE // _LOWEST
    for first in range(0, count, _FRAMES):
        end = min(count, first + _FRAMES)
        frames = samples[first * _HOP : (end - 1) * _HOP + _STEADY_WINDOW].unfold(0, _STEADY_WINDOW, _HOP)
        frames = (frames - frames.mean(1, keepdim=True)) * fade
        alike = _autocorrelation(frames, size)[:, :_STEADY_WINDOW]
        whole = alike[:, 0] + 1e-9
        part = alike[:, shortest:longest] / (whole[:, None] * left[None, shortest:longest])
        steadiness[first:end] = torch.clamp(part.amax(1), 0, 1.2).numpy()
    return steadiness


def _autocorrelation(frames: torch.Tensor, size: int) -> torch.Tensor:
    spectrum = torch.fft.rfft(frames, size)
    alike: torch.Tensor = torch.fft.irfft(spectrum.real**2 + spectrum.imag**2, size)
    return alike
