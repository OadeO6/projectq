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

from projectq_engine.failure import refused, trouble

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

_BY_CODEC = {
    "aac": ("ipod", "audio/mp4"),
    "alac": ("ipod", "audio/mp4"),
    "mp3": ("mp4", "audio/mp4"),
    "flac": ("mp4", "audio/mp4"),
    "opus": ("webm", "audio/webm"),
    "vorbis": ("ogg", "audio/ogg"),
}
_FOR_ANY = (("mov", "audio/quicktime"), ("matroska", "audio/x-matroska"))
"""The file that a copied track is put into, and that file's type: by its codec, then whatever holds it. Each can say
that its sound begins late, as a plain MP3 or FLAC file cannot: without that the captions would not fit it. Vorbis has
comments in a header of its own, and of these only Ogg writes that anew."""


def version() -> str:
    """What decodes, down to its build: another version can give other samples (record 0008)."""
    first = _run(["ffmpeg", "-version"]).out.decode().split()  # "ffmpeg version 6.1.1-3ubuntu5 Copyright ..."
    return f"{first[0]} {first[2]}"


def look(file: Path) -> tuple[dict[str, Any], str]:
    """What ffprobe finds in a file, and what it says beside that. Nothing is found in what is no audio or video."""
    streams = "stream=codec_type,codec_name,sample_rate,channels,duration:stream_disposition=default,attached_pic"
    show = ["-show_entries", f"{streams}:format=duration", "-of", "json"]
    ended = _run(["ffprobe", "-v", "warning", *_LISTED, *show, _name(file)])
    try:
        return json.loads(ended.out), ended.said
    except ValueError as error:  # of a file it cannot read it gives an empty answer, but a whole one
        if "Could not open codec for input stream" in ended.said:
            return _look_from_outside(file), ended.said
        raise trouble(f"ffprobe broke off its answer: {ended.said[-300:]}") from error


def _look_from_outside(file: Path) -> dict[str, Any]:
    """The same, but for lengths and which sound is the default. ffprobe opens the decoder of every stream and gives up
    at the first it cannot open, be it that of the pictures. ffmpeg lists them all without: `#sample_rate 1: 44100`."""
    listing = ["-map", "0:v?", "-map", "0:a?", "-c", "copy", "-t", "0", "-f", "framecrc", "pipe:1"]
    ended = _run(["ffmpeg", "-v", "error", *_LISTED, "-i", _name(file), *listing])
    streams: dict[str, dict[str, str]] = {}
    for what, number, value in re.findall(r"^#(\w+) (\d+): (.*)$", ended.out.decode(errors="replace"), re.MULTILINE):
        streams.setdefault(number, {})[what] = value
    return {
        "streams": [
            {
                "codec_type": s.get("media_type"),
                "codec_name": s.get("codec_id"),
                "sample_rate": s.get("sample_rate", 0),
                "channels": {"mono": 1, "stereo": 2}.get(s.get("channel_layout_name", ""), 0),
                "disposition": {"default": 0, "attached_pic": 0},
            }
            for s in streams.values()
        ]
    }


def decode(file: Path, number: int, most: int, *how: str, before: Sequence[str] = (), channels: int = 1) -> bytearray:
    """The samples of a sound, up to `most` of them for each channel. number: which sound of the file. how, before:
    ffmpeg's options for what it writes and for how it reads."""
    form = ["-ac", str(channels), "-ar", str(RATE), "-f", "s16le", "pipe:1"]
    command = ["ffmpeg", "-v", "error", *before, *_LISTED, "-i", _name(file), "-map", f"0:a:{number}", *how, *form]
    ended = _run(command, most=most * channels * 2)
    if not ended.well:
        raise refused("decode_failed", ended.said[-300:])
    return ended.out


def store(samples: Buffer, sound: Path) -> None:
    """Writes the samples of one channel as FLAC, which loses nothing."""
    form = ["-f", "s16le", "-ar", str(RATE), "-ac", "1", "-i", "pipe:0"]
    ended = _run(["ffmpeg", "-v", "error", "-y", *form, "-f", "flac", _name(sound)], given=samples)
    if not ended.well:
        raise trouble(f"the sound was not written: {ended.said[-300:]}")


def copy_track(file: Path, number: int, codec: str, track: Path) -> str | None:
    """Copies a sound of a video into a file of its own, as it is (R29), and nothing else that the video tells: no
    title, no place, no chapters. Says the type of that file, or None when no kind of file can hold it."""
    with track.open("wb"):  # a place that cannot be written is our trouble, and no reason to go without
        most = 2 * file.stat().st_size + (1 << 20)  # what is copied is in the file already, unless the file cheats
    bare = ["-map", f"0:a:{number}", "-map_metadata", "-1", "-map_chapters", "-1", "-c", "copy"]
    for form, kind in (*filter(None, [_BY_CODEC.get(codec)]), *_FOR_ANY):
        copy = ["ffmpeg", "-v", "error", "-y", *_LISTED, "-i", _name(file), *bare, "-f", form, _name(track)]
        if _run(copy, most_written=most).well:
            return kind
    track.unlink()
    return None


def _name(file: Path) -> str:
    return f"file:{file.absolute()}"  # whatever it is called, it is a file and no option


@dataclass(frozen=True)
class _Ended:
    out: bytearray
    said: str
    well: bool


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
        raise trouble(f"{command[0]} ended with {code}: {said[-300:]}")
    return _Ended(out, said, well=enough or code == 0)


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
    hours, so only the end is kept."""

    def __init__(self, tool: "subprocess.Popen[bytes]", words: IO[bytes]) -> None:
        super().__init__(daemon=True)
        self._tool, self._words = tool, words
        self._last: deque[bytes] = deque(maxlen=1000)
        self.our_trouble = False

    def run(self) -> None:
        for line in self._words:
            self._last.append(line)
            if any(words in line for words in _OUR_TROUBLE):
                self.our_trouble = True
                self._tool.kill()

    def said(self) -> str:
        return b"".join(self._last).decode(errors="replace").strip()
