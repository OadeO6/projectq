"""ffmpeg and ffprobe: the only programs that open what a stranger sent (docs/security.md, "Reading files from
strangers").

Every call that opens an upload is made here, so that none can forget the list of formats. What a tool finds comes back
through a pipe and is counted on the way: a file that unpacks into days of sound fills neither the disk nor the memory.
Nothing here limits the time: whoever calls the engine runs it in a process of its own, and kills that.
"""

import json
import re
import signal
import subprocess
from collections import deque
from collections.abc import Buffer, Sequence
from dataclasses import dataclass
from pathlib import Path
from threading import Thread
from typing import IO, Any

import numpy as np
from numpy.typing import NDArray

from projectq_engine.failure import EngineError, refused, trouble

RATE = 16_000
"""The engine hears 16,000 samples a second, of 16 bits, in one channel."""

_LISTED = (
    "-protocol_whitelist",
    "file",
    "-format_whitelist",
    "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,mp3,ogg,wav,flac,aac",
)
"""What a tool may read. A playlist is a file as well, and names others: without this, an upload could show its sender
the sound of somebody else's."""

_MEMORY = 4 << 30
"""Bytes of addresses for each tool."""

_OUR_TROUBLE = (
    b"Cannot allocate memory",
    b"Resource temporarily unavailable",
    b"Too many open files",
    b"No space left on device",
    b"Disk quota exceeded",
    b"prlimit: ",
    b"setpriv: ",
)
"""What is said when this machine has no room for a tool or its file, or when its limits cannot be set. ffmpeg then
ends as after a broken file, or waits for a thread that never comes (both seen); and nobody says that it cannot go on
without a part of the sound. A damaged file can make it say so too, one in whose table a length is absurd: that file is
tried again in vain, which is better than a good one refused."""

_NOT_ITS_OWN_END = (126, 127, 255)
"""How a tool ends that could not be started (126, 127), and ffmpeg when it is asked to stop (255)."""

_FILES_FOR = {
    "aac": ("ipod", "audio/mp4"),
    "alac": ("ipod", "audio/mp4"),
    "mp3": ("mp4", "audio/mp4"),
    "flac": ("mp4", "audio/mp4"),
    "opus": ("webm", "audio/webm"),
    "vorbis": ("ogg", "audio/ogg"),
}
_FILES_FOR_ANY = (("matroska", "audio/x-matroska"), ("mov", "audio/quicktime"))
"""The file that a copied track is put into, and that file's type: by its codec, then whatever holds it. Each can say
that its sound begins late, as a plain MP3 or FLAC file cannot: without that the captions would not fit it. Vorbis has
comments in a header of its own, and of these only Ogg writes that anew."""
_SAYS_LATE = ("ipod", "mp4", "mov")
"""Those that can say, before their first piece, that the sound begins late."""
_BLOCKS = 500
"""So many blocks a second at the most: 400 of the shortest that Opus has."""
_TIMES = re.compile(rb"(?:(?:-?\d+\.\d+|N/A)\n\d+\n)++")  # ++: it keeps no way back, which took 270 bytes a block


@dataclass(frozen=True)
class Sound:
    """The one of a file's sounds that is heard."""

    stream: int
    """Its number among all streams, which is how ffmpeg is told to take it."""
    number: int
    of: int
    """Its number among the sounds, and how many these are."""
    codec: str
    rate: int
    paired: bool
    """It has two channels."""
    video: bool
    """There are pictures that move beside it. A cover is none."""


def version() -> str:
    """What decodes, down to its build: another version can give other samples (record 0008)."""
    first = _run(["ffmpeg", "-version"]).out.decode().split()  # "ffmpeg version 6.1.1-3ubuntu5 Copyright ..."
    return f"{first[0]} {first[2]}"


def probe(file: Path) -> tuple[dict[str, Any] | None, str]:
    """What ffprobe finds in a file, and what it says beside that. Nothing is found in what is no audio or video. None:
    it gave up, as it does at the first stream that it cannot open, be it the pictures."""
    show = [
        "-show_entries",
        "stream=index,codec_type,duration:stream_disposition=attached_pic:format=duration,format_name,start_time",
        "-of",
        "json",
    ]
    ended = _run(["ffprobe", "-v", "warning", *_LISTED, *show, _name(file)])
    try:
        return json.loads(ended.out), ended.said
    except ValueError as error:  # of a file it cannot read it gives an empty answer, but a whole one
        if "Could not open codec for input stream" in ended.said:
            return None, ended.said
        raise trouble(f"ffprobe broke off its answer: {ended.why}") from error


