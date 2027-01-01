"""Parts of engine1-fork, to run them beside those of the package."""

import sys
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import numba
import numpy as np
import soundfile
from projectq_engine.listening.models import Numbers
from projectq_engine.listening.models.together import Asked
from projectq_engine.listening.sound import RATE, Samples

from tests.parity.names import Traced
from tests.parity.run_engine1 import load, look_in

Theirs = list[dict[str, Any]]
"""Words as engine1-fork has them."""


class Frozen:
    """Its modules, by their names."""

    def __init__(self, tree: Path) -> None:
        self.tree = tree
        sys.dont_write_bytecode = True
        config: Any = numba.config
        if not config.CACHE_DIR:  # or its compiled code would be written beside its source
            config.CACHE_DIR = str(Path(tempfile.gettempdir()) / "projectq-side-by-side")
        look_in(tree)

    def __getattr__(self, module: str) -> Any:
        return load(module)


def words_of(theirs: Iterable[dict[str, Any]]) -> list[Traced]:
    return sorted((int(w["g"]), float(w["start"]), float(w["end"]), w.get("src", "q")) for w in theirs)


@dataclass
class Window:
    """Part of a recording, in the place of its samples, for the stand-ins of the models."""

    start: float
    end: float
    backwards: bool = False

    def __getitem__(self, step: slice) -> "Window":
        assert step == slice(None, None, -1), "nothing else is done with samples where a model stands in"
        return replace(self, backwards=not self.backwards)

    def copy(self) -> "Window":
        return self

    def __len__(self) -> int:
        return int(max(0.0, self.end - max(0.0, self.start)) * RATE)


@dataclass
class StoodIn:
    """engine1-fork's models with the answers of `Asked` in their place. It goes on without a model that fails, so what
    failed is noted here."""

    copies: list[Samples] = field(default_factory=list)
    failed: list[Exception] = field(default_factory=list)

    def noting[**P, T](self, answer: Callable[P, T]) -> Callable[P, T]:
        def noted(*args: P.args, **more: P.kwargs) -> T:
            try:
                return answer(*args, **more)
            except Exception as e:
                self.failed.append(e)
                raise

        return noted


def stand_in(frozen: Frozen, asked: Asked, key: str) -> StoodIn:
    """From now on the models say what `asked` says. Nothing is read from what the reference kept, nor written there."""
    made = StoodIn()

    def of_copy(wav: str, *_: Any) -> Numbers:
        made.copies.append(soundfile.read(wav, dtype="float32")[0])
        return asked.of_copy(made.copies[-1])

    def transcribe(window: Window, beam_size: int, **_: Any) -> tuple[list[Any], None]:
        return [SimpleNamespace(text=asked.read(window.start, window.end, beam_size))], None

    def read_whole(window: Window, _: int, beam_size: int, plain: list[str]) -> str:
        text, whole = asked.read_whole(window.start, window.end, beam_size)
        plain.append(text)
        return whole

    def likely(window: Window, texts: list[str], _: None, ctx: str) -> list[tuple[float, int]]:
        return [(one, 0) for one in asked.likely(window.start, window.end, texts, ctx, window.backwards)]

    def by_second(window: Window, *_: Any) -> str:
        return asked.read_by_second(window.start, window.end)

    def by_third(_: str, __: str, start: float, end: float) -> tuple[Numbers | None, float]:
        numbers, since = asked.third(start, end)
        return numbers if len(numbers) else None, since

    frozen.quran_timeline.ctc_logprobs = made.noting(of_copy)
    frozen.ear2.available = lambda: True
    frozen.ear2.logprobs = made.noting(lambda *_: asked.second())
    frozen.ear2.read_text = made.noting(by_second)
    frozen.ear3.available = lambda: True
    frozen.ear3.logprobs = made.noting(by_third)
    frozen.memguard.third_ear_room = lambda: True
    frozen.analyze_video.second_read = made.noting(by_second)
    frozen.analyze_video.read_window = lambda wav, start, end, mono=False: (Window(start, end), RATE)
    frozen.analyze_video.whisper_model = lambda: SimpleNamespace(transcribe=made.noting(transcribe))
    frozen.analyze_video.whisper_read = made.noting(read_whole)
    frozen.wscore.score = made.noting(likely)
    repair = frozen.repair
    repair._CROOT = str(Path(tempfile.gettempdir()) / "projectq-side-by-side")
    repair._dump_unit_cache = lambda *_: None
    repair._UCACHE.clear()
    repair._WCACHE.clear()
    repair._SCACHE.clear()
    repair._UCACHE[key], repair._WCACHE[key], repair._SCACHE[key] = {}, {}, {}
    return made


