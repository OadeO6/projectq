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
    heard: int
    """Which of its sounds the rest is about: its number among them."""
    channels: int
    video: bool
    """There are pictures that move. A cover is none."""
    codec: str


def look(file: Path) -> Declared:
    """Refuses what holds no sound."""
    found, said = tools.look(file)
    streams = found.get("streams", [])
    sounds = [s for s in streams if s.get("codec_type") == "audio"]
    if not streams:
        raise refused("not_audio", said[-300:])
    if not sounds:
        raise refused("no_audio_stream")
    heard = max(range(len(sounds)), key=lambda number: _preference(sounds[number]))
    sound, only_sound = sounds[heard], all(s.get("codec_type") == "audio" for s in streams)
    seconds, reliable = _length(sound, found.get("format", {}), said, only_sound)

    edit, rate = None, int(sound.get("sample_rate", 0))
    track = sound_track(file, heard, len(sounds)) if rate else None
    if track and (edit := track.edit(rate)):
        seconds = edit.seconds
    elif track and not track.edits:
        seconds = track.seconds or seconds
    return Declared(
        seconds,
        reliable,
        edit,
        heard,
        channels=int(sound.get("channels", 0)),
        video=any(s.get("codec_type") == "video" and not s["disposition"]["attached_pic"] for s in streams),
        codec=sound.get("codec_name", ""),
    )


def _preference(sound: dict[str, Any]) -> tuple[int, int]:
    """Of several sounds a player takes the one that is marked as the default, and so does ffmpeg when nobody chooses;
    then the one with the most channels, then the first."""
    return sound["disposition"]["default"], int(sound.get("channels", 0))


def _length(sound: dict[str, Any], whole: dict[str, Any], said: str, only_sound: bool) -> tuple[float | None, bool]:
    """What ffprobe says of the length, and whether it has that from the file."""
    of_sound, of_file = (float(of["duration"]) if "duration" in of else None for of in (sound, whole))
    guessed = "Estimating duration from bitrate" in said
    contradicted = "filesize and duration do not match" in said  # ffprobe has seen itself that something is missing
    stated = of_sound is not None or (of_file is not None and only_sound)
    return of_sound or of_file, contradicted or (stated and not guessed)
