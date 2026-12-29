"""The first of the engine's three calls."""

import hashlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from projectq_engine.failure import EngineError, refused, trouble
from projectq_engine.preparing import tools
from projectq_engine.preparing.clock import SLACK, Silence, between, silences
from projectq_engine.preparing.declared import Declared, look
from projectq_engine.preparing.mp4 import Edit
from projectq_engine.preparing.tools import RATE

Samples = NDArray[np.int16]

_SECOND_CHANNEL_TURNED = "pan=mono|c0=0.5*c0-0.5*c1"
_OFF = 1.0
"""Seconds that a word may be early or late before it is told."""
_NOBODY_KNOWS = float("inf")
"""How far off the words are of a file whose clock cannot be read with confidence. It is told like one that is off."""
_WITHOUT_ITS_LIST = ("-ignore_editlist", "1")


@dataclass(frozen=True)
class Prepared:
    sound_hash: str
    """The sha256 of the samples: two files with this in common are the same Audio (record 0008)."""
    duration: int
    """Milliseconds."""
    decoder: str
    track: str | None
    """The type of the file with a video's own sound. None: there is no such file."""
    warnings: tuple[str, ...]
    """What the caller should know about the file, by its code (docs/api.md)."""


@dataclass(frozen=True)
class _Heard:
    """The sound as it is played."""

    samples: Samples
    late: float = 0.0
    """Seconds of silence before it."""
    missing: float = 0.0
    """Seconds of silence further on, where a piece is missing."""
    off: float = 0.0
    """Seconds by which a word may be early or late, by the clock of the file."""


def prepare(file: Path, sound: Path, track: Path, longest: int) -> Prepared:
    """Makes the sound the engine hears of a file that a stranger sent.

    sound: where to write it, as FLAC: 16,000 samples a second, of 16 bits, one channel.
    track: where to write a video's own sound, copied as it is (R29).
    longest: milliseconds. More sound than that is refused, and never written (R26).

    Raises EngineError. The files may have been begun then.
    """
    try:
        return _prepare(file, sound, track, longest)
    except EngineError:
        raise
    except Exception as error:  # a full disk, nonsense from a tool, a mistake of ours: none of it is the file's fault
        raise trouble(f"{type(error).__name__}: {error}") from error


