"""What an engine gave for a recording, in the one form both are compared in: engine1-fork's through the conversion."""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from projectq_contracts.recognition import Recognition

from tests.parity.quran import TEXT

MADE_BY = {"engine": "0", "build": "6948987", "models": "engine1-fork", "mode": "cpu"}
ABOUT_THE_FILE = {"audio_shorter_than_declared", "audio_very_short", "stereo_out_of_phase"}
"""engine1-fork warns of these in its result. Here they are what `prepare` says of the file, not what was heard."""


Texts = dict[str, tuple[tuple[str, str], ...]]


@dataclass(frozen=True)
class Result:
    recognition: Recognition | None
    """None when the engine refused the file: then `error` says why."""
    error: str | None
    sound: str | None
    """The sha256 of the samples that were listened to. A file that could not be decoded has none."""
    warnings: frozenset[str]
    texts: Texts = field(default_factory=dict)
    """By Source, for each caption: its Arabic and its translation."""
    logprobs: Mapping[str, Path] = field(default_factory=dict)
    """What the main model gave for the `main` sound, when it ran, and for the `enhanced` copy, when one was made."""
    build: str = MADE_BY["build"]
    """The commit of the engine that made it."""

    def __post_init__(self) -> None:
        if (self.recognition is None) == (self.error is None):
            raise ValueError("a result is a recognition or an error, one of the two")
        if self.recognition and not self.sound:
            raise ValueError("a recognition without the hash of its sound")
        if not self.build or (self.recognition and self.recognition.made_by.build != self.build):
            raise ValueError(f"made by build {self.build!r}, and the recognition says something else")
        captions = len(self.recognition.captions) if self.recognition else 0
        if wrong := [source for source, texts in self.texts.items() if len(texts) != captions]:
            raise ValueError(f"{wrong}: not one text for each of the {captions} captions")


MAIN_NUMBERS, COPY_NUMBERS = "logprobs-main.npy", "logprobs-enhanced.npy"
"""What the main model gave for a recording, and for its clearer copy, beside a result of either engine."""
OWN, KEPT = "its own", "of the reference"
"""Whose numbers of the main model a result of the package was made from."""


def check_apart(reference: Path, new: Path) -> None:
    """A folder agrees with itself, whatever is in it."""
    if reference.resolve() == new.resolve():
        raise ValueError(f"{reference} is compared with itself")


def read(path: Path) -> Result:
    """`result.json` of a recording, as run_engine1.py writes it (`json`, `about`) or as a run of the package does:

    {"build": the engine's commit, "recognition": a Recognition | null, "error": a code | null, "sound": sha256 | null,
     "warnings": [codes], "texts": {source: [[arabic, translation], ...]}}

    and beside it, when the main model ran, logprobs-main.npy and logprobs-enhanced.npy.
    """
    document = json.loads(path.read_text(encoding="utf-8"))
    files = {"main": path.with_name(MAIN_NUMBERS), "enhanced": path.with_name(COPY_NUMBERS)}
    logprobs = {which: file for which, file in files.items() if file.exists()}
    if "json" in document:
        return from_engine1(document["json"], document["about"].get("sound"), logprobs)
    heard = document["recognition"]
    return Result(
        None if heard is None else Recognition.model_validate_json(json.dumps(heard)),
        document["error"],
        document["sound"],
        frozenset(document["warnings"]),
        {source: tuple((ar, text) for ar, text in texts) for source, texts in document["texts"].items()},
        logprobs,
        document["build"],
    )


def from_engine1(result: dict[str, Any], sound: str | None, logprobs: Mapping[str, Path] | None = None) -> Result:
    if "error" in result:
        return Result(None, result["error"]["code"], sound, frozenset())
    codes = {w["code"] for w in result["summary"]["warnings"]}
    recognition = Recognition.model_validate_json(json.dumps(recognition_of(result)))
    texts = {result["translation"]["id"]: tuple((s["ar"], s["en"]) for s in result["segments"])}
    return Result(recognition, None, sound, frozenset(codes & ABOUT_THE_FILE), texts, logprobs or {})


# The conversion of spikes/recognition-format/recognition.py, tested there on 707 results by turning them back.


def recognition_of(result: dict[str, Any]) -> dict[str, Any]:
    words: list[dict[str, Any]] = []
    captions: list[dict[str, Any]] = []
    for segment in result["segments"]:
        refs = _refs(segment)
        if len(refs) != len(segment["words"]):
            raise ValueError(f"caption {segment['id']}: {len(refs)} words and {len(segment['words'])} times")
        cut = {"first": len(words), "last": len(words) + len(refs) - 1}
        cut |= {"start": _ms(segment["start"]), "end": _ms(segment["end"])}
        cut |= {"doubt": segment["doubt"]} if segment.get("doubt") else {}
        cut |= {"quoted": True} if segment.get("quoted") else {}
        captions.append(cut)
        for ref, (start, end) in zip(refs, segment["words"], strict=True):
            words.append({"ref": ref, "start": _ms(start), "end": _ms(end)})
    summary = result["summary"]
    return {
        "format": 1,
        "text": {"edition": "tanzil uthmani 1.1", "checksum": hashlib.sha256(TEXT.read_bytes()).hexdigest()[:12]},
        "made_by": MADE_BY,
        "duration": _ms(summary["duration"]),
        "sound": _ms(summary["sound_seconds"]),
        "unexplained": _ms(summary["unexplained_sound_seconds"]),
        "words": words,
        "captions": captions,
        "notes": [n for w in summary["warnings"] if w["code"] not in ABOUT_THE_FILE for n in _notes(w)],
    }


def _ms(seconds: float) -> int:
    return round(seconds * 1000)


def _refs(segment: dict[str, Any]) -> list[str]:
    if segment["type"] != "verse":
        return [f"{segment['type']}:{n}" for n in range(1, len(segment["words"]) + 1)]
    return [
        f"{part['surah']}:{part['ayah']}:{word}"
        for part in [segment, *segment.get("continues", [])]
        for word in range(part["word_range"][0], part["word_range"][1] + 1)
    ]


def _notes(warning: dict[str, Any]) -> list[dict[str, Any]]:
    code = warning["code"]
    if "ranges" in warning:
        return [{"code": code, "start": _ms(a), "end": _ms(b)} for a, b in warning["ranges"]]
    note: dict[str, Any] = {"code": code}
    if "from_s" in warning:
        note |= {"start": _ms(warning["from_s"]), "end": _ms(warning["to_s"])}
    if "voiced_s" in warning:
        note["voiced"] = _ms(warning["voiced_s"])
    if words := warning.get("missing") or warning.get("words"):
        note["words"] = [":".join(map(str, word)) for word in words]
    if "probably_recited" in warning:
        note["probably_recited"] = warning["probably_recited"]
    return [note]
