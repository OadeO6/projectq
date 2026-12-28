"""Runs parts of engine1-fork beside the parts of the package that took their place, on the same input.

    nice -n 19 uv run python -m tests.parity.side_by_side REFERENCE MODELS WHAT [--times N] [--seed N] [--only NAME]...

`steps` shows that real recordings come out the same. This is for what it cannot show. WHAT is one of these:

    words        made-up words and pauses, through the rules for times and places, the passages, and the likely surah
    readings     two readings of a real recording with words lost and exchanged at random, through what makes one of
                 them, looks for whole verses, and takes words from a clearer copy
    first-round  whole recordings from the numbers that the reference kept, up to the first words, where `steps` cannot
                 compare all: engine1-fork listened twice and kept the second round, or made a clearer copy, of which
                 the samples are compared here; and all that is measured of the sound. The recordings of --only, or
                 else all 23 of the fast set

No model runs. REFERENCE is the folder of the reference and MODELS the one that make_models.py makes. Nothing is written
into either. Ends with 1 when something differs, and with 3 when a part was tried and never changed anything: then its
input was no test of it. The same seed gives the same input.

To add a pass: give what engine1-fork's function and the package's own make of the same words to `Tally.hold`, in one of
the checks below or in a new one, together with the words before it.
"""

import argparse
import contextlib
import hashlib
import io
import json
import sys
import tempfile
import traceback
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any

import numba
import numpy as np
import soundfile
from projectq_engine import prepare
from projectq_engine.listening.decoding.again import Understood, added
from projectq_engine.listening.decoding.compared import Comparison
from projectq_engine.listening.decoding.first import FirstWords
from projectq_engine.listening.decoding.heard import Tables
from projectq_engine.listening.decoding.labels import place_phrases, place_verses, place_words
from projectq_engine.listening.decoding.prior import likely_verses
from projectq_engine.listening.decoding.search import Said, Stretch
from projectq_engine.listening.decoding.spotted import Spotting
from projectq_engine.listening.decoding.stretches import passages
from projectq_engine.listening.decoding.times import not_held_too_long, outside_pauses
from projectq_engine.listening.likelihood.evidence import Evidence
from projectq_engine.listening.likelihood.fit import Fit
from projectq_engine.listening.models.main import Numbers
from projectq_engine.listening.sound import Samples, read
from projectq_engine.listening.sound.flow import Flow
from projectq_engine.listening.sound.measured import Measured, measured
from projectq_engine.listening.words import Passage, Word
from projectq_engine.listening.writing import ROW, Writing
from projectq_engine.quran import Quran

from tests.parity.made_up import MadeUp, Timed
from tests.parity.prepared import LONGEST
from tests.parity.recordings import Recording, fast_set
from tests.parity.results import COPY_NUMBERS, MAIN_NUMBERS
from tests.parity.run_engine1 import NOT_DONE, load
from tests.parity.run_package import kept_numbers, start_clean, traced

Theirs = list[dict[str, Any]]
"""Words as engine1-fork has them."""


class Frozen:
    """The modules of engine1-fork that are used here."""

    def __init__(self, tree: Path) -> None:
        self.tree = tree
        sys.dont_write_bytecode = True
        config: Any = numba.config
        if not config.CACHE_DIR:  # or its compiled code would be written beside its source
            config.CACHE_DIR = str(Path(tempfile.gettempdir()) / "projectq-side-by-side")
        sys.path[:0] = [str(tree), str(tree / "tools")]

    def __getattr__(self, module: str) -> Any:
        return load(module)


class Tally:
    def __init__(self) -> None:
        self.tried, self.changed, self.differ = Counter[str](), Counter[str](), Counter[str]()

    def hold(self, what: str, theirs: Any, ours: Any, before: Any, given: Any = "") -> None:
        """Compares what the two made of the same. before: what it was before, to see whether they did anything."""
        self.tried[what] += 1
        self.changed[what] += theirs != before
        if theirs != ours:
            self.differ[what] += 1
            if self.differ[what] <= 2:
                shown = {"given": given, "engine1-fork": theirs, "here": ours}
                print(f"{what} DIFFERS", *(f"  {name}: {str(it)[:900]}" for name, it in shown.items()), sep="\n")

    def failed(self, what: str) -> None:
        """One of the two did not come to an end."""
        self.tried[what] += 1
        self.differ[what] += 1

    def answer(self) -> int:
        for what, tried in self.tried.items():
            print(f"{what}: {tried} tried, {self.changed[what]} of them changed by it, {self.differ[what]} differ")
        if self.differ or not self.tried:
            return 1
        return NOT_DONE if len(+self.changed) < len(self.tried) else 0