def _prepare(file: Path, sound: Path, track: Path, longest: int) -> Prepared:
    if not _read_through(file):
        raise refused("empty_file")
    declared = look(file)
    turned = declared.sound.paired and _cancel_each_other(file, declared.sound.stream)
    heard = _decode(file, declared, turned, most=longest * RATE // 1000)
    samples = heard.samples
    tools.store(samples, sound)
    copied = None
    if declared.sound.video:
        copied = tools.copy_track(file, declared.sound, track, declared.begins, heard.late > SLACK, heard.missing > 0)
    warnings = _warnings(heard, declared, turned)
    if declared.sound.video and not copied:  # the video itself is kept, and its sound can still be taken from it (R29)
        warnings.append("track_not_copied")
    return Prepared(
        sound_hash=hashlib.sha256(samples).hexdigest(),
        duration=round(len(samples) * 1000 / RATE),
        decoder=tools.version(),
        track=copied,
        warnings=tuple(warnings),
    )


def _read_through(file: Path) -> int:
    """How many bytes a file has, all of them read. A disk that fails in the middle is found here: ffmpeg takes that for
    the end of an Ogg or AAC file, and would give the half as the whole. What was read stays in memory for the tools."""
    size = 0
    with file.open("rb", buffering=0) as upload:
        while piece := upload.read(1 << 20):
            size += len(piece)
    return size


def _decode(file: Path, declared: Declared, turned: bool, most: int) -> _Heard:
    mix = [_SECOND_CHANNEL_TURNED] if turned else []
    stream, edit = declared.sound.stream, declared.edit
    samples = _samples(file, stream, most, mix)
    if len(samples) > most and not edit:  # a list may play a little of a long sound
        raise refused("too_long")
    seconds = len(samples) / RATE
    silent, off = list[Silence](), 0.0
    if edit and abs(edit.seconds - seconds) > SLACK:  # or else ffmpeg has followed it, and there is no silence in it
        cut, silent, off = _played(file, declared, edit, most)
        samples = _samples(file, stream, most, [cut, *mix], *_WITHOUT_ITS_LIST)
    elif not edit and (declared.begins is not None or declared.chained):
        silent, off = _clocked(file, declared, seconds)
    if declared.doubtful:
        off = _NOBODY_KNOWS
    if len(samples) + _total(silent) * RATE > most:  # asked before it is made: a small file may declare days of it
        raise refused("too_long")
    late = _total([s for s in silent if s.after <= SLACK])
    return _Heard(_with(samples, silent), late, _total(silent) - late, off)


def _clocked(file: Path, declared: Declared, seconds: float) -> tuple[list[Silence], float]:
    """What `silences` says of a sound that is played as ffmpeg gives it, `seconds` of it."""
    if (blocks := tools.blocks(file, declared.sound.stream, seconds)) is None:
        return [], _NOBODY_KNOWS
    at, held = blocks.T
    begins = at[0] if declared.begins is None else declared.begins
    silent, off = silences(at - begins, held * seconds / held.sum())  # whatever rate the file says it has
    return ([], max(off, _total(silent))) if declared.chained else (silent, off)


def _played(file: Path, declared: Declared, edit: Edit, most: int) -> tuple[str, list[Silence], float]:
    """What an edit list plays: a filter that cuts it out of all the sound that the track holds, the silences that go
    into it, and what `silences` says beside them. How ffmpeg follows a list is not asked: it leaves out the silence,
    gives the last block whole, and in some files follows none.

    The list says by the clock of the track when to begin and when to end, and we cut by samples: a piece that is
    missing before that place has none."""
    rate = declared.sound.rate
    start, end = edit.start, edit.start + edit.length
    silent, off = list[Silence](), _NOBODY_KNOWS
    blocks = None
    if declared.begins is not None:  # or else ffprobe gives up on this file
        blocks = tools.blocks(file, declared.sound.stream, most / RATE, _WITHOUT_ITS_LIST)
    if blocks is not None:
        at, held = blocks.T
        silent, off = silences(at, held / rate)
        begun = (held.cumsum() - held)[at < end / rate]  # a slow clock ends before its sound does
        silent, before = between(silent, start / rate, end / rate)
        start -= round(before * rate)
        end = max(end - round((before + _total(silent)) * rate), int(begun.max(initial=0)))
    cut = f"atrim=start_sample={start}:end_sample={end},asetpts=PTS-STARTPTS"
    return cut, [Silence(0, edit.silence), *silent], off


def _total(silent: list[Silence]) -> float:
    return sum(s.seconds for s in silent)


def _with(samples: Samples, silent: list[Silence]) -> Samples:
    pieces, done = [], 0
    for silence in silent:
        until = min(round(silence.after * RATE), len(samples))
        pieces += [samples[done:until], np.zeros(round(silence.seconds * RATE), samples.dtype)]
        done = until
    return np.concatenate([*pieces, samples[done:]]) if silent else samples


def _samples(file: Path, stream: int, most: int, filters: list[str], *before: str) -> Samples:
    """One more than `most` when there are more."""
    how = ["-af", ",".join(filters)] if filters else []
    samples = np.frombuffer(tools.decode(file, stream, most + 1, *how, before=before), "<i2")
    if not len(samples):
        raise refused("no_audio_samples")
    if len(samples) < RATE // 10:
        raise refused("audio_too_short")
    return samples


def _cancel_each_other(file: Path, stream: int) -> bool:
    """Has one of two channels been turned upside down? Mixed into one, as everything here is heard, they would be
    silence. It comes from a wrong cable, or from a program that wrote one voice into both channels.

    Two sounds that have nothing to do with each other (a voice left, music right) keep 0.7 of their loudness in the
    mix, so half of it is far from any of them.
    """
    try:
        both = tools.decode(file, stream, 120 * RATE, "-t", "120", channels=2)
    except EngineError as failed:
        if failed.retryable:
            raise
        return False  # the decoding of the whole file will say what is wrong with it
    left, right = np.frombuffer(both, "<i2").reshape(-1, 2).T / 32768
    if len(left) < RATE:
        return False
    loudest = max(_loudness(left), _loudness(right))
    if loudest < 1e-4:
        return False
    alike = float((left * right).mean()) / (_loudness(left) * _loudness(right) + 1e-12)
    return _loudness((left + right) / 2) < 0.5 * loudest and alike < -0.3


def _loudness(of: NDArray[np.float64]) -> float:
    return float(np.sqrt((of**2).mean()))


def _warnings(heard: _Heard, declared: Declared, turned: bool) -> list[str]:
    found = []
    held = len(heard.samples) / RATE - heard.late - heard.missing
    lost = (declared.seconds or 0) - heard.late - held
    if declared.reliable and lost > max(1.0, 0.02 * (declared.seconds or 0)):
        found.append("audio_shorter_than_declared")
    if held < 1:
        found.append("audio_very_short")
    if turned:
        found.append("stereo_out_of_phase")
    # Too long with the silence that was put in, but not without it: a length below that of the sound is wrong itself.
    too_long = declared.of_file is not None and held - _OFF < declared.of_file < len(heard.samples) / RATE - _OFF
    if heard.off > _OFF or too_long:
        found.append("sound_out_of_step")
    return found
