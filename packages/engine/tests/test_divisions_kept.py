"""Small recitations made by chance, and the captions that render gave them at the time when its captions of real
recordings were engine1-fork's in every Source (plans/README.md, M3 step 5). They tell whoever changes a rule in
rendering/ of it, within seconds: each was kept because, of hundreds of small changes to the code, it was the first to
notice one. What the rules are for says test_dividing.py, which also has the few that no such recitation meets.

When a change is meant, and `python -m tests.parity captions` has shown what it does to real captions, the file is
written anew: `python packages/engine/tests/test_divisions_kept.py`, with packages/engine/tests in PYTHONPATH.
"""

import json
from itertools import accumulate
from pathlib import Path
from random import Random
from typing import Any

import pytest
from projectq_engine.quran import Verse
from projectq_engine.rendering.passes import Caption, Part, caption_texts
from projectq_engine.rendering.sources import Known
from verses import Made, verse

KEPT = Path(__file__).with_name("divisions_kept.json")
CONTENT = ["say", "Lord", "mercy", "glory", "morning", "up", "earth", "sun", "praise"]
WORDS = [*CONTENT, *CONTENT, "the", "of", "and", "it", "with", "them", "but", "who", "ko", "hai", "ne", "mein"]
MARKS = ["\u2014", ".", "\u201d", "(", ")", "?", "-"]
ENDS = [*[""] * 12, ",", ",", ",", ".", ".", "!", ")", ".)", "»", ".»", ",)", ".\u201d", "-", "]"]


def by_chance(seed: int) -> tuple[dict[Verse, Known], list[Caption]]:
    """One verse or two, and the captions of a recitation of them."""
    chance = Random(seed)
    verses = {(1, n + 1): _verse(chance) for n in range(chance.choice([1, 1, 2]))}
    captions: list[Caption] = []
    for name, known in verses.items():
        for _ in range(chance.choice([1, 1, 2, 3])):
            captions += _pass(chance, name, len(known.ends))
            if chance.random() < 0.2:
                captions.append([])  # a formula
    if len(verses) == 2 and chance.random() < 0.7:  # one that goes on from the first into the second
        first, second = (len(known.ends) for known in verses.values())
        crossing = [Part((1, 1), range(chance.randrange(first), first))]
        crossing.append(Part((1, 2), range(chance.randrange(second) + 1)))
        captions.insert(chance.randrange(len(captions) + 1), crossing)
    return verses, captions


def _pass(chance: Random, name: Verse, count: int) -> list[Caption]:
    found: list[Caption] = []
    at = chance.choice([0, 0, 0, chance.randrange(count)])
    while at < count:
        end = min(count, at + chance.choice([1, 1, 2, 2, 3, 5]))
        found.append([Part(name, range(at, end))])
        at = end + chance.choice([0, 0, 0, 0, 1])
        if chance.random() < 0.05:
            break
    return found


def _verse(chance: Random) -> Known:
    count = chance.randint(1, 7)
    size = chance.randint(max(1, count - 1), 4 * count + 2)
    written = []
    for n in range(size):
        if chance.random() < 0.08:
            token = chance.choice(MARKS)
        else:
            token = chance.choice([*[""] * 9, "(", "(", "«", "(«"]) + chance.choice(WORDS) + chance.choice(ENDS)
        home = round(n * count / size + chance.choice([-2, -1, -0.4, 0, 0, 0, 0.4, 1, 2]))
        written.append(f"{token}/{home}" if 0 <= home < count and chance.random() < 0.8 else token)
    known = verse(" ".join(written), count)

    def some(share: float, values: list[Any], other: Any) -> Any:
        return chance.choice(values) if chance.random() < share else other

    for row in known.explained:
        row[:] = [some(0.5, [-4.0, -1.0, 0.0, 0.1, 0.5, 1.0, 1.4, 1.5, 2.0, 2.6], value) for value in row]
    for row in known.through:
        row[:] = [some(0.4, [-0.5, 0.0, 0.4, 0.5, 0.6, 1.0, 2.0], value) for value in row]
    known.strength[1:size] = [some(0.3, [1, 2, 2], 0) for _ in range(size - 1)]
    known.joins[:] = [some(0.15, [True], False) for _ in known.joins]
    known.grammar[:] = [some(0.2, [True], False) for _ in known.grammar]
    known.object_of[:] = [some(0.2, [chance.randrange(size)], -1) for _ in known.object_of]
    known.leads[:] = [some(0.4, [1, 2], 0) for _ in known.leads]
    known.word_leads[:] = [some(0.4, [1, 2], 0) for _ in known.word_leads]
    known.often[:] = [some(0.2, [False], True) for _ in known.often]
    known.key[:] = [some(0.05, [0], key) for key in known.key]
    known.inner[:] = accumulate(chance.choice([0, 1, 1, 2, 4]) for _ in range(count))
    if chance.random() < 0.6:
        known.meaning[:] = [[chance.choice(known.key) for _ in range(chance.randint(0, 3))] for _ in known.meaning]
    return known


def texts(seed: int) -> list[str]:
    verses, captions = by_chance(seed)
    return caption_texts(Made(verses, quotes=[("«", "»")]), captions)


@pytest.mark.parametrize("seed", json.loads(KEPT.read_text(encoding="utf-8")).items(), ids=lambda one: one[0])
def test_as_it_was(seed: tuple[str, list[str]]) -> None:
    assert texts(int(seed[0])) == seed[1]


if __name__ == "__main__":
    kept = {seed: texts(int(seed)) for seed in json.loads(KEPT.read_text(encoding="utf-8"))}
    KEPT.write_text(json.dumps(kept, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
