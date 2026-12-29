"""The table of an MP4 file, as far as it says what is played of its sound (ISO/IEC 14496-12, "edit list").

A clip that was cut out of a longer one without encoding it again still holds the sound from before the cut, and its
edit list says what to play: so much, from there on, perhaps after a silence. ffmpeg follows such a list, but not in
every file, and then each word would be heard too early or too late. So we read it as well.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from itertools import islice
from mmap import ACCESS_READ, mmap
from pathlib import Path
from struct import Struct, error, unpack_from

_AS_RECORDED = 1 << 16
"""The speed of an edit that plays neither faster nor slower."""
_SILENCE = -1
"""Where an edit begins that plays nothing."""


@dataclass(frozen=True)
class Edit:
    """The one stretch of its sound that a file plays."""

    start: int
    length: int
    """Its first sample and how many there are, at the file's own rate."""
    silence: float
    """Seconds before it."""
    seconds: float
    """How long both take."""


@dataclass(frozen=True)
class Track:
    clock: int
    """How many of its units are a second. `movie_clock`: the same for the units of the movie."""
    movie_clock: int
    held: int
    """How much sound it holds, in its units. 0: it does not say."""
    edits: tuple[tuple[int, int, int], ...]
    """For each: how long, in units of the movie; from where in the track; how fast. At most three: we follow two."""

    @property
    def seconds(self) -> float | None:
        return self.held / self.clock if self.held else None

    @property
    def plays(self) -> bool:
        """Its edit list says what to play, and not only how long to wait before."""
        return any(edit[1:] != (_SILENCE, _AS_RECORDED) for edit in self.edits)

    def edit(self, rate: int) -> Edit | None:
        """rate: samples a second of the sound in the file. None: the list has more in it than a silence and one stretch
        at the speed it was recorded, or leaves nothing to play."""
        edits, silence = self.edits, 0.0
        if len(edits) == 2 and edits[0][1:] == (_SILENCE, _AS_RECORDED):
            silence, edits = edits[0][0] / self.movie_clock, edits[1:]
        if len(edits) != 1:
            return None
        [(units, start, speed)] = edits
        if start < 0 or speed != _AS_RECORDED:
            return None
        seconds = units / self.movie_clock
        if self.seconds is not None:  # it may end before the movie does
            seconds = min(seconds, self.seconds - start / self.clock)
        length = round(seconds * rate)
        return Edit(round(start * rate / self.clock), length, silence, silence + seconds) if length > 0 else None


def sound_track(file: Path, number: int, of: int) -> Track | None:
    """The track of a sound, by its number among the `of` that ffprobe counts. None: this is no MP4, or its table cannot
    be read, or counts otherwise. What ffmpeg says of it counts then."""
    # Mapped, not read: a table can be as large as the file, and we want a few numbers of it.
    with file.open("rb") as opened, mmap(opened.fileno(), 0, access=ACCESS_READ) as data:
        try:
            return _sound_track(data, number, of)
        except (error, IndexError):  # it ends in the middle of a number, or before it
            return None


def _sound_track(data: mmap, number: int, of: int) -> Track | None:
    movie = next(_find(data, 0, len(data), b"moov"), None)
    if movie is None:
        return None
    sounds = [track for track in _find(data, *movie, b"trak") if _is_sound(data, track)]
    if len(sounds) != of:
        return None
    sound = sounds[number]
    of_movie = next(_find(data, *movie, b"mvhd"), None)
    of_track = next(_find(data, *sound, b"mdia", b"mdhd"), None)
    if of_movie is None or of_track is None:
        return None
    (movie_clock, _), (clock, held) = _clock(data, of_movie[0]), _clock(data, of_track[0])
    if not movie_clock or not clock:
        return None
    listed = next(_find(data, *sound, b"edts", b"elst"), None)
    edits = _edits(data, *listed) if listed else iter(())
    return Track(clock, movie_clock, held, tuple(islice(edits, 3)))


def _find(data: mmap, start: int, end: int, *path: bytes) -> Iterator[tuple[int, int]]:
    """Where the contents of the boxes of a name begin and end. path: the boxes to go into, and then that name.

    A file that broke off ends in the middle of its last box, and of those around it. What is there of them counts.
    """
    while start + 8 <= end:
        size, name = unpack_from(">I4s", data, start)
        inside = start + 8
        if size == 1:  # it does not fit into 32 bits
            [size] = unpack_from(">Q", data, inside)
            inside += 8
        elif size == 0:  # it is the last
            size = end - start
        after = min(start + size, end)
        if after < inside:  # this is no box
            return
        if name == path[0] and len(path) == 1:
            yield inside, after
        elif name == path[0]:
            yield from _find(data, inside, after, *path[1:])
        start = after


def _is_sound(data: mmap, track: tuple[int, int]) -> bool:
    return any(data[start + 8 : start + 12] == b"soun" for start, _ in _find(data, *track, b"mdia", b"hdlr"))


def _clock(data: mmap, start: int) -> tuple[int, int]:
    """Units a second, and how many of them: `mvhd` and `mdhd` begin alike. The first byte is the version."""
    clock, held = unpack_from(">IQ", data, start + 20) if data[start] else unpack_from(">II", data, start + 12)
    return clock, held


def _edits(data: mmap, start: int, end: int) -> Iterator[tuple[int, int, int]]:
    """Those that last. The list says itself how long it is, and is not believed further than it goes."""
    entry = Struct(">qqI" if data[start] else ">IiI")
    [count] = unpack_from(">I", data, start + 4)
    for at in range(start + 8, min(start + 8 + count * entry.size, end - entry.size + 1), entry.size):
        length, begins, speed = entry.unpack_from(data, at)
        if length > 0:
            yield length, begins, speed
