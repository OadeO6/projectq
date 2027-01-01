"""`listen`, the second of the engine's calls: from a sound to what is kept of a recitation. What is found in it is
tested in the other files, and whole results are held against engine1-fork's by `python -m tests.parity compare`."""

import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, get_args

import projectq_engine
import pytest
import soundfile
import torch
from made_source import make
from projectq_contracts.node import Stage
from projectq_contracts.recognition import MadeBy, Recognition
from projectq_engine import Engine, EngineError, Sources, prepare, render
from projectq_engine.listening.captions.captioned import Caption, Captioned
from projectq_engine.listening.captions.notes import Told
from projectq_engine.listening.decoding.heard import Tables
from projectq_engine.listening.listener import Listener
from projectq_engine.listening.recognised import recognised
from projectq_engine.listening.sound import RATE
from projectq_engine.listening.words import Word
from voices import Answers, Voice

from tests.parity.recordings import fast_set
from tests.parity.sums import write_sums

MADE_BY = MadeBy(engine="0", build="b", models="m", mode="cpu")
NEEDED = 6_000_000
"""Kilobytes of memory for the real models and a short recording, with some to spare: they were seen to take 5.06 GB."""


def listened(voice: Voice, folder: Path, told: list[tuple[str, float | None]] | None = None) -> Recognition:
    """What the engine makes of it, with somebody who knows the voice in the place of the models."""
    note, asked = [] if told is None else told, Answers(voice, copy=voice)
    return Listener(folder, MADE_BY).listen(voice.sound, asked, lambda stage, part: note.append((stage, part)))


def test_a_recitation_becomes_a_recognition(tables: Tables, folder: Path) -> None:
    told: list[tuple[str, float | None]] = []
    voice = Voice(tables).formula("basmala").pause(1).verse(36, 12, 1, 7).pause(1.2).verse(36, 12, 8)
    heard = listened(voice.pause(1), folder, told)
    verse = [f"36:12:{n}" for n in range(1, 15)]
    assert [word.ref for word in heard.words] == [*(f"basmala:{n}" for n in range(1, 5)), *verse]
    assert [(cut.first, cut.last) for cut in heard.captions] == [(0, 3), (4, 10), (11, 17)]
    assert heard.made_by == MADE_BY and heard.text.edition == "tanzil uthmani 1.1" and not heard.notes
    assert heard.duration == round(voice.now * 1000) and 0 < heard.sound < heard.duration and heard.unexplained == 0
    for word, said in zip(heard.words, voice.said, strict=True):
        assert abs(word.start - said.start * 1000) <= 100 and word.start % 10 == word.end % 10 == 0
    likely = [word.break_ for word in heard.words]
    assert likely[3] == likely[10] == 1 and likely[-1] is None and all(one and one < 1 for one in likely[4:10])
    stages = list(dict.fromkeys(stage for stage, _ in told))
    assert stages == ["acoustic", "decode_repair", "captions"] and set(stages) <= {*get_args(Stage)}


