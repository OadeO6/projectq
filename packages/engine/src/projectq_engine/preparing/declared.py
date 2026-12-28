"""What a file says of its own sound, before any of it is decoded."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from projectq_engine.failure import refused
from projectq_engine.preparing import tools
from projectq_engine.preparing.mp4 import Edit, sound_track


@dataclass(frozen=True)
class Declared:
    sound: tools.Sound
    """The one of its sounds that the rest is about."""
    seconds: float | None
    """How long it should be. Of many files this is a guess, and may be wrong several times over."""
    reliable: bool
    """The file states this length, and of this very sound: it is no guess, nor the length of a video around it."""
    edit: Edit | None
    clocked: bool
    """Each packet says when it is played. An MP3, or AAC by itself, has no clock."""


_CLOCKED = ("mp4", "matroska", "ogg")


def look(file: Path) -> Declared:
    """Refuses what holds no sound."""
    found, said = tools.probe(file)
    streams = [] if found is None else found.get("streams", [])
    if found is not None and not streams:
        raise refused("not_audio", said[-300:])
    if streams and not any(s.get("codec_type") == "audio" for s in streams):
        raise refused("no_audio_stream")
    sound = tools.heard(file, streams)
    seconds, reliable = _length(sound, streams, (found or {}).get("format", {}), said)

    track = sound_track(file, sound.number, sound.of)
    edit = track.edit(sound.rate) if track else None
    if edit:
        seconds = edit.seconds
    elif track and not track.edits:
        seconds = track.seconds or seconds
    form = (found or {}).get("format", {}).get("format_name", "")
    return Declared(sound, seconds, reliable, edit, clocked=any(own in form.split(",") for own in _CLOCKED))


def _length(
    sound: tools.Sound, streams: list[dict[str, Any]], whole: dict[str, Any], said: str
) -> tuple[float | None, bool]:
    """What ffprobe says of the length, and whether it has that from the file."""
    own: dict[str, Any] = next((s for s in streams if s["index"] == sound.stream), {})
    of_sound, of_file = (float(of["duration"]) if "duration" in of else None for of in (own, whole))
    guessed = "Estimating duration from bitrate" in said
    contradicted = "filesize and duration do not match" in said  # ffprobe has seen itself that something is missing
    only_sound = all(s.get("codec_type") == "audio" for s in streams)
    stated = of_sound is not None or (of_file is not None and only_sound)
    return of_sound or of_file, contradicted or (stated and not guessed)