@dataclass
class Round:
    """One recording as the passes of engine1-fork know it."""

    key: str
    analysis: dict[str, Any]
    words: Theirs


Pass = Callable[[Any, dict[str, Any], Numbers, Theirs, str], Theirs]
"""The module `repair`, the analysis, the numbers beside the formulas, the words, and the key of the sound."""

_WAV = "the sound"  # it is not opened: see `stand_in`


def _said(analysis: dict[str, Any]) -> list[Any]:
    """Diagnostics that a later pass reads: what was taken out, and where."""
    said: list[Any] = analysis.setdefault("said", [])
    return said


def _f2(repair: Any, words: Theirs) -> Theirs:
    left: Theirs = repair.drop_inside_formula(words, [])
    repair.relabel_chains(left)
    return left


def _joins(repair: Any, analysis: dict[str, Any], numbers: Numbers, words: Theirs, key: str) -> Theirs:
    def are_written(*where: Any) -> Any:
        return repair._readings_hold(key, _WAV, *where)

    said = _said(analysis)
    read: Theirs = load("realign").pass_realign(analysis, numbers, words, said, src=(key, _WAV), readers=are_written)
    return read


def passages(frozen: Frozen, analysis: dict[str, Any], words: Theirs) -> list[Theirs]:
    """What comes after the last pass: the end of `repair._tail`, where one rule cannot be called and is written here
    again, and then the rescue."""
    repair = frozen.repair
    bar = repair.T_STUB

    def is_stub(passage: dict[str, Any]) -> bool:
        if len(passage["words"]) != 1 or passage.get("formula"):
            return False
        (word,) = passage["words"]
        length = word["end"] - word["start"]
        recited = frozen.qtext.WORDS[word["g"]][0] > 0
        letters = len(frozen.probe.word_letters(word["g"])) if recited else 0
        short = letters >= bar["min_letters"] and length < bar["frac"] * bar["per_letter"] * letters
        return bool(length < repair.ISO_MIN or short)

    analysis["spans"] = repair.convert_basmala([one for one in repair.regroup(words) if not is_stub(one)])
    analysis["spans"] = frozen.analysis2.rescue_spans(analysis)
    return [one["words"] for one in analysis["spans"]]


@dataclass
class Captions:
    """What engine1-fork makes of the words at last, by its own numbers of the words."""

    measures: Any
    """A row for each word but the last one."""
    breaks: list[float] = field(default_factory=list)
    """For each word but the last how likely a caption ends after it, 1 for always. It reckons that and does not write
    it. For less than always 0.999 at most, as where it cuts."""
    captions: list[tuple[Any, ...]] = field(default_factory=list)
    """The number of each word and its times, the time on the screen, the doubts, and whether it is quoted."""
    summary: dict[str, Any] = field(default_factory=dict)


