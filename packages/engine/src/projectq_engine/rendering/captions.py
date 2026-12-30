"""The third of the engine's calls: a Recognition and a Source to captions."""

from typing import Any

from projectq_contracts.captions import Caption as Shown
from projectq_contracts.captions import Captions
from projectq_contracts.recognition import Cut, Recognition

from projectq_engine.failure import EngineError, refused, trouble
from projectq_engine.quran import Quran, Verse
from projectq_engine.rendering.passes import Caption, Part, caption_texts
from projectq_engine.rendering.sources import Source

ARABIC_CREDIT = "Quran text: Tanzil Project, tanzil.net"
"""Tanzil asks for it wherever the text is shown (docs/licences.md)."""
ASK_FOR_REVIEW = {
    "correction_failed",
    "mostly_unexplained",
    "no_recitation_found",
    "sound_not_captioned",
    "third_ear_skipped_low_memory",
    "verse_open_end",
    "verse_open_start",
    "words_inferred",
    "words_missing",
}
"""Notes that say that a caption may be missing or wrong. The others only inform. What `prepare` says of an uploaded
file is no note: it need not be true of the next file with the same sound."""


def render(recognition: Recognition, source: Source) -> Captions:
    """The captions of what was recited, in one translation: all of a caption file but who made it (docs/engine.md).

    Raises EngineError. Only what this machine has no memory for is worth another try.
    """
    try:
        return _render(recognition, source)
    except EngineError:
        raise
    except (MemoryError, OSError) as error:
        raise trouble(f"{type(error).__name__}: {error}") from error
    except Exception as error:  # the Recognition is not one, or a mistake of ours: both are there at the next try too
        raise refused("render_failed", f"{type(error).__name__}: {error}") from error


def _render(recognition: Recognition, source: Source) -> Captions:
    quran = source.shared.quran
    if recognition.text.checksum != source.shared.checksum:  # its word numbers are those of another text
        raise refused("render_failed", f"heard with another text: {recognition.text.edition}")
    numbers = [quran.number(word.ref) for word in recognition.words]
    said = [numbers[cut.first : cut.last + 1] for cut in recognition.captions]
    parts = [_parts(quran, words) for words in said]
    texts = caption_texts(source, parts)
    captions: list[Shown] = []
    before: list[range] = []
    """The words of the captions so far, from the first to the last of each."""
    ayahs: dict[int, list[int]] = {}
    for cut, words, caption, text in zip(recognition.captions, said, parts, texts, strict=True):
        shown: dict[str, Any] = _uncertain(cut)
        if caption:
            shown["verses"] = [_verse(part) for part in caption]
            shown["arabic"] = " ".join(quran.shown[word] for word in words)
            shown["text"] = text
            if any(words[0] in others for others in before):
                shown["repeated"] = True
            before.append(range(words[0], words[-1] + 1))
            for (surah, ayah), _ in caption:
                ayahs.setdefault(surah, []).append(ayah)
        else:
            shown["formula"] = name = quran.formula_of(words[0])
            if name == "basmala":  # shown whole, and as the verse that it is
                words = list(quran.numbers((1, 1)))
            shown["arabic"] = " ".join(quran.shown[word] for word in words)
            shown["text"] = source.formulas[name]
        times = recognition.words[cut.first : cut.last + 1]
        captions.append(Shown(start=cut.start, end=cut.end, words=[[word.start, word.end] for word in times], **shown))
    recited = sum(cut.end - cut.start for cut in recognition.captions)
    reasons = {note.code for note in recognition.notes} & ASK_FOR_REVIEW
    if any(cut.doubt for cut in recognition.captions):
        reasons.add("low_confidence")
    return Captions.model_validate(
        {
            "duration": recognition.duration,
            "source": source.named,
            "arabic_credit": ARABIC_CREDIT,
            "captions": captions,
            "surahs": [
                {"surah": surah, "name": source.shared.surahs[str(surah)], "ayahs": [min(found), max(found)]}
                for surah, found in ayahs.items()
            ],
            "recitation_percent": round(min(100.0, 100 * recited / recognition.duration), 1)
            if recognition.duration
            else 0.0,
            "review": {"needed": bool(reasons), "reasons": sorted(reasons)},
        }
    )


def _uncertain(cut: Cut) -> dict[str, Any]:
    return {name: True for name, on in (("uncertain", cut.doubt), ("quoted", cut.quoted)) if on}


def _verse(part: Part) -> dict[str, Any]:
    (surah, ayah), words = part
    return {"surah": surah, "ayah": ayah, "words": [words.start + 1, words.stop]}


def _parts(quran: Quran, numbers: list[int]) -> Caption:
    """The words of a caption, divided where they leave a verse or leave out a word. A formula has no parts."""
    if quran.is_formula(numbers[0]):
        return []
    parts: list[Part] = []
    for number in numbers:
        verse: Verse = quran.verse(number)
        place = number - quran.start[verse]
        if parts and parts[-1].verse == verse and parts[-1].words.stop == place:
            parts[-1] = Part(verse, range(parts[-1].words.start, place + 1))
        else:
            parts.append(Part(verse, range(place, place + 1)))
    return parts
