"""ffmpeg and ffprobe: the only programs that open what a stranger sent (docs/security.md, "Reading files from
strangers").

Every call that opens an upload is made here, so that none can forget the list of formats. What a tool finds comes back
through a pipe and is counted on the way: a file that unpacks into days of sound fills neither the disk nor the memory.
Nothing here limits the time: whoever calls the engine runs it in a process of its own, and kills that.
"""

import json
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
    b"prlimit: ",
    b"setpriv: ",
)
"""What is said when this machine has no room for a tool, or when its limits cannot be set. ffmpeg 6.1.1 then ends as
after a broken file, or waits for a thread that never comes (both seen); and nobody says that it cannot go on without a
part of the sound."""

_NOT_ITS_OWN_END = (126, 127, 255)
"""How a tool ends that could not be started (126, 127), and ffmpeg when it is asked to stop (255)."""

_TRACKS = {
    "aac": ("ipod", "audio/mp4"),
    "alac": ("ipod", "audio/mp4"),
    "mp3": ("mp3", "audio/mpeg"),
    "opus": ("ogg", "audio/ogg"),
    "vorbis": ("ogg", "audio/ogg"),
    "flac": ("flac", "audio/flac"),
}
"""The file that a copied track is put into, by its codec, and that file's type. Matroska holds nearly any other."""


def version() -> str:
    """What decodes, down to its build: another version can give other samples (record 0008)."""
    first = _run(["ffmpeg", "-version"]).out.decode().split()  # "ffmpeg version 6.1.1-3ubuntu5 Copyright ..."
    return f"{first[0]} {first[2]}"


def look(file: Path) -> tuple[dict[str, Any], str]:
    """What ffprobe finds in a file, and what it says beside that. Nothing is found in what is no audio or video."""
    streams = "stream=codec_type,codec_name,sample_rate,channels,duration:stream_disposition=attached_pic"
    show = ["-show_entries", f"{streams}:format=format_name,duration", "-of", "json"]
    ended = _run(["ffprobe", "-v", "warning", *_LISTED, *show, _name(file)])
    try:
        return json.loads(ended.out), ended.said
    except ValueError as error:  # of a file it cannot read it gives an empty answer, but a whole one
        raise trouble(f"ffprobe broke off its answer: {ended.said[-300:]}") from error


def decode(file: Path, most: int, *how: str, before: Sequence[str] = (), channels: int = 1) -> bytes:
    """The samples of a file, up to `most` of them for each channel. how, before: ffmpeg's options for what it writes
    and for how it reads."""
    form = ["-ac", str(channels), "-ar", str(RATE), "-f", "s16le", "pipe:1"]
    command = ["ffmpeg", "-v", "error", *before, *_LISTED, "-i", _name(file), "-vn", *how, *form]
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


def copy_track(file: Path, codec: str | None, track: Path) -> str:
    """Copies the sound of a video into a file of its own, as it is (R29). Says the type of that file.

    codec: None when the video has several tracks, because only ffmpeg knows which of them it takes: the one it decodes.
    """
    form, kind = _TRACKS.get(codec or "", ("matroska", "audio/x-matroska"))
    most = 2 * file.stat().st_size + (1 << 20)  # what is copied is in the file already, unless the file cheats
    copy = ["-vn", "-c:a", "copy", "-f", form, _name(track)]
    ended = _run(["ffmpeg", "-v", "error", "-y", *_LISTED, "-i", _name(file), *copy], most_written=most)
    if ended.too_large:
        raise refused("decode_failed", "the sound it holds is larger than the file")
    if not ended.well:
        raise trouble(f"its own sound was not copied: {ended.said[-300:]}")
    return kind


def _name(file: Path) -> str:
    return f"file:{file.absolute()}"  # whatever it is called, it is a file and no option


@dataclass(frozen=True)
class _Ended:
    out: bytes
    said: str
    well: bool
    too_large: bool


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
            out = tool.stdout.read(most)
            enough = len(out) == most
            if not enough:
                tool.wait()
        finally:
            tool.kill()
            listener.join()
    said, code = listener.said(), tool.returncode
    too_large = code == -signal.SIGXFSZ
    stopped = code in _NOT_ITS_OWN_END or (code < 0 and not too_large)
    if listener.our_trouble or (stopped and not enough):
        raise trouble(f"{command[0]} ended with {code}: {said[-300:]}")
    return _Ended(out, said, well=enough or code == 0, too_large=too_large)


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