def heard(file: Path, streams: list[dict[str, Any]]) -> Sound:
    """Which sound ffmpeg takes when nobody tells it. It has rules of its own for that (one that holds nothing yet comes
    last, for example), and any of ours would differ from them for some file. Nothing is decoded for this, so damaged
    pictures do not matter.

    streams: what `probe` found; empty when it gave up."""
    listing = ["-vn", "-c", "copy", "-t", "0", "-f", "framecrc", "pipe:1"]
    ended = _run(["ffmpeg", "-v", "info", "-hide_banner", *_LISTED, "-i", _name(file), *listing])
    about = dict(re.findall(r"^#(\w+) 0: (.*)$", ended.out.decode(errors="replace"), re.MULTILINE))
    # What ffmpeg quotes of the file, a title for example, is set in deeper than these lines of its own. But a language
    # or the name of a tag may hold line breaks, and imitate them. The line that says what it takes comes after all of
    # that, so the last one is ffmpeg's.
    taken = re.findall(r"^  Stream #0:(\d+) -> #0:0 ", ended.said, re.MULTILINE)
    kinds = _kinds(streams) or _kinds_in_words(ended.said)
    sounds = [number for number, kind in kinds.items() if kind == "audio"]
    if not about or not taken:
        raise refused("decode_failed" if sounds or not kinds else "no_audio_stream", ended.why)
    return Sound(
        stream=int(taken[-1]),
        number=sounds.index(int(taken[-1])),
        of=len(sounds),
        codec=about["codec_id"],
        rate=int(about["sample_rate"]),
        paired=about["channel_layout_name"] in ("stereo", "downmix"),
        video="video" in kinds.values(),
    )


def _kinds(streams: list[dict[str, Any]]) -> dict[int, str]:
    """audio, video, cover or something else, by the number of the stream."""
    covers = {s["index"] for s in streams if s.get("disposition", {}).get("attached_pic")}
    return {s["index"]: "cover" if s["index"] in covers else s.get("codec_type", "") for s in streams}


def _kinds_in_words(said: str) -> dict[int, str]:
    """The same from what ffmpeg says of the file. Only for when `probe` gave up: a file can disturb these lines."""
    of_the_file = said.rpartition("\nOutput #0, ")[0] or said
    lines = re.findall(r"^  Stream #0:(\d+).*?: (Audio|Video): ", of_the_file, re.MULTILINE)
    return {int(number): kind.lower() for number, kind in lines}


def blocks(file: Path, stream: int, seconds: float, before: Sequence[str] = ()) -> NDArray[np.float64] | None:
    """The blocks that a sound is decoded in: for each, when it is played (nan: the file does not say) and how many
    samples it holds. None: they are so many that the file was made for it.

    seconds: how long the sound is at the most. before: options for how the file is read."""
    show = ["-show_entries", "frame=pts_time,nb_samples", "-of", "default=noprint_wrappers=1:nokey=1"]
    most = int(seconds + 1) * _BLOCKS * len("12345.123456\n1024\n")
    listed = ["ffprobe", "-v", "error", *before, *_LISTED, "-select_streams", str(stream)]
    ended = _run([*listed, *show, _name(file)], most=most)
    if len(ended.out) == most:
        return None
    if not ended.well or not _TIMES.fullmatch(ended.out):  # it has opened this very file before
        raise trouble(f"ffprobe does not say when the sound is played: {ended.why}")
    return np.fromstring(bytes(ended.out).replace(b"N/A", b"nan"), np.float64, sep=" ").reshape(-1, 2)


def decode(file: Path, stream: int, most: int, *how: str, before: Sequence[str] = (), channels: int = 1) -> bytearray:
    """The samples of a sound, up to `most` of them for each channel. how, before: ffmpeg's options for what it writes
    and for how it reads."""
    form = ["-ac", str(channels), "-ar", str(RATE), "-f", "s16le", "pipe:1"]
    command = ["ffmpeg", "-v", "error", *before, *_LISTED, "-i", _name(file), "-map", f"0:{stream}", *how, *form]
    ended = _run(command, most=most * channels * 2)
    if not ended.well:
        raise refused("decode_failed", ended.why)
    return ended.out


def store(samples: Buffer, sound: Path) -> None:
    """Writes the samples of one channel as FLAC, which loses nothing."""
    form = ["-f", "s16le", "-ar", str(RATE), "-ac", "1", "-i", "pipe:0"]
    ended = _run(["ffmpeg", "-v", "error", "-y", *form, "-f", "flac", _name(sound)], given=samples)
    if not ended.well:
        raise trouble(f"the sound was not written: {ended.why}")


def copy_track(file: Path, sound: Sound, track: Path, begins: float | None, late: bool, missing: bool) -> str | None:
    """Copies the sound of a video into a file of its own, as it is (R29), and nothing else that the video tells: no
    title, no place, no chapters. Says the type of that file, or None when no kind of file can hold it.

    begins: when the file begins, as the captions count (declared.py): ffmpeg by itself takes what comes first for that.
    late: it begins after the video does. missing: a piece of it is missing further on."""
    with track.open("wb"):  # a place that cannot be written is our trouble, and no reason to go without
        most = 2 * file.stat().st_size + (1 << 20)  # what is copied is in the file already, unless the file cheats
    zero = [] if begins is None else ["-copyts"]
    shift = [] if begins is None else ["-output_ts_offset", f"{-begins:.6f}"]
    bare = [*shift, "-map", f"0:{sound.stream}", "-map_metadata", "-1", "-map_chapters", "-1", "-c", "copy"]
    for form, kind in _files_for(sound.codec, late, missing):
        copy = ["ffmpeg", "-v", "error", "-y", *_LISTED, *zero, "-i", _name(file), *bare, "-f", form, _name(track)]
        if _run(copy, most_written=most).well and _can_be_heard(track):
            return kind
    track.unlink()
    return None