def captions(frozen: Frozen, analysis: dict[str, Any], key: str, likely: Callable[[int], Any]) -> Captions:
    """likely: that a phrase ends after each of so many words. In the place of its model, which only scikit-learn can
    read. The texts are left out: they are for `render`, and have no say here."""
    for name, used in (("ensemble", "RandomForestClassifier"), ("model_selection", "LeaveOneGroupOut")):
        sys.modules.setdefault(f"sklearn.{name}", ModuleType(f"sklearn.{name}")).__dict__.setdefault(used, None)
    cutting, writer = frozen.seg2, frozen.qjson2
    writer.part_text, writer.EN_BLOCKS = lambda *_: "", False
    raw, beside = analysis["lpraw"], analysis["lpq"]
    analysis = analysis | {
        "k": key,
        "wav": analysis["file"],
        "letters": frozen.tail.heard_letters(raw),
        "lpc": beside.astype(np.float16),
        "pnb": (1 - np.exp(beside[:, 0])).astype(np.float16),
    }
    words = frozen.boundary_data.seq_of(analysis)
    rows = cutting.features2(analysis, words)
    found = Captions(np.nan_to_num(np.array([[row[name] for name in cutting.FEATS2] for row in rows], float)))
    ranges = []
    if words:
        chances = likely(len(words) - 1)
        ranges = cutting.segment2(analysis, words, chances)
        chances = cutting.tight_prior(analysis, words, chances)
        always = {*cutting.hard_breaks(analysis, words, p=chances)}
        found.breaks = [1.0 if n in always else min(float(one), 0.999) for n, one in enumerate(chances)]

    numbers: list[list[int]] = []
    confidence = writer._confidence

    def noting(analysis: Any, out: Any, segments: Any) -> Any:
        """The only place where it has both the captions and the numbers of their words."""
        numbers.extend([word["g"] for word in segment["ws"]] for segment in segments)
        return confidence(analysis, out, segments)

    writer._confidence = noting
    try:
        written = writer.build(key, analysis, ranges)
    finally:
        writer._confidence = confidence
    found.captions = [
        (own, one["words"], one["start"], one["end"], one.get("doubt", []), one.get("quoted", False))
        for own, one in zip(numbers, written["segments"], strict=True)
    ]
    found.summary = written["summary"]
    return found


