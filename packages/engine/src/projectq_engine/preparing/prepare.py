"""The first of the engine's three calls."""

import hashlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from projectq_engine.failure import EngineError, refused, trouble
from projectq_engine.preparing import tools
from projectq_engine.preparing.declared import Declared, look
from projectq_engine.preparing.tools import RATE

Samples = NDArray[np.int16]

_SLACK = 0.05
"""Seconds by which a sound may miss the clock of its file, and the length of its edit: a block of HE-AAC is 46 ms."""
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
    samples = _decode(file, declared, turned, most=longest * RATE // 1000)
    tools.store(samples, sound)
    copied = tools.copy_track(file, declared.sound, track) if declared.sound.video else None
    warnings = _warnings(len(samples) / RATE, declared, turned)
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


def _decode(file: Path, declared: Declared, turned: bool, most: int) -> Samples:
    stream, edit, silence = declared.sound.stream, declared.edit, 0
    how = [*([_SECOND_CHANNEL_TURNED] if turned else []), _by_the_clock(most)]
    # We follow an edit list ourselves where ffmpeg does not, and always beside a silence: there it cuts whole blocks.
    samples = np.empty(0, np.int16)
    if not edit or edit.silence <= _SLACK:
        samples = _samples(file, stream, most, how)
    if edit and abs(len(samples) / RATE - edit.seconds) > _SLACK:
        cut = f"atrim=start_pts={edit.start}:end_pts={edit.start + edit.length},asetpts=PTS-{edit.start}"
        samples = _samples(file, stream, most, [cut, *how], "-ignore_editlist", "1")
        silence = round(edit.silence * RATE)
    if silence + len(samples) > most:  # asked before the silence is made: a small file may declare days of it
        raise refused("too_long")
    return np.concatenate([np.zeros(silence, samples.dtype), samples]) if silence else samples


def _by_the_clock(most: int) -> str:
    """ffmpeg's filters that keep each sample at its time in the file, as a player does. By itself ffmpeg leaves out the
    silence before a sound that begins late, and that of a piece that is missing, and every word after it would come too
    early.

    The clock only goes forwards: where the file sets it back, nothing is cut away. And no jump is longer than `most`,
    which is too long already: ffmpeg makes the silence in memory, and a small file may ask for days of it.
    """
    forwards = rf"asetpts=st(0\,min(max(PTS\,ld(0))\,ld(0)+{most})+NB_SAMPLES)-NB_SAMPLES"
    filled = f"aresample=async=1:min_comp={_SLACK}:min_hard_comp={_SLACK}:first_pts=0"
    return f"aresample={RATE},aformat=sample_fmts=s16:channel_layouts=mono,{forwards},{filled}"


def _samples(file: Path, stream: int, most: int, filters: list[str], *before: str) -> Samples:
    """One more than `most` when there are more."""
    samples = np.frombuffer(tools.decode(file, stream, most + 1, "-af", ",".join(filters), before=before), "<i2")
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
