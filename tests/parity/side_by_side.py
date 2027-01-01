"""Runs parts of engine1-fork beside the parts of the package that took their place, on the same input.

    nice -n 19 uv run python -m tests.parity.side_by_side REFERENCE MODELS WHAT [--times N] [--seed N] [--only NAME]...

`steps` shows that real recordings come out the same. This is for what it cannot show. WHAT is one of these:

    words        made-up words and pauses, through the rules for times and places, the passages, and the likely surah
    readings     two readings of a real recording with words lost and exchanged at random, through what makes one of
                 them, looks for whole verses, and takes words from a clearer copy
    search       the most likely way through each recording, from the reference's numbers and with pauses that are made
                 up: its state in every row. The recordings of --only, or else all of the fast set
    passes       such words, real numbers, and made-up answers of the models that write words, through each pass, and
                 what is left at last through the captions and the notes
    rounds       whole recordings from what the reference kept, up to the first words and then through each pass, for
                 what `steps` cannot compare: where engine1-fork listened twice it kept the second round only. All that
                 is measured of the sound is compared too, and the samples of a clearer copy. The recordings of
                 --only, or else those 21 of the fast set and two more with a clearer copy

Each pass of both engines gets the words that engine1-fork's pass before it left. So one that differs says nothing about
those after it.

No model runs. REFERENCE is the folder of the reference and MODELS the one that make_models.py makes. Nothing is written
into either. Ends with 1 when something differs, and with 3 when a part was tried and never changed anything: then its
input was no test of it. The same seed gives the same input.

To add a pass: its call goes into `frozen.PASSES`, and its name into `names.STEPS`.
"""

import argparse
import contextlib
import hashlib
import io
import json
import sys
import tempfile
import traceback
import zlib
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import soundfile
from projectq_engine import prepare
from projectq_engine.listening.captions.between import MEASURES
from projectq_engine.listening.captions.captioned import captioned
from projectq_engine.listening.decoding.again import Understood, added
from projectq_engine.listening.decoding.compared import Comparison
from projectq_engine.listening.decoding.first import FirstWords
from projectq_engine.listening.decoding.heard import Heard, Tables
from projectq_engine.listening.decoding.labels import place_phrases, place_verses, place_words
from projectq_engine.listening.decoding.prior import likely_verses
from projectq_engine.listening.decoding.search import Said, Stretch, best_way, network
from projectq_engine.listening.decoding.spotted import Spotting
from projectq_engine.listening.decoding.stretches import passages
from projectq_engine.listening.decoding.times import not_held_too_long, outside_pauses
from projectq_engine.listening.failures import Failures
from projectq_engine.listening.likelihood.evidence import Evidence
from projectq_engine.listening.likelihood.fit import Fit
from projectq_engine.listening.models import Numbers, OnPart
from projectq_engine.listening.models.together import heard_by_third
from projectq_engine.listening.passes.order import END, FIRST, LAST
from projectq_engine.listening.passes.recording import Recording as PassesRecording
from projectq_engine.listening.recited import passages_of, seed_of
from projectq_engine.listening.sound import RATE, Samples, read
from projectq_engine.listening.sound.flow import Flow
from projectq_engine.listening.sound.measured import Measured, measured
from projectq_engine.listening.spelling import everyday
from projectq_engine.listening.words import Given, Passage, Word, as_passages, in_time
from projectq_engine.listening.writing import ROW, Writing, spelled
from projectq_engine.quran import Quran, Verse

from tests.parity.frozen import PASSES as THEIR_PASSES
from tests.parity.frozen import Frozen, Round, StoodIn, Theirs, before_passes, first_round, stand_in, words_of
from tests.parity.frozen import captions as their_captions
from tests.parity.frozen import passages as their_passages
from tests.parity.kept import Kept, NotKept
from tests.parity.made_up import MadeUp, Timed
from tests.parity.names import FOUND_BY, STEPS, Traced, apart, traced
from tests.parity.prepared import LONGEST
from tests.parity.recordings import Recording, fast_set
from tests.parity.results import COPY_NUMBERS, MAIN_NUMBERS
from tests.parity.run_engine1 import NOT_DONE
from tests.parity.switches import start_clean

