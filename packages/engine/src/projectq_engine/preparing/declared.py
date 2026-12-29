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
    of_file: float | None
    """How long all of the file is, with its pictures, stated apart from when each piece is played. Only Matroska does
    that; an MP4 adds it up from its pieces, or forgets the silence between them. None: nobody knows."""
    edit: Edit | None
    begins: float | None
    """When the file begins, by its own clock. An edit list counts from 0, whatever comes first. None: its sound has no
    clock that is followed. An MP3, or AAC by itself, says nothing of when it is played."""
    chained: bool
    """An Ogg file: it may hold several recordings, each with a clock that begins anywhere. Nothing is put in for what
    it says, but it is told."""
    doubtful: bool
    """Its clock is not read with confidence, whatever it says: its pictures are so damaged that ffprobe gives up, an
    edit list has more in it than a silence and one stretch, or an Ogg has pictures, and its sound may begin late."""


_MATROSKA = "matroska"  # and WebM, which is one
_CLOCKED = ("mp4", _MATROSKA)


def look(file: Path) -> Declared:
    """Refuses what holds no sound."""
    found, said = tools.probe(file)
    streams = [] if found is None else found.get("streams", [])
    if found is not None and not streams:
        raise refused("not_audio", said[-300:])
    if streams and not any(s.get("codec_type") == "audio" for s in streams):
        raise refused("no_audio_stream")
    sound = tools.heard(file, streams)
    whole = (found or {}).get("format", {})
    guessed = "Estimating duration from bitrate" in said
    seconds, reliable = _length(sound, streams, whole, said, guessed)

    track = sound_track(file, sound.number, sound.of)
    edit = track.edit(sound.rate) if track else None
    if edit:
        seconds = edit.seconds
    elif track and not track.edits:
        seconds = track.seconds or seconds
    forms = whole.get("format_name", "").split(",")
    clocked = any(form in _CLOCKED for form in forms)
    begins = 0.0 if track and track.edits else float(whole.get("start_time", 0))
    of_file = _duration(whole) if _MATROSKA in forms and not guessed else None
    chained = "ogg" in forms
    doubtful = found is None or (track is not None and edit is None and track.plays) or (chained and sound.video)
    return Declared(sound, seconds, reliable, of_file, edit, begins if clocked else None, chained, doubtful)


def _length(
    sound: tools.Sound, streams: list[dict[str, Any]], whole: dict[str, Any], said: str, guessed: bool
) -> tuple[float | None, bool]:
    """What ffprobe says of the length, and whether it has that from the file."""
    own: dict[str, Any] = next((s for s in streams if s["index"] == sound.stream), {})
    of_sound, of_file = _duration(own), _duration(whole)
    contradicted = "filesize and duration do not match" in said  # ffprobe has seen itself that something is missing
    only_sound = all(s.get("codec_type") == "audio" for s in streams)
    stated = of_sound is not None or (of_file is not None and only_sound)
    return of_sound or of_file, contradicted or (stated and not guessed)


def _duration(of: dict[str, Any]) -> float | None:
    return float(of["duration"]) if "duration" in of else None
