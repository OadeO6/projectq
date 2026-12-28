"""Finds a word that is only half read, at the edge of a unit of sound where there is room for one.

Three things must agree, none of which is enough by itself: sound that no word explains, letters in the text that are
left over there and resemble the word that should follow, and the main model, which finds its letters in that sound.
"""

from difflib import SequenceMatcher

from projectq_engine.listening.passes.recording import UNIT_PAUSE, Recording
from projectq_engine.listening.words import UNITS, Word, in_time

_SHORTEST_UNIT, _ROOM = 1.0, 0.45
_STANDS_OUT = 1.5
_FEWEST_READ = 6
"""Letters. No reason is known for the numbers up to here."""
_SAME, _RESEMBLES = 2, 0.5
"""Letters that must be the same, and the part of them. Of 36 places in 101 videos these limits took 7, all right."""
_LOOKED_AT = 4
"""Words from the edge on, of which the first that is found in the text says where its left over part begins."""


def with_half_read_words(words: list[Word], recording: Recording) -> list[Word]:
    found = in_time(words)
    for start, end in recording.flow.units(UNIT_PAUSE):
        if end - start < _SHORTEST_UNIT:
            continue
        for at_start in (True, False):
            inside = in_time(w for w in recording.recited(found) if w.start < end - 0.05 and w.end > start + 0.05)
            if not inside:
                break
            from_edge = inside if at_start else inside[::-1]
            edge = from_edge[0]
            room = (start, edge.start) if at_start else (edge.end, end)
            number = edge.number + (-1 if at_start else 1)
            if room[1] - room[0] < _ROOM or not 0 <= number < recording.quran.count:
                continue
            if not recording.quran.same_surah(number, edge.number):
                continue
            if any(word.number == number and word.start < end and word.end > start for word in inside):
                continue
            letters = recording.writing.letters(number)
            if len(letters) < 3:
                continue
            if recording.spots.between(recording.beside_formulas, *room, letters).stands_out < _STANDS_OUT:
                continue
            # By the reading model also where the second one would read better: with its fuller text more is left over,
            # and one word would fill a room in which a later pass finds several.
            text = recording.writing.letters_in(recording.readings.of_unit_by_reading_model((start, end))).tolist()
            if len(text) < _FEWEST_READ:
                continue
            others = [recording.writing.letters(word.number).tolist() for word in from_edge[:_LOOKED_AT]]
            left = _left_over(text, others, at_start)
            if len(left) < 2:
                continue
            blocks = SequenceMatcher(None, letters.tolist(), left, autojunk=False).get_matching_blocks()
            same = sum(block.size for block in blocks)
            if same >= _SAME and same / min(len(letters), len(left) + 1) >= _RESEMBLES:
                found.append(Word(number, round(room[0] + 0.02, 3), round(room[1] - 0.02, 3), UNITS))
    return in_time(found)


def _left_over(text: list[int], words: list[list[int]], at_start: bool) -> list[int]:
    """The letters of the text beyond the words, which are in the order from the edge on. None if no word is found."""
    skipped = 0
    for letters in words:
        if len(letters) >= 3:
            place = _place(text, letters, at_start)
            if place is not None:
                return text[: max(0, place - skipped)] if at_start else text[place + skipped :]
        skipped += len(letters)
    return []


def _place(text: list[int], letters: list[int], at_start: bool) -> int | None:
    """Where the first three letters in a row of a word stand that are in the text, or where the last three end."""
    seeds = [letters[n : n + 3] for n in range(len(letters) - 2)]
    places = range(len(text) - 2)
    for seed in seeds if at_start else reversed(seeds):
        for at in places if at_start else reversed(places):
            if text[at : at + 3] == seed:
                return at if at_start else at + 3
    return None