_SHOWN = 6
"""Differences of a kind that are printed."""


def _missing(among: list[Any], those: list[Any]) -> list[Any]:
    """Those that are not among these."""
    return [one for one in those if one not in among]


class Tally:
    def __init__(self) -> None:
        self.tried, self.changed, self.differ = Counter[str](), Counter[str](), Counter[str]()
        self.not_tried = Counter[str]()

    def hold(self, what: str, theirs: Any, ours: Any, before: Any, given: Any = "") -> None:
        """Compares what the two made of the same. before: what it was before, to see whether they did anything."""
        self.tried[what] += 1
        self.changed[what] += theirs != before
        if theirs != ours:
            self.differ[what] += 1
            if self.differ[what] <= _SHOWN:
                shown = {"given": given, "engine1-fork": theirs, "here": ours}
                if isinstance(theirs, list) and isinstance(ours, list):
                    shown |= {"engine1-fork": _missing(ours, theirs), "here": _missing(theirs, ours)}
                print(f"{what} DIFFERS", *(f"  {name}: {str(it)[:900]}" for name, it in shown.items()), sep="\n")
                sys.stdout.flush()

    def left_out(self, what: str, why: str) -> None:
        """It could not be compared, which is no difference. It is said, so that nobody takes it for the same."""
        self.not_tried[what] += 1
        print(f"{what} is not compared: {why}", flush=True)

    def failed(self, what: str) -> None:
        """One of the two did not come to an end."""
        self.tried[what] += 1
        self.differ[what] += 1

    def answer(self) -> int:
        for what, tried in self.tried.items():
            print(f"{what}: {tried} tried, {self.changed[what]} of them changed by it, {self.differ[what]} differ")
        for what, times in self.not_tried.items():
            print(f"{what}: {times} times not compared, see above")
        if self.differ or not self.tried:
            return 1
        return NOT_DONE if len(+self.changed) < len(self.tried) else 0


class Beside:
    def __init__(self, reference: Path, models: Path, seed: int) -> None:
        self.reference, self.frozen, self.tally = reference, Frozen(reference / "tree"), Tally()
        self.quran = Quran(models / "quran.txt")
        self.writing = Writing(self.quran, models / "main/vocab.json", models / "spelling.json")
        self._models = models
        self.fit = Fit(self.writing.stream)
        self.made_up = MadeUp(self.quran, self.writing, seed)

    @cached_property
    def tables(self) -> Tables:
        return Tables(self.quran, self.writing, self.read_as)

    @cached_property
    def facts(self) -> dict[str, Callable[[int], Any]]:
        """What `Phrasing` knows of the words. The verbs with their subjects are engine1-fork's own, as it reads them
        from its table."""
        known = json.loads((self._models / "words.json").read_text(encoding="utf-8"))
        bound, quran = self.frozen.morph.tight_pairs(), self.quran

        def digit(number: int, of_verse: Callable[[str], str]) -> str:
            surah, ayah, word = quran.places[number]
            return "0" if quran.is_formula(number) else of_verse(f"{surah}:{ayah}")[word - 1 : word]

        return {
            "punctuation": lambda number: int(digit(number, lambda verse: known[verse][0])),
            "has_english": lambda number: digit(number, lambda verse: known[verse][1]) == "0",
            "is_bound": lambda number: digit(number, bound.__getitem__) == "B",
        }

    @cached_property
    def read_as(self) -> list[str]:
        return spelled(self.quran, self._models / "read_as.json")

    @cached_property
    def heard(self) -> list[str]:
        """The recordings of the fast set of which the reference kept the main model's numbers."""
        return [r.name for r in fast_set() if (self.reference / "results" / r.name / MAIN_NUMBERS).exists()]

    def first_words(self, name: str) -> list[Timed]:
        """Of the reference. For a recording that it listened to twice, those of the second round."""
        passes = json.loads((self.reference / "results" / name / "passes.json").read_text(encoding="utf-8"))
        return sorted(((n, start, end) for n, start, end, _ in passes["trace"][0][1]), key=lambda word: word[1])

    def flows(self, seconds: float) -> tuple[Any, Flow]:
        level = self.made_up.loudness(seconds)
        pitch, steadiness = self.made_up.held(len(level))
        return self.frozen.voiceflow.VoiceFlow(level, pitch), Flow(Measured(level, pitch, steadiness))

    def theirs(self, words: Iterable[Timed]) -> Theirs:
        return [{"g": n, "start": start, "end": end, "id": self.frozen.qtext.WORDS[n]} for n, start, end in words]


