"""From what the engine found to what is kept of a recitation (docs/recognition-format.md): the names of the words for
their numbers, and whole milliseconds."""

from projectq_contracts.recognition import Cut, MadeBy, Note, Recognition, TextEdition
from projectq_contracts.recognition import Word as Said

from projectq_engine.listening.captions.captioned import Captioned
from projectq_engine.listening.captions.notes import Told
from projectq_engine.quran import EDITION, Quran


def recognised(found: Captioned, length: float, quran: Quran, made_by: MadeBy) -> Recognition:
    """length: of the recording, in seconds."""
    captions = found.captions
    words = [word for caption in captions for word in caption.words]
    breaks = [*(round(likely, 3) for likely in found.breaks), None] if words else []  # nothing follows the last word
    cuts, first = [], 0
    for caption in captions:
        last = first + len(caption.words) - 1
        times = {"start": _ms(caption.start), "end": _ms(caption.end)}
        cuts.append(Cut(first=first, last=last, doubt=caption.doubts or None, quoted=caption.quoted or None, **times))
        first = last + 1
    return Recognition(
        format=1,
        text=TextEdition(edition=EDITION, checksum=quran.checksum),
        made_by=made_by,
        duration=_ms(length),
        sound=_ms(found.sound),
        unexplained=_ms(found.unexplained),
        words=[
            Said(ref=quran.ref(word.number), start=_ms(word.start), end=_ms(word.end), break_=likely)
            for word, likely in zip(words, breaks, strict=True)
        ],
        captions=cuts,
        notes=[_note(told, quran) for told in found.notes],
    )


def _ms(seconds: float) -> int:
    """In steps of a hundredth: the sound is measured in no finer ones."""
    return round(round(float(seconds), 2) * 1000)


def _note(told: Told, quran: Quran) -> Note:
    start, end, voiced = (None if at is None else _ms(at) for at in (told.start, told.end, told.voiced))
    words = [quran.ref(number) for number in told.words] or None
    return Note(
        code=told.code, start=start, end=end, voiced=voiced, words=words, probably_recited=told.probably_recited
    )