class Beside:
    def __init__(self, reference: Path, models: Path, seed: int) -> None:
        self.reference, self.frozen, self.tally = reference, Frozen(reference / "tree"), Tally()
        self.quran = Quran(models / "quran.txt")
        self.writing = Writing(self.quran, models / "main/vocab.json", models / "spelling.json")
        self.fit = Fit(self.writing.stream)
        self.made_up = MadeUp(self.quran, self.writing, seed)

    @cached_property
    def tables(self) -> Tables:
        return Tables(self.quran, self.writing)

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
        nothing = np.zeros_like(level)
        return self.frozen.voiceflow.VoiceFlow(level, nothing), Flow(Measured(level, nothing, nothing))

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


def readings(b: Beside) -> None:
    frozen, quran, made_up, tally = b.frozen, b.quran, b.made_up, b.tally
    name = made_up.random.choice(b.heard)
    numbers: Numbers = np.load(b.reference / "results" / name / MAIN_NUMBERS, mmap_mode="r")
    row = made_up.random.randrange(max(1, len(numbers) - round(_LENGTH / ROW)))
    since = row * ROW
    numbers = np.array(numbers[row : row + round(_LENGTH / ROW)])
    recited = [(n, start - since, end - since) for n, start, end in b.first_words(name)]
    recited = [word for word in recited if word[1] >= 0 and word[2] <= _LENGTH]
    surahs = Counter(quran.verse(number)[0] for number, _, _ in recited if not quran.is_formula(number))
    if len(recited) < 6 or not surahs:
        return
    surah = surahs.most_common(1)[0][0]
    ayahs = [quran.verse(number)[1] for number, _, _ in recited if quran.verse(number)[0] == surah]
    first, last = min(ayahs) - made_up.random.randrange(4), max(ayahs) + made_up.random.randrange(4)
    verses = [(surah, ayah) for ayah in range(first, last + 1) if (surah, ayah) in quran.start]
    their_flow, our_flow = b.flows(len(numbers) * ROW)

    of_second = made_up.disturbed(numbers)
    with_or_without: list[Callable[[], Numbers] | None] = [None, lambda: of_second]
    second = made_up.random.choice(with_or_without)
    numbers = made_up.dull(numbers)
    evidence = Evidence(b.fit, numbers, second)
    where = f"{name} from {since:.2f} s"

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
            frozen.analysis2._enhance_fill(theirs, name, numbers, None, None, known, state)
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


# Whole recordings, up to the first words of the first round


def not_in_steps(b: Beside) -> list[str]:
    asked = b.reference / "tree/work/whisper_verses"
    results = b.reference / "results"
    return [n for n in b.heard if (asked / f"{_key(b, n)}.json").exists() or (results / n / COPY_NUMBERS).exists()]


def _key(b: Beside, name: str) -> str:
    """By which engine1-fork names what it kept for this sound."""
    result = json.loads((b.reference / "results" / name / "result.json").read_text(encoding="utf-8"))
    return str(result["about"]["key"])


@dataclass(frozen=True)
class _Round:
    """What an engine makes of a recording up to its first words."""

    words: list[tuple[int, float, float, str]]
    copies: list[Samples]
    """The clearer copy, if one was made."""
    measured: list[Samples]
    """How loud the sound is, how high its voice, and how steady."""