def _timed(words: Iterable[Any]) -> list[Timed]:
    """Of either engine."""
    return [
        (w.number, w.start, w.end) if isinstance(w, Word) else (int(w["g"]), float(w["start"]), float(w["end"]))
        for w in words
    ]


def _words(words: Iterable[Timed]) -> list[Word]:
    return [Word(*word) for word in words]


# Made-up words


def words(b: Beside) -> None:
    frozen, quran, tally = b.frozen, b.quran, b.tally
    said = b.made_up.recitation()
    seconds = max(end for _, _, end in said) + 2
    their_flow, our_flow = b.flows(seconds)

    before = sorted(said, key=lambda word: word[1])
    theirs: Theirs = frozen.repair.cap_holds(frozen.repair.clamp_pauses(b.theirs(before), their_flow))
    ours = not_held_too_long(outside_pauses(_words(before), our_flow, quran), quran, b.writing)
    tally.hold("the times of words", _timed(theirs), _timed(ours), before, said)

    rules: list[tuple[str, Callable[[], object], Callable[[], object]]] = [
        (
            "the places of verses",
            lambda: frozen.twins.relabel(sorted(theirs, key=lambda word: float(word["start"]))),
            lambda: place_verses(ours, quran),
        ),
        (
            "the places of words",
            lambda: frozen.repair.relabel_orphans(theirs),
            lambda: place_words(ours, quran, b.writing),
        ),
        (
            "the places of phrases",
            lambda: frozen.repair.relabel_chains(theirs),
            lambda: place_phrases(ours, quran, b.writing),
        ),
    ]
    for what, their_rule, our_rule in rules:
        before = _timed(theirs)
        their_rule()
        our_rule()
        tally.hold(what, _timed(theirs), _timed(ours), before, said)

    parts = b.made_up.passages(said)
    verses = frozen.analysis2.surah_prior_verses({"spans": [{"words": b.theirs(part)} for part in parts]}, seconds)
    found = likely_verses([Passage(_words(part)) for part in parts], seconds, quran)
    tally.hold("the likely surah", verses or [], found, [], said)

    stretches = [
        [(number, int(start / ROW), max(int(start / ROW), int(end / ROW))) for number, start, end in part]
        for part in parts
    ]
    their_stretches = [
        {"words": [{"g": n, "f0": first, "f1": last} for n, first, last in s], "f0": s[0][1], "f1": s[-1][2]}
        for s in stretches
    ]
    our_stretches = [Stretch([Said(*word) for word in s], s[0][1], s[-1][2]) for s in stretches]
    tally.hold(
        "the passages",
        [[tuple(word) for word in part] for part in frozen.analysis2.clean2(their_stretches, their_flow)],
        [_timed(part.words) for part in passages(our_stretches, our_flow, quran)],
        [[(n, first * ROW, (last + 1) * ROW) for n, first, last in s] for s in stretches],
        said,
    )


# Misheard readings of real recordings

_LENGTH = 60.0
"""Seconds of a recording that are used."""


@dataclass
class _Scene:
    """A minute of a real recording, heard a little worse, with pauses that are made up."""

    where: str
    recited: list[Timed]
    verses: list[Verse]
    """Of the surah that most of it is from."""
    numbers: Numbers
    second: Numbers
    third: Numbers
    their_flow: Any
    our_flow: Flow