def _files_for(codec: str, late: bool, missing: bool) -> list[tuple[str, str]]:
    """The kinds of file that a track may be put into. The best one comes first: there it is played as in the video."""
    plain = codec.startswith("pcm_")
    if plain and missing:  # ffmpeg writes plain samples into a MOV one after the other, and the gap is lost
        return [*_FILES_FOR_ANY]
    files = [_FILES_FOR[codec]] if codec in _FILES_FOR else []
    files += _FILES_FOR_ANY[::-1] if plain else _FILES_FOR_ANY  # plain samples: as cameras do
    if not late or codec == "vorbis":
        return files
    # A player that hears a track alone may begin with its first packet, if nothing before that says that it is late.
    if codec == "opus":
        files.insert(0, ("mp4", "audio/mp4"))
    return sorted(files, key=lambda file: file[0] not in _SAYS_LATE)


def _can_be_heard(track: Path) -> bool:
    """Of some codecs ffmpeg writes a file, is content, and cannot read it again."""
    try:
        return bool(decode(track, 0, RATE))
    except EngineError as failed:
        if failed.retryable:
            raise
        return False


def _name(file: Path) -> str:
    return f"file:{file.absolute()}"  # whatever it is called, it is a file and no option


@dataclass(frozen=True)
class _Ended:
    out: bytearray
    said: str
    well: bool

    @property
    def why(self) -> str:
        return _own_words(self.said)


def _run(
    command: list[str], *, given: Buffer | None = None, most: int = 1 << 20, most_written: int | None = None
) -> _Ended:
    """Runs a tool to its end, or until it has given `most` bytes. An end that says nothing about the file is raised as
    trouble of ours; for any other, `well` says whether the tool was content.

    given: what it reads from its input. most_written: how large a file it may write.
    """
    limits = [f"--as={_MEMORY}"] + ([f"--fsize={most_written}"] if most_written else [])
    started = subprocess.Popen(
        ["prlimit", *limits, "setpriv", "--pdeathsig", "KILL", *command],  # it ends when we do
        stdin=subprocess.DEVNULL if given is None else subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    with started as tool:
        assert tool.stdout and tool.stderr
        listener = _Listener(tool, tool.stderr)
        listener.start()
        try:
            if tool.stdin and given is not None:
                _give(given, tool.stdin)
            out = _take(tool.stdout, most)
            enough = len(out) == most
            if not enough:
                tool.wait()
        finally:
            tool.kill()
            listener.join()
    said, code = listener.said(), tool.returncode
    stopped = code in _NOT_ITS_OWN_END or (code < 0 and code != -signal.SIGXFSZ)  # this one is our limit
    if listener.our_trouble or (stopped and not enough):
        raise trouble(f"{command[0]} ended with {code}: {_own_words(said)}")
    return _Ended(out, said, well=enough or code == 0)


def _own_words(said: str) -> str:
    """The end of what a tool said, without what it quotes of a file: a title or a place, always set in."""
    return "\n".join(line for line in said.splitlines() if not line.startswith(" "))[-300:]


def _take(out: IO[bytes], most: int) -> bytearray:
    taken = bytearray()  # it grows with what comes: `most` is an hour of sound, and nearly every file is shorter
    while piece := out.read(min(most - len(taken), 1 << 20)):
        taken += piece
    return taken


def _give(given: Buffer, to: IO[bytes]) -> None:
    try:
        with to:
            to.write(given)
    except BrokenPipeError:  # it has ended already, and says itself why
        pass


class _Listener(Thread):
    """Reads what a tool says while it works, or the tool would wait for that. A broken file can make it complain for
    hours, so only the end is kept; and nothing of what it quotes, because a song may bring all its words."""

    def __init__(self, tool: "subprocess.Popen[bytes]", words: IO[bytes]) -> None:
        super().__init__(daemon=True)
        self._tool, self._words = tool, words
        self._last: deque[bytes] = deque(maxlen=1000)
        self.our_trouble = False

    def run(self) -> None:
        for line in self._words:
            if not line.startswith(b"    "):
                self._last.append(line)
            if not line.startswith(b" ") and any(words in line for words in _OUR_TROUBLE):  # no title of a song
                self.our_trouble = True
                self._tool.kill()

    def said(self) -> str:
        return b"".join(self._last).decode(errors="replace").rstrip()