def test_a_sound_without_a_recitation_has_a_recognition_too(
    tables: Tables, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("projectq_engine.listening.decoding.first.enhanced", lambda sound: sound)  # it takes a minute
    heard = listened(Voice(tables).hold(12), folder)
    assert not heard.words and not heard.captions and [note.code for note in heard.notes] == ["no_recitation_found"]


def test_what_is_known_of_the_captions_is_named_as_the_contract_does(tables: Tables) -> None:
    first, basmala = tables.quran.start[(36, 12)], tables.quran.formulas["basmala"][0]
    captions = [
        Caption([Word(basmala, 0.101, 0.5)], 0.1, 0.6, [], quoted=False),
        Caption(
            [Word(first, 1, 1.5), Word(first + 1, 1.5, 2.004)], 1, 2.5, ["short_passage", "few_letters"], quoted=True
        ),
    ]
    notes = [
        Told("words_missing", 0.5, 1.0, 0.3349, (first, basmala), probably_recited=False),
        Told("correction_failed"),
    ]
    heard = recognised(Captioned(captions, [1.0, 0.12345], 2.0, 0.5, notes), 3.02, tables.quran, MADE_BY)
    assert json.loads(heard.to_json()) == {
        "format": 1,
        "text": {"edition": "tanzil uthmani 1.1", "checksum": tables.quran.checksum},
        "made_by": {"engine": "0", "build": "b", "models": "m", "mode": "cpu"},
        "duration": 3020,
        "sound": 2000,
        "unexplained": 500,
        "words": [
            {"ref": "basmala:1", "start": 100, "end": 500, "break": 1.0},
            {"ref": "36:12:1", "start": 1000, "end": 1500, "break": 0.123},
            {"ref": "36:12:2", "start": 1500, "end": 2000},
        ],
        "captions": [
            {"first": 0, "last": 0, "start": 100, "end": 600},
            {
                "first": 1,
                "last": 2,
                "start": 1000,
                "end": 2500,
                "doubt": ["short_passage", "few_letters"],
                "quoted": True,
            },
        ],
        "notes": [
            {
                "code": "words_missing",
                "start": 500,
                "end": 1000,
                "voiced": 330,
                "words": ["36:12:1", "basmala:1"],
                "probably_recited": False,
            },
            {"code": "correction_failed"},
        ],
    }


# The engine itself


class Other:
    """One of the three beside the main model. It understands nothing."""

    def __init__(self, folder: Path, *given: Any) -> None:
        assert folder.name == "reading" or given[0]["|"] == 4, "the symbols in whose rows two of them give theirs"

    def read(self, sound: Any, ways: int = 0) -> str:
        return ""


@pytest.fixture
def models(tables: Tables, folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A folder with all its sums. The main model hears one voice in everything, and nobody asks the others."""
    voice = Voice(tables).verse(36, 12)

    def hear(sound: Any, on_part: Any) -> Any:
        assert len(sound) == len(voice.sound)
        return voice.numbers

    def main(own: Path, device: Any) -> Any:
        assert (own / "vocab.json").exists()
        return SimpleNamespace(hear=hear)

    kinds: dict[str, Any] = {"main": main, "second": Other, "third": Other, "reading": Other}
    for name, kind in kinds.items():
        module = SimpleNamespace(**{f"{name.capitalize()}Model": kind})
        monkeypatch.setitem(sys.modules, f"projectq_engine.listening.models.{name}", module)
    made = tmp_path / "models"
    made.mkdir()
    for file in folder.rglob("*.*"):
        (made / file.relative_to(folder)).parent.mkdir(exist_ok=True)
        (made / file.relative_to(folder)).write_bytes(file.read_bytes())
    write_sums(made, "models.json")
    soundfile.write(tmp_path / "sound.flac", voice.sound, RATE)
    return made


def test_a_file_is_listened_to(models: Path, tmp_path: Path) -> None:
    told: list[str] = []
    engine = Engine(models, "cpu", "f5d375c")
    heard = engine.listen(tmp_path / "sound.flac", lambda stage, part: told.append(stage))
    assert [word.ref for word in heard.words] == [f"36:12:{n}" for n in range(1, 15)] and told[0] == "acoustic"
    assert (heard.made_by.build, heard.made_by.mode, heard.made_by.engine) == ("f5d375c", "cpu", "0")
    assert len(heard.made_by.models) == 12
    assert engine.listen(tmp_path / "sound.flac", lambda stage, part: None) == heard


def test_an_engine_without_all_its_files_does_not_start(models: Path) -> None:
    (models / "bound.json").write_text("{}")
    with pytest.raises(ValueError, match="bound.json is not the file"):
        Engine(models, "cpu", "b")


def test_nor_one_for_a_gpu_where_there_is_none(models: Path) -> None:
    with pytest.raises(RuntimeError, match="torch finds none"):
        Engine(models, "gpu", "b")


@pytest.fixture
def newer_card(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A GPU that reckons with fewer than 32 bits by itself."""
    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    reckoning: list[Any] = [torch.backends.cudnn, torch.backends.cuda.matmul]
    before = [part.allow_tf32 for part in reckoning]
    for part in reckoning:  # not by `monkeypatch`, which cannot put these back
        part.allow_tf32 = True
    yield
    for part, allowed in zip(reckoning, before, strict=True):
        part.allow_tf32 = allowed


def test_on_a_gpu_all_but_the_second_model_hear_there_and_in_32_bits(
    models: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, newer_card: None
) -> None:
    given: dict[str, list[str]] = {}
    for name in ("main", "second", "third", "reading"):
        module = sys.modules[f"projectq_engine.listening.models.{name}"]
        kind = getattr(module, f"{name.capitalize()}Model")

        def noted(folder: Path, *rest: Any, kind: Any = kind) -> Any:
            given[folder.name] = [str(one) for one in rest if isinstance(one, torch.device)]
            return kind(folder, *rest)

        monkeypatch.setattr(module, f"{name.capitalize()}Model", noted)
    engine = Engine(models, "gpu", "b")
    assert given == {"main": ["cuda"], "second": [], "third": ["cuda"], "reading": ["cuda"]}
    assert not torch.backends.cudnn.allow_tf32 and not torch.backends.cuda.matmul.allow_tf32
    assert engine.listen(tmp_path / "sound.flac", lambda stage, part: None).made_by.mode == "gpu"


def test_nor_one_without_room_for_a_model(models: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def third(*_: Any) -> None:
        raise MemoryError

    monkeypatch.setattr(sys.modules["projectq_engine.listening.models.third"], "ThirdModel", third)
    with pytest.raises(MemoryError):
        Engine(models, "cpu", "b")


def test_whatever_fails_is_no_verdict_on_the_recording(
    models: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = Engine(models, "cpu", "b")
    with pytest.raises(EngineError, match="internal: listening failed: ") as gone:
        engine.listen(tmp_path / "nothing.flac", lambda stage, part: None)
    with monkeypatch.context() as broken:
        broken.setattr("projectq_engine.listening.listener.captioned", lambda *_: 1 / 0)
        with pytest.raises(EngineError, match="internal: listening failed: ZeroDivisionError") as ours:
            engine.listen(tmp_path / "sound.flac", lambda stage, part: None)
    assert gone.value.retryable and ours.value.retryable
    heard = engine.listen(tmp_path / "sound.flac", lambda stage, part: None)
    assert len(heard.words) == 14 and not heard.notes, "and the next one is heard as if nothing had been"


def test_a_correction_that_failed_asks_for_a_review_in_the_caption_file(
    models: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """From the pass that fails to what a caller reads."""

    def with_words_alone(words: Any, recording: Any) -> Any:
        raise KeyError(3)

    monkeypatch.setattr("projectq_engine.listening.recited.FIRST", [with_words_alone])
    engine = Engine(models, "cpu", "b")
    heard = engine.listen(tmp_path / "sound.flac", lambda stage, part: None)
    (tmp_path / "sources").mkdir()
    make(tmp_path / "sources", models / "quran.txt")
    review = render(heard, Sources(tmp_path / "sources")["names"]).review
    assert review.needed and review.reasons == ["correction_failed"]


@pytest.mark.skipif("MODELS" not in os.environ, reason="needs the engine's models: dev/up.sh says where")
@pytest.mark.filterwarnings("default")  # torch warns while it compiles the main model, and nothing is wrong
def test_the_real_models_hear_a_real_recording(tmp_path: Path) -> None:
    """11 s of 18:1, from the file to the captions. It takes minutes where the main model was never compiled."""
    free = re.search(r"MemAvailable: +(\d+)", Path("/proc/meminfo").read_text())
    if free is None or int(free[1]) < NEEDED:
        pytest.skip("not enough memory is free for the models: 6 GB")
    recording = next(one for one in fast_set() if one.name == "video-8c2acdc3")
    prepare(recording.file, tmp_path / "sound.flac", tmp_path / "track", 60_000)
    told: list[tuple[str, float | None]] = []
    engine = Engine(Path(os.environ["MODELS"]), "cpu", "b")
    heard = engine.listen(tmp_path / "sound.flac", lambda stage, part: told.append((stage, part)))
    assert [word.ref for word in heard.words] == [f"18:1:{n}" for n in range(1, 12)] and heard.duration == 11420
    shown = [time for cut in heard.captions for time in (cut.start, cut.end)]
    assert shown == pytest.approx([540, 8000, 8020, 11420], abs=100), "as engine1-fork has them"
    assert not heard.notes and ("acoustic", 1.0) in told and told[-1] == ("captions", None)
    assert engine.listen(tmp_path / "sound.flac", lambda stage, part: None) == heard


def test_who_only_prepares_and_renders_needs_no_library_of_the_models() -> None:
    """The light worker does not have them (1.4 GB)."""
    looks = """
import sys
from collections.abc import Iterator
import projectq_engine
from projectq_engine import EngineError, Prepared, Source, Sources, prepare, render
large = {"torch", "transformers", "onnxruntime", "faster_whisper", "ctranslate2", "numba", "scipy", "soundfile"}
print(sorted(large & {name.partition(".")[0] for name in sys.modules}))
"""
    ran = subprocess.run([sys.executable, "-c", looks], capture_output=True, text=True, check=True)
    assert ran.stdout.strip() == "[]"
    with pytest.raises(AttributeError, match="no attribute 'Listener'"):
        _ = projectq_engine.Listener  # type: ignore[attr-defined]