def _scene(b: Beside, with_formula: bool = False) -> _Scene:
    """One in which enough is recited. with_formula: and the basmala or the isti'adha is said."""
    quran, made_up = b.quran, b.made_up
    while True:
        name = made_up.random.choice(b.heard)
        numbers: Numbers = np.load(b.reference / "results" / name / MAIN_NUMBERS, mmap_mode="r")
        row = made_up.random.randrange(max(1, len(numbers) - round(_LENGTH / ROW)))
        if with_formula:
            formulas = [int(start / ROW) for number, start, _ in b.first_words(name) if quran.is_formula(number)]
            if not formulas:
                continue
            row = max(0, made_up.random.choice(formulas) - made_up.random.randrange(round(_LENGTH / ROW)))
        since = row * ROW
        numbers = np.array(numbers[row : row + round(_LENGTH / ROW)])
        recited = [(n, start - since, end - since) for n, start, end in b.first_words(name)]
        recited = [word for word in recited if word[1] >= 0 and word[2] <= _LENGTH]
        surahs = Counter(quran.verse(number)[0] for number, _, _ in recited if not quran.is_formula(number))
        if len(recited) >= 6 and surahs:
            break
    surah = surahs.most_common(1)[0][0]
    ayahs = [quran.verse(number)[1] for number, _, _ in recited if quran.verse(number)[0] == surah]
    first, last = min(ayahs) - made_up.random.randrange(4), max(ayahs) + made_up.random.randrange(4)
    verses = [(surah, ayah) for ayah in range(first, last + 1) if (surah, ayah) in quran.start]
    second = made_up.disturbed(numbers)
    where = f"{name} from {since:.2f} s"
    third = made_up.disturbed(numbers)
    heard = made_up.dull(numbers)
    return _Scene(where, recited, verses, heard, second, third, *b.flows(len(numbers) * ROW))


def readings(b: Beside) -> None:
    frozen, quran, made_up, tally = b.frozen, b.quran, b.made_up, b.tally
    scene = _scene(b)
    where, recited, verses, numbers = scene.where, scene.recited, scene.verses, scene.numbers
    their_flow, our_flow = scene.their_flow, scene.our_flow
    with_or_without: list[Callable[[], Numbers] | None] = [None, lambda: scene.second]
    second = made_up.random.choice(with_or_without)
    evidence = Evidence(b.fit, numbers, second)

    def misheard(how_much: Sequence[float]) -> list[list[Timed]]:
        parts = made_up.passages(made_up.misheard(recited, made_up.random.choice(how_much)))
        return sorted(parts, key=lambda part: part[0][1])  # as both engines always have them

    theirs: dict[str, Any]
    free, bound = misheard([0, 0.1, 0.3, 0.6]), misheard([0, 0.1, 0.3])
    if free:
        theirs = {"spans": [{"words": b.theirs(part)} for part in free], "vf": their_flow}
        other = {"spans": [{"words": b.theirs(part)} for part in bound]}
        frozen.analysis2.arbitrate_prior(theirs, other, numbers, verses, second)
        comparison = Comparison(verses, evidence, our_flow, quran, b.writing)
        ours, only_bound = comparison.one_reading(_passages(free), _passages(bound))
        fragments = [word for span in theirs["spans"] for word in span["words"] if word.get("pf")]
        said = [word for passage in ours for word in passage.words if word in only_bound]
        both = [*_of_spans(theirs), _timed(fragments)], [*_of_passages(ours), _timed(said)]
        tally.hold("one reading of two", *both, [*free, []], where)

        before = _of_spans(theirs)
        frozen.analysis2.spot_prior(theirs, numbers, verses, second)
        ours = Spotting(verses, evidence, our_flow, quran, b.writing).with_verses(ours, only_bound)
        tally.hold("whole verses", _of_spans(theirs), _of_passages(ours), before, where)

    few, clearer = misheard([0.8]), misheard([0.1])
    known = made_up.random.choice([verses, []])
    if few:
        theirs = {"spans": [{"words": b.theirs(part)} for part in few], "vf": their_flow, "ear": second}
        copy = {"spans": [{"words": b.theirs(part)} for part in clearer]}
        state = {"talk": False, "enh": (numbers, copy)}
        with contextlib.redirect_stderr(io.StringIO()):  # it says each time what it did
            frozen.analysis2._enhance_fill(theirs, where, numbers, None, None, known, state)
        ours = _passages(few)
        too_little = Understood(ours, known, [], our_flow, quran).too_little()
        tally.hold("was it understood", theirs["failing"], too_little, False, where)
        if too_little:
            ours = added(ours, _passages(clearer), known, evidence, our_flow, quran, b.writing)
        tally.hold("words of a clearer copy", _of_spans(theirs), _of_passages(ours), few, where)