def first_round(b: Beside, recording: Recording) -> None:
    kept, key = b.reference / "results" / recording.name, _key(b, recording.name)
    of_second = b.reference / "tree/work/ear2p" / f"{key}.npy"
    asked = []

    def second(*_: Any) -> Numbers:
        asked.append(of_second)  # noted, because engine1-fork goes on without its second model when that fails
        return np.asarray(np.load(of_second), np.float32)

    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "sound"
        prepare(recording.file, file, Path(folder) / "track", LONGEST)
        sound = read(file)
        numbers = kept_numbers(kept / MAIN_NUMBERS, sound)
        theirs = _their_first_round(b, key, file, numbers, kept / COPY_NUMBERS, second)
    if asked and not of_second.exists():
        raise RuntimeError(f"the reference never asked its second model for this: {of_second} is not there")

    copies: list[Samples] = []

    def hear_copy(copy: Samples) -> Numbers:
        copies.append(copy)
        return kept_numbers(kept / COPY_NUMBERS, copy)

    found = measured(sound)
    words = traced(FirstWords(b.tables, hear_copy).find(sound, numbers, Flow(found), second))
    ours = _Round(words, copies, [found.level, found.pitch, found.steadiness])
    b.tally.hold("the first words", theirs.words, ours.words, [], recording.name)
    b.tally.hold("the samples of a clearer copy", _sums(theirs.copies), _sums(ours.copies), [], recording.name)
    b.tally.hold("what is measured of the sound", _sums(theirs.measured), _sums(ours.measured), [], recording.name)


def _sums(values: Iterable[Samples]) -> list[str]:
    return [f"{len(v)} values, {hashlib.sha256(np.asarray(v, np.float32).tobytes()).hexdigest()[:16]}" for v in values]


def _their_first_round(
    b: Beside, key: str, sound: Path, numbers: Numbers, of_copy: Path, second: Callable[..., Numbers]
) -> _Round:
    """What `analysis2.analyze_full` and the beginning of `repair.repair` do, up to the step `decode`, with the numbers
    that were kept in the place of the two models. (Both are run to the end there, so they cannot be called.)"""
    analysis, repair = b.frozen.analysis2, b.frozen.repair
    copies: list[Samples] = []

    def hear_copy(wav: str, *_: Any) -> Numbers:
        copies.append(soundfile.read(wav, dtype="float32")[0])
        return kept_numbers(of_copy, copies[-1])

    b.frozen.quran_timeline.ctc_logprobs, b.frozen.ear2.logprobs = hear_copy, second
    features = b.frozen.analyze_video.audio_feats(key, str(sound))
    found, verses = analysis.decode_pass(key, numbers, str(sound), features)
    state: dict[str, Any] = {}
    found = analysis.enhance_fill(found, key, numbers, str(sound), features, verses, state)
    if state.get("failed"):
        raise RuntimeError("engine1-fork failed on the clearer copy, and went on without it: see above")
    theirs = repair.cap_holds(repair.clamp_pauses(repair.flat(found), found["vf"]))
    b.frozen.twins.relabel(sorted(theirs, key=lambda word: float(word["start"])))
    repair.relabel_orphans(theirs)
    repair.relabel_chains(theirs)
    words = sorted((w["g"], round(w["start"], 2), round(w["end"], 2), w.get("src", "q")) for w in theirs)
    return _Round(words, copies, [features["db"], features["f0"], features["per"]])


def main() -> int:
    args = argparse.ArgumentParser(prog="python -m tests.parity.side_by_side")
    args.add_argument("reference", type=Path)
    args.add_argument("models", type=Path)
    args.add_argument("what", choices=["words", "readings", "first-round"])
    args.add_argument("--times", type=int, default=1000)
    args.add_argument("--seed", type=int, default=1)
    args.add_argument("--only", action="append", default=[], metavar="NAME")
    a = args.parse_args()
    b = Beside(a.reference, a.models, a.seed)
    if a.what == "first-round":
        names = a.only or not_in_steps(b)
        for recording in fast_set():
            if recording.name in names:
                print(recording.name, flush=True)
                try:
                    first_round(b, recording)
                except Exception:  # the others are compared all the same
                    b.tally.failed("the first words")
                    print(traceback.format_exc(), flush=True)
    else:
        for _ in range(a.times):
            (words if a.what == "words" else readings)(b)
    return b.tally.answer()


if __name__ == "__main__":
    start_clean()
    sys.exit(main())
