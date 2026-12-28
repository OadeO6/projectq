"""What stands at the beginning of a recitation."""

from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.words import READ, UNITS, Word, in_time

_BY_READING = {READ, UNITS}
"""Words that are there because a model wrote them."""
_SOON, _AFTER_BASMALA = 1.5, 6.0
"""Seconds. No reason is known for the two."""


def without_lone_fatiha(words: list[Word], recording: Recording) -> list[Word]:
    """After a basmala the search goes on with the first surah, whose second verse begins `al-hamdu`. The names of
    letters that begin other surahs sound like that: `Ha-Mim` (41:1) was captioned so. Whoever recites the first surah
    says the next word too. So where it does not follow, the word stays only if both models that write words write it.
    """
    quran = recording.quran
    al_hamdu = quran.start[(1, 2)]
    recited = in_time(recording.recited(words))
    wrong = set()
    for n, word in enumerate(recited):
        after = recited[n + 1] if n + 1 < len(recited) else None
        if word.number != al_hamdu or word.by in _BY_READING:
            continue
        if after and after.number == al_hamdu + 1 and after.start - word.end <= _SOON:
            continue
        basmala = [w for w in recited[max(0, n - 5) : n] if quran.verse(w.number) == (1, 1)]
        if any(0 <= word.start - w.end <= _AFTER_BASMALA for w in basmala) and not recording.readings.are_written(
            [word.number], [word.number], word.start, word.end
        ):
            wrong.add(word)
    return [word for word in in_time(words) if word not in wrong]