def _passages(parts: Iterable[Iterable[Timed]]) -> list[Passage]:
    return [Passage(_words(part)) for part in parts]


def _of_passages(found: Iterable[Passage]) -> list[list[Timed]]:
    return [_timed(passage.words) for passage in found]


def _of_spans(analysis: dict[str, Any]) -> list[list[Timed]]:
    return [_timed(span["words"]) for span in analysis["spans"]]


# The search


def search(b: Beside, name: str) -> None:
    """Among the verses that the package would look among. How these are found is for `readings` and `rounds`."""
    numbers: Numbers = np.load(b.reference / "results" / name / MAIN_NUMBERS)
    their_flow, our_flow = b.flows(len(numbers) * ROW)
    heard = Heard(b.tables, np.zeros(0, np.float32), numbers, our_flow)
    verses, analysis = heard.verses(), b.frozen.analysis2
    theirs = b.frozen.qdecode4.decode(
        b.frozen.qdecode2.Sub(verses), heard.beside_formulas, analysis.pause_mask(their_flow, len(numbers))
    )
    ours = best_way(network(b.quran, b.writing, verses), b.writing, heard.beside_formulas, heard.paused())
    states = [np.maximum(way, -1) for way in (theirs, ours)]  # engine1-fork writes -2 before the first way begins
    where = np.flatnonzero(states[0] != states[1])[:9].tolist()
    shown = [(len(way), [int(way[row]) for row in where]) for way in states]
    inside = int((states[0] >= 0).sum())
    b.tally.hold("the way in every row", shown[0], shown[1], shown[0] if not inside else None, f"{name}, rows {where}")


# Each pass


_FINDERS = {theirs: ours for ours, theirs in FOUND_BY.items()}


def _as_ours(theirs: Theirs) -> list[Word]:
    """With what the words that whole units added took from others (`Given`), and whether a breath is inside a word."""
    given = {
        r["tag"]: Given(tuple(r["old"]), tuple(r["new"]), r["side"] == "head")
        for w in theirs
        for r in w.get("u_rec", [])
    }
    return [
        Word(
            int(w["g"]),
            float(w["start"]),
            float(w["end"]),
            _FINDERS.get(str(w.get("src", "q")), str(w.get("src", "q"))),
            given.get(w.get("u_tag")),
            tuple(given[r["tag"]] for r in w.get("u_rec", [])),
            bool(w.get("span_ok")),
        )
        for w in theirs
    ]


def _for_later(words: Iterable[Word]) -> list[Any]:
    """What no time shows, and a later pass goes by: the time that a word gave and took, and a breath inside it. What
    was taken from a word that is gone says nothing any more."""
    words = list(words)
    there = {given for word in words for given in word.gave}

    def said(given: Given | None) -> tuple[Any, ...]:
        return (given.before, given.after, given.at_start) if given in there and given else ()

    left = [(w.number, w.start, [said(given) for given in w.gave], said(w.took), w.breathes) for w in words]
    return sorted(one for one in left if any(one[2:]))


def _through_passes(b: Beside, first: Round, models: StoodIn, recording: PassesRecording, where: str) -> None:
    with tempfile.TemporaryDirectory() as folder:  # one pass of engine1-fork reads the sound itself
        first.analysis["file"] = f"{folder}/sound.wav"
        soundfile.write(first.analysis["file"], recording.sound, RATE, subtype="FLOAT")
        words = _through_each_pass(b, first, models, recording, where)
        _captions(b, first, _the_passages(b, first, words, recording, where), recording, where)


LEFT = "what is left for later passes"


