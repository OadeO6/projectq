"""What a file says of its own sound, before any of it is decoded."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from projectq_engine.failure import refused
from projectq_engine.preparing import tools
from projectq_engine.preparing.mp4 import Edit, sound_track


@dataclass(frozen=True)
class Declared:
    seconds: float | None
    """How long its sound should be. Of many files this is a guess, and may be wrong several times over."""
    reliable: bool
    """The file states this length, and of this very sound: it is no guess, nor the length of a video around it."""
    edit: Edit | None
    channels: int
    video: bool
    """There are pictures that move. A cover is none."""
    codec: str | None
    """Of its sound. None when it has several tracks: ffmpeg takes one of them, by rules of its own."""


def look(file: Path) -> Declared:
    """Refuses what holds no sound."""
    found, said = tools.look(file)
    streams = found.get("streams", [])
    sounds = [s for s in streams if s.get("codec_type") == "audio"]
    if not streams:
        raise refused("not_audio", said[-300:])
    if not sounds:
        raise refused("no_audio_stream")
    first, whole = sounds[0], found.get("format", {})
    seconds, reliable = _length(first, whole, said, only_sound=all(s.get("codec_type") == "audio" for s in streams))

    edit, rate = None, int(first.get("sample_rate", 0))
    track = sound_track(file) if rate and whole.get("format_name", "").startswith("mov,") else None
    if track:
        reliable = reliable or track.seconds is not None
        if edit := track.edit(rate):
            seconds = edit.seconds
        elif not track.edits:
            seconds = track.seconds or seconds
    return Declared(
        seconds,
        reliable,
        edit,
        channels=int(first.get("channels", 0)),
        video=any(s.get("codec_type") == "video" and not s["disposition"]["attached_pic"] for s in streams),
        codec=first.get("codec_name") if len(sounds) == 1 else None,
    )


def _length(sound: dict[str, Any], whole: dict[str, Any], said: str, only_sound: bool) -> tuple[float | None, bool]:
    """What ffprobe says of the length, and whether it has that from the file."""
    of_sound, of_file = (float(of["duration"]) if "duration" in of else None for of in (sound, whole))
    guessed = "Estimating duration from bitrate" in said
    contradicted = "filesize and duration do not match" in said  # ffprobe has seen itself that something is missing
    stated = of_sound is not None or (of_file is not None and only_sound)
    return of_sound or of_file, contradicted or (stated and not guessed)
