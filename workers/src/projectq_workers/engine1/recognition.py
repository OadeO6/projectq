"""What engine1-fork writes, as a Recognition: the conversion of spikes/recognition-format/recognition.py, tested there
on 707 real results. Only what came from the sound is kept (record 0011).

The only place where this is done: the comparison of the engines (tests/parity) uses it too. It moves there when the
engine package has taken engine1-fork's place in the workers."""

from typing import Any

from projectq_contracts.recognition import Recognition

TEXT = {"edition": "tanzil uthmani 1.1", "checksum": "aa0bf9278a17"}
"""data/quran/tanzil-uthmani-1.1.txt. Its word numbers are the engine's (record 0012)."""


ABOUT_THE_FILE = {"audio_shorter_than_declared", "audio_very_short", "stereo_out_of_phase"}
"""engine1-fork warns of these in its result. Here `prepare` says them of an upload (docs/system-design.md): another
upload with the same sound shares this Recognition, and they need not be true of it."""


def recognition(found: dict[str, Any], made_by: dict[str, str]) -> Recognition:
    words: list[dict[str, Any]] = []
    captions: list[dict[str, Any]] = []
    for segment in found["segments"]:
        refs = _refs(segment)
        if len(refs) != len(segment["words"]):
            raise ValueError(f"segment {segment['id']} has {len(refs)} words and {len(segment['words'])} times")
        caption = {"first": len(words), "last": len(words) + len(refs) - 1}
        caption |= {"start": _ms(segment["start"]), "end": _ms(segment["end"])}
        if segment.get("doubt"):
            caption["doubt"] = segment["doubt"]
        if segment.get("quoted"):
            caption["quoted"] = True
        captions.append(caption)
        for ref, (start, end) in zip(refs, segment["words"], strict=True):
            words.append({"ref": ref, "start": _ms(start), "end": _ms(end)})
    summary = found["summary"]
    return Recognition.model_validate(
        {
            "format": 1,
            "text": TEXT,
            "made_by": made_by,
            "duration": _ms(summary["duration"]),
            "sound": _ms(summary["sound_seconds"]),
            "unexplained": _ms(summary["unexplained_sound_seconds"]),
            "words": words,
            "captions": captions,
            "notes": [n for w in summary["warnings"] if w["code"] not in ABOUT_THE_FILE for n in _notes(w)],
        }
    )


def _ms(seconds: float) -> int:
    return round(seconds * 1000)


def _refs(segment: dict[str, Any]) -> list[str]:
    if segment["type"] != "verse":  # an opening formula
        return [f"{segment['type']}:{n}" for n in range(1, len(segment["words"]) + 1)]
    return [
        f"{part['surah']}:{part['ayah']}:{n}"
        for part in (segment, *segment.get("continues", []))
        for n in range(part["word_range"][0], part["word_range"][1] + 1)
    ]


def _notes(warning: dict[str, Any]) -> list[dict[str, Any]]:
    if "ranges" in warning:
        return [{"code": warning["code"], "start": _ms(a), "end": _ms(b)} for a, b in warning["ranges"]]
    note: dict[str, Any] = {"code": warning["code"]}
    if "from_s" in warning:
        note |= {"start": _ms(warning["from_s"]), "end": _ms(warning["to_s"])}
    if "voiced_s" in warning:
        note["voiced"] = _ms(warning["voiced_s"])
    if missing := warning.get("missing") or warning.get("words"):
        note["words"] = [":".join(map(str, word)) for word in missing]
    if "probably_recited" in warning:
        note["probably_recited"] = warning["probably_recited"]
    return [note]