def _through_each_pass(b: Beside, first: Round, models: StoodIn, recording: PassesRecording, where: str) -> Theirs:
    ours_by_name = {STEPS[one.__name__]: one for one in [*FIRST, *LAST, *END]}
    ours_by_name["clamp"] = lambda words, on: outside_pauses(words, on.flow, on.quran)
    theirs = first.words
    for name, their_pass in THEIR_PASSES.items():
        before, given = words_of(theirs), _as_ours(theirs)
        given_before = _for_later(given)
        try:
            numbers = np.asarray(first.analysis["lpq"])
            theirs = their_pass(b.frozen.repair, first.analysis, numbers, theirs, first.key)
            if models.failed:
                raise models.failed[0]
            ours = ours_by_name[name](in_time(given), recording)
        except NotKept as e:
            b.tally.left_out(name, f"{where}: {e}")
            models.failed.clear()
            continue
        found = sorted((word.number, word.start, word.end, FOUND_BY.get(word.by, word.by)) for word in ours)
        b.tally.hold(name, words_of(theirs), found, before, where)
        later = _for_later(_as_ours(theirs)), _for_later(ours)
        b.tally.hold(LEFT, *later, given_before, f"{where}, {name}")
    return theirs


def _the_passages(b: Beside, first: Round, words: Theirs, recording: PassesRecording, where: str) -> list[list[Timed]]:
    given = _as_ours(words)
    were = [_timed(passage.words) for passage in as_passages(given, b.quran)]
    failures = Failures()
    here = [_timed(passage.words) for passage in passages_of(given, recording, failures)]
    there = [_timed(one) for one in their_passages(b.frozen, first.analysis, words)]
    b.tally.hold("the passages", there, failures.of or here, were, where)
    return there


def _captions(b: Beside, first: Round, passages: list[list[Timed]], recording: PassesRecording, where: str) -> None:
    """What both make of the same passages, words that were put in, and chances that a phrase ends."""
    draw = b.made_up.random

    def noted(taken: float) -> list[Timed]:
        return [word for passage in passages for word in passage if draw.random() < taken]

    recording.inferred, recording.left_out = noted(0.05), noted(0.05)
    analysis = first.analysis | {"inferred": recording.inferred, "skipped": recording.left_out}
    chances = np.array([draw.choice([0.02, 0.1, 0.3, 0.45, 0.6, 0.97]) for _ in range(sum(map(len, passages)))])
    theirs = their_captions(b.frozen, analysis, first.key, lambda count: chances[:count])
    measured = np.zeros((0, len(MEASURES)))

    def likely(measures: Any) -> Any:
        nonlocal measured
        measured = np.nan_to_num(measures)
        return chances[: len(measures)]

    phrasing: Any = SimpleNamespace(trees=SimpleNamespace(likely=likely), **b.facts)
    ours = captioned([Passage(_words(passage)) for passage in passages], recording, phrasing, Failures())
    if len(theirs.measures):
        differ: list[Any] = [measured.shape]
        if theirs.measures.shape == measured.shape:
            places = [(int(row), int(at)) for row, at in np.argwhere(theirs.measures != measured)]
            differ = [(row, MEASURES[at], theirs.measures[row, at], measured[row, at]) for row, at in places]
        b.tally.hold("between two words", [], differ, None, where)
    captions = [
        (
            [word.number for word in one.words],
            [[word.start, word.end] for word in one.words],
            *(one.start, one.end, one.doubts, one.quoted),
        )
        for one in ours.captions
    ]
    b.tally.hold("the captions", theirs.captions, captions, [], where)
    b.tally.hold("where captions may end", theirs.breaks, ours.breaks, [], where)
    summary = theirs.summary
    sounds = [(summary["sound_seconds"], summary["unexplained_sound_seconds"])]
    notes = [*sounds, *(note for warning in summary["warnings"] for note in _their_notes(warning))]
    told = [
        (
            one.code,
            *map(_hundredths, (one.start, one.end, one.voiced)),
            _named(one.words, b.quran),
            one.probably_recited,
        )
        for one in ours.notes
    ]
    b.tally.hold("the notes", notes, [(_hundredths(ours.sound), _hundredths(ours.unexplained)), *told], sounds, where)


def _hundredths(seconds: float | None) -> float | None:
    return None if seconds is None else round(seconds, 2)


def _named(words: Iterable[int], quran: Quran) -> list[list[int]]:
    places = [quran.places[number] for number in words]
    return [[place.surah, place.ayah, place.word] for place in places]


def _their_notes(warning: dict[str, Any]) -> list[tuple[Any, ...]]:
    code, words = warning["code"], warning.get("missing") or warning.get("words") or []
    if "ranges" in warning:
        return [(code, start, end, None, [], None) for start, end in warning["ranges"]]
    seconds = (warning.get(name) for name in ("from_s", "to_s", "voiced_s"))
    return [(code, *seconds, words, warning.get("probably_recited"))]


