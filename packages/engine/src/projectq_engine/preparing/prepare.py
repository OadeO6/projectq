"""The first of the engine's three calls."""

import hashlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from projectq_engine.failure import EngineError, refused, trouble
from projectq_engine.preparing import tools
from projectq_engine.preparing.clock import SLACK, Silence, silences
from projectq_engine.preparing.declared import Declared, look
from projectq_engine.preparing.tools import RATE

Samples = NDArray[np.int16]

_SECOND_CHANNEL_TURNED = "pan=mono|c0=0.5*c0-0.5*c1"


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
    samples, late, missing = _decode(file, declared, turned, most=longest * RATE // 1000)
    tools.store(samples, sound)
    copied = tools.copy_track(file, declared.sound, track, late > SLACK) if declared.sound.video else None
    warnings = _warnings(len(samples) / RATE - missing, declared, turned)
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


def _decode(file: Path, declared: Declared, turned: bool, most: int) -> tuple[Samples, float, float]:
    """The sound as it is played. With it: seconds of silence before it, and seconds that are missing further on."""
    mix = [_SECOND_CHANNEL_TURNED] if turned else []
    stream, edit = declared.sound.stream, declared.edit
    samples = _samples(file, stream, most, mix)
    if len(samples) > most:
        raise refused("too_long")
    seconds = len(samples) / RATE
    if edit and abs(edit.seconds - seconds) <= SLACK:  # ffmpeg has followed it, and there is no silence in it
        return samples, 0.0, 0.0
    silent, ends = _silences(file, declared, seconds)
    if edit and not (any(s.after for s in silent) and abs(ends - edit.seconds) <= SLACK):  # it has not, so we do
        cut = f"atrim=start_sample={edit.start}:end_sample={edit.start + edit.length},asetpts=PTS-STARTPTS"
        samples = _samples(file, stream, most, [cut, *mix], "-ignore_editlist", "1")
        silent = [Silence(0, edit.silence)]
    if len(samples) + _total(silent) * RATE > most:  # asked before it is made: a small file may declare days of it
        raise refused("too_long")
    late = _total([s for s in silent if s.after <= SLACK])
    return _with(samples, silent), late, _total(silent) - late


def _silences(file: Path, declared: Declared, seconds: float) -> tuple[list[Silence], float]:
    """By the clock of the file, and when the last of the sound ends by it. seconds: of sound that was decoded."""
    if declared.begins is None or (blocks := tools.blocks(file, declared.sound.stream, seconds)) is None:
        return [], seconds
    at, held = blocks[:, 0] - declared.begins, blocks[:, 1]
    lengths = held * seconds / held.sum()  # whatever rate the file says that it has
    return silences(at, lengths), float(at[-1] + lengths[-1])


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


def _warnings(seconds: float, declared: Declared, turned: bool) -> list[str]:
    found = []
    missing = (declared.seconds or 0) - seconds
    if declared.reliable and missing > max(1.0, 0.02 * (declared.seconds or 0)):
        found.append("audio_shorter_than_declared")
    if seconds < 1:
        found.append("audio_very_short")
    if turned:
        found.append("stereo_out_of_phase")
    return found