PASSES: dict[str, Pass] = {
    "D": lambda r, an, lp, words, k: r.pass_D(an, lp, words, []),
    "B": lambda r, an, lp, words, k: r.pass_B(dict(an, spans=r.regroup(words)), lp, []),
    "W": lambda r, an, lp, words, k: r.pass_W(an, lp, words, [], k, _WAV),
    "U": lambda r, an, lp, words, k: r.pass_U(an, lp, words, [], k, _WAV),
    "S": lambda r, an, lp, words, k: r.pass_S(an, words, [], k, _WAV),
    "O": lambda r, an, lp, words, k: r.pass_O(an, words, [], k, _WAV),
    "R": lambda r, an, lp, words, k: r.pass_R(an, lp, words, [], k, _WAV),
    "G": lambda r, an, lp, words, k: r.pass_G(an, lp, words, [], k),
    "LF": lambda r, an, lp, words, k: r.pass_lone_fatiha(an, lp, words, [], k, _WAV),
    "E": lambda r, an, lp, words, k: r.pass_E(an, lp, words, [], k=k, wav=_WAV),
    "C": lambda r, an, lp, words, k: r.pass_C(an, lp, words, [], k, _WAV),
    "K": lambda r, an, lp, words, k: r.pass_K(an, lp, words, [], k, _WAV),
    "H": lambda r, an, lp, words, k: r.pass_H(an, lp, words, [], k, wav=_WAV),
    "X": lambda r, an, lp, words, k: r.pass_X(an, lp, words, [], k, _WAV),
    "Q": lambda r, an, lp, words, k: r.pass_Q(an, lp, words, _said(an), k, _WAV),
    "V": lambda r, an, lp, words, k: r.pass_V(an, lp, words, []),
    "F": lambda r, an, lp, words, k: r.pass_F(an, lp, words, _said(an)),
    "M": lambda r, an, lp, words, k: r.pass_M(an, lp, words, []),
    "T": lambda r, an, lp, words, k: r.pass_T(an, lp, words, [], k),
    "N": lambda r, an, lp, words, k: r.pass_N(an, lp, words, []),
    "NP": lambda r, an, lp, words, k: load("narrative").pass_place(an, words, [], lp=an["lpraw"]),
    "GB": lambda r, an, lp, words, k: r.give_back(words),
    "FR": lambda r, an, lp, words, k: r.pass_fragments(an, lp, words, []),
    "F2": lambda r, an, lp, words, k: _f2(r, words),
    "Qv": lambda r, an, lp, words, k: r.pass_Qv(an, lp, words, []),
    "J": lambda r, an, lp, words, k: r.pass_J(an, lp, words, [], k, _WAV),
    "Y": lambda r, an, lp, words, k: r.pass_Y(an, lp, words, [], k, _WAV),
    "L": lambda r, an, lp, words, k: r.pass_L(an, lp, words, [], k, _WAV),
    "alike": lambda r, an, lp, words, k: r.pass_alike(an, lp, words, _said(an)),
    "Z0": lambda r, an, lp, words, k: r.pass_Z(an, lp, words, _said(an), src=(k, _WAV)),
    "P": lambda r, an, lp, words, k: r.pass_P(an, lp, words, [], k, an["file"]),
    "clamp": lambda r, an, lp, words, k: r.clamp_pauses(words, an["vf"]),
    "Z": lambda r, an, lp, words, k: r.pass_Z(an, lp, words, _said(an), src=(k, _WAV)),
    "RA": lambda r, an, lp, words, k: _joins(r, an, lp, words, k),
    "foreign": lambda r, an, lp, words, k: r.pass_foreign(an, lp, words, _said(an), src=(k, _WAV)),
    "SW": lambda r, an, lp, words, k: r.pass_swallowed(an, lp, words, _said(an)),
    "Ls": lambda r, an, lp, words, k: r.pass_L(an, lp, words, [], k, _WAV, r.L_STRUCT),
    "skip": lambda r, an, lp, words, k: r.pass_skip(an, words, []),
    "readers": lambda r, an, lp, words, k: r.pass_readers(an, words, [], k, _WAV),
    "QW": lambda r, an, lp, words, k: r.pass_quoted_words(an, lp, words, []),
    "FV": lambda r, an, lp, words, k: r.pass_formula_in_verse(words, []),
    "inside-word": lambda r, an, lp, words, k: r.drop_under_openers(words, []),
    "surah-open": lambda r, an, lp, words, k: r.drop_unannounced_surah(an["lpraw"], words, []),
}
"""As `repair.repair` calls them, in its order. The empty list is for its diagnostics."""


def before_passes(frozen: Frozen, key: str, words: Theirs) -> None:
    """engine1-fork asks its second model only about units in which one of these words was found."""
    formulas = {-1, 0}
    recited = [w for w in words if frozen.qtext.WORDS[w["g"]][0] not in formulas]
    frozen.repair._DECODED[key] = sorted((w["start"], w["end"]) for w in recited)


def first_round(
    frozen: Frozen, asked: Asked, key: str, sound: Path, features: dict[str, Any], numbers: Numbers
) -> tuple[Round, StoodIn]:
    """What `analysis2.analyze_full` and the beginning of `repair.repair` do, up to the step `decode`. (Both are run to
    the end there, so they cannot be called.) features: what `analyze_video.audio_feats` measures of the sound."""
    analysis, repair = frozen.analysis2, frozen.repair
    models = stand_in(frozen, asked, key)
    found, verses = analysis.decode_pass(key, numbers, str(sound), features)
    state: dict[str, Any] = {}
    found = analysis.enhance_fill(found, key, numbers, str(sound), features, verses, state)
    if state.get("failed"):
        models.failed.append(RuntimeError("the clearer copy: see above"))
    words: Theirs = repair.cap_holds(repair.clamp_pauses(repair.flat(found), found["vf"]))
    before_passes(frozen, key, words)
    frozen.twins.relabel(sorted(words, key=lambda word: float(word["start"])))
    repair.relabel_orphans(words)
    repair.relabel_chains(words)
    return Round(key, found, words), models