@dataclass(frozen=True)
class _MadeUpModels:
    text: Callable[[float, float, str], str]
    numbers: Numbers
    of_third: Numbers
    likelihood: Callable[[float, float, str, str], float]

    def main(self, on_part: OnPart) -> Numbers:
        raise AssertionError("no pass asks the main model again")

    def of_copy(self, copy: Samples) -> Numbers:
        raise AssertionError("no pass asks for a clearer copy")

    def second(self) -> Numbers:
        return self.numbers

    def third(self, start: float, end: float) -> tuple[Numbers, float]:
        since, until = heard_by_third(start, end)
        return self.of_third[round(since / ROW) : round(until / ROW)], since

    def read(self, start: float, end: float, ways: int) -> str:
        return self.text(start, end, f"reading with {ways}")

    def read_whole(self, start: float, end: float, ways: int) -> tuple[str, str]:
        plain = self.read(start, end, ways)
        whole = self.text(start, end, "as a whole")
        return plain, whole if len(whole) > len(plain) else plain

    def likely(
        self, start: float, end: float, texts: Sequence[str], after: str = "", backwards: bool = False
    ) -> list[float]:
        return [self.likelihood(start, end, "" if backwards else text, f"{text} {after}") for text in texts]

    def read_by_second(self, start: float, end: float) -> str:
        return everyday(self.text(start, end, "second"))


def passes(b: Beside) -> None:
    made_up = b.made_up
    not_found = made_up.random.random() < 0.3  # by the search, so that it is left to the pass for openings
    scene = _scene(b, with_formula=not_found)
    made_up.deafen(scene.numbers)
    beside = scene.numbers.copy()
    for number, start, end in scene.recited:
        if b.quran.is_formula(number) and not not_found:
            beside[int(start / ROW) : int(end / ROW) + 1] = -30.0
            beside[int(start / ROW) : int(end / ROW) + 1, 0] = 0.0
    said = sorted(made_up.misheard(scene.recited, made_up.random.choice([0, 0.1, 0.3, 0.6, 0.9])), key=_start)
    said = [word for word in said if not (not_found and b.quran.is_formula(word[0]))]
    if made_up.random.random() < 0.3:
        said = made_up.with_istiadha(said)
    sound = made_up.sung(scene.recited, len(scene.numbers) * ROW)
    judge = made_up.judge(scene.recited, b.read_as)
    asked = _MadeUpModels(made_up.reader(scene.recited), scene.second, scene.third, judge)
    models = stand_in(b.frozen, asked, scene.where)
    words = [word | {"src": b.quran.formula_of(word["g"]) or "q"} for word in b.theirs(said)]
    is_hard, measures = made_up.random.random() < 0.5, scene.our_flow.measured
    of_one = scene.verses if made_up.random.random() < 0.7 else []
    analysis = {
        "vf": scene.their_flow,
        "dur": len(beside) * ROW,
        "lpq": beside,
        "lpraw": scene.numbers,
        "ear": lambda: scene.second,
        "ear3": b.frozen.analysis2._ear3(scene.where, "the sound", scene.numbers),
        "failing": is_hard,
        "feats": {"db": measures.level, "f0": measures.pitch, "per": measures.steadiness},
        "prior_surah": of_one[0][0] if of_one else None,
    }
    b.frozen.analysis2._EAR3_USED.pop(scene.where, None)
    b.frozen.analysis2._EAR3_DUR[scene.where] = len(beside) * ROW
    before_passes(b.frozen, scene.where, words)
    heard: Any = SimpleNamespace(sound=sound, numbers=scene.numbers, beside_formulas=beside, flow=scene.our_flow)
    seed = zlib.crc32(scene.where.encode())
    recording = PassesRecording(b.tables, heard, asked, _words(said), seed, of_one, is_hard)
    _through_passes(b, Round(scene.where, analysis, words), models, recording, scene.where)


def _start(word: Timed) -> float:
    return word[1]


# Whole recordings: the first round, and then each pass


def not_in_steps(b: Beside) -> list[str]:
    asked = b.reference / "tree/work/whisper_verses"
    results = b.reference / "results"
    return [n for n in b.heard if (asked / f"{_key(b, n)}.json").exists() or (results / n / COPY_NUMBERS).exists()]


def _key(b: Beside, name: str) -> str:
    """By which engine1-fork names what it kept for this sound."""
    result = json.loads((b.reference / "results" / name / "result.json").read_text(encoding="utf-8"))
    return str(result["about"]["key"])


class _KeptWithCopies(Kept):
    """The reference's answers. It keeps the clearer copies that it is asked about."""

    copies: list[Samples]

    def of_copy(self, copy: Samples) -> Numbers:
        self.copies = [copy]
        return super().of_copy(copy)


def rounds(b: Beside, recording: Recording) -> None:
    name, key = recording.name, _key(b, recording.name)
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "sound"
        prepare(recording.file, file, Path(folder) / "track", LONGEST)
        sound = read(file)
        asked = _KeptWithCopies(b.reference / "results", name, sound, None)
        asked.copies = []
        numbers = asked.main()
        features = b.frozen.analyze_video.audio_feats(key, str(file))
        first, models = first_round(b.frozen, asked, key, file, features, numbers)
    if models.failed:
        raise models.failed[0]

    found = measured(sound)
    measures = _sums([found.level, found.pitch, found.steadiness])
    b.tally.hold("what is measured of the sound", _sums(features[k] for k in ("db", "f0", "per")), measures, [], name)
    heard = Heard(b.tables, sound, numbers, Flow(found))
    failures = Failures()
    asked.copies = []
    ours_first = FirstWords(heard, asked, b.tables, failures).found()
    words = ours_first.words
    if failures.of:
        raise RuntimeError(f"failed: {failures.of}")
    theirs, ours = _rounded(words_of(first.words)), traced(words)
    b.tally.hold("the first words", theirs, ours if apart(theirs, ours) else theirs, [], name)
    b.tally.hold("the samples of a clearer copy", _sums(models.copies), _sums(asked.copies), [], name)
    b.tally.hold("what chance begins with", zlib.crc32(key.encode()), seed_of(sound), None, name)
    _through_passes(
        b,
        first,
        models,
        PassesRecording(b.tables, heard, asked, words, seed_of(sound), ours_first.of_one, ours_first.is_hard),
        name,
    )


def _rounded(words: Iterable[Traced]) -> list[Traced]:
    return sorted((n, round(start, 2), round(end, 2), by) for n, start, end, by in words)


def _sums(values: Iterable[Samples]) -> list[str]:
    return [f"{len(v)} values, {hashlib.sha256(np.asarray(v, np.float32).tobytes()).hexdigest()[:16]}" for v in values]


def main() -> int:
    args = argparse.ArgumentParser(prog="python -m tests.parity.side_by_side")
    args.add_argument("reference", type=Path)
    args.add_argument("models", type=Path)
    args.add_argument("what", choices=["words", "readings", "search", "passes", "rounds"])
    args.add_argument("--times", type=int, default=1000)
    args.add_argument("--seed", type=int, default=1)
    args.add_argument("--only", action="append", default=[], metavar="NAME")
    a = args.parse_args()
    b = Beside(a.reference, a.models, a.seed)
    if a.what in ("rounds", "search"):
        names = a.only or (not_in_steps(b) if a.what == "rounds" else b.heard)
        recordings = [recording for recording in fast_set() if recording.name in names]
        if unknown := set(names) - {recording.name for recording in recordings}:
            args.error(f"not in the fast set: {', '.join(sorted(unknown))}")
        for recording in recordings:
            print(recording.name, flush=True)
            try:
                rounds(b, recording) if a.what == "rounds" else search(b, recording.name)
            except Exception:  # the others are compared all the same
                b.tally.failed("the first words" if a.what == "rounds" else "the way in every row")
                print(traceback.format_exc(), flush=True)
    else:
        check = {"words": words, "readings": readings, "passes": passes}[a.what]
        for _ in range(a.times):
            check(b)
    return b.tally.answer()


if __name__ == "__main__":
    start_clean()
    sys.exit(main())
