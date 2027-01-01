"""The package's runner, with a made-up main model: what is kept, what is not done twice, and what does not count."""

import json
import os
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from made_source import make
from projectq_contracts.recognition import MadeBy, Recognition
from projectq_engine import Sources
from projectq_engine.failure import trouble
from projectq_engine.listening.words import GAPS, READ, UNITS, Word
from projectq_workers.engine1.recognition import TEXT

from tests.local import git
from tests.parity import run_package
from tests.parity.kept import Kept, NotKept
from tests.parity.names import traced
from tests.parity.quran import word_at
from tests.parity.recordings import Recording
from tests.parity.results import KEPT, ROOT, read

MADE_BY = {"build": "0123456", "models": "ab" * 6, "mode": "cpu"}
OURS = MadeBy.model_validate({"engine": "0"} | MADE_BY)
OTHER_LIBRARIES, RealEngine = run_package.other_libraries, run_package.Engine
"""Some tests put another in its place."""


def recited(made_by: MadeBy, seconds: float, *notes: str) -> Recognition:
    """112:1, in a quarter of a second for each word."""
    words = [{"ref": f"112:1:{n + 1}", "start": n * 250, "end": (n + 1) * 250} for n in range(4)]
    found = {"words": words, "captions": [{"first": 0, "last": 3, "start": 0, "end": 1000}]}
    found |= {"notes": [{"code": code} for code in notes], "text": TEXT, "made_by": made_by.model_dump()}
    lengths = {"duration": round(seconds * 1000), "sound": 0, "unexplained": 0}
    return Recognition.model_validate({"format": 1} | found | lengths)


class Engine:
    """Gives a row and a word for each second. It fails on the sounds of `fails` seconds, once each."""

    fails: list[int] = []
    heard: list[int] = []

    def __init__(self, models: Path, made_by: MadeBy, kept: Path | None, without_models: bool) -> None:
        assert models.name == "results" and not without_models
        self._made_by = made_by

    def listen(self, name: str, sound: Any) -> Any:
        seconds = len(sound) // 16000
        if seconds in self.fails:
            self.fails.remove(seconds)
            raise MemoryError("no room")
        self.heard.append(seconds)
        words = [Word(100 - n, n, n + 0.123456, by="basmala" if n else GAPS) for n in range(seconds)]
        of_copy = np.full((seconds, 3), 0.25, np.float32) if seconds == 2 else None
        numbers = np.full((seconds, 3), 0.5, np.float32)
        return run_package.Listened(recited(self._made_by, seconds), numbers, of_copy, [("B", traced(words))], 1)


@pytest.fixture(autouse=True)
def engine(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_package, "Engine", Engine)
    monkeypatch.setattr(run_package, "check_disk", lambda folder: None)
    Engine.fails, Engine.heard = [], []


@pytest.fixture
def recordings(tmp_path: Path) -> list[Recording]:
    made = []
    for seconds in (1, 2, 3):
        file = tmp_path / f"{seconds}s.wav"
        tone = ["-f", "lavfi", "-i", f"sine=duration={seconds}"]
        subprocess.run(["ffmpeg", "-v", "error", *tone, str(file)], check=True)
        made.append(Recording(f"{seconds}s", file, "made"))
    (tmp_path / "empty.mp3").touch()
    return [*made, Recording("empty", tmp_path / "empty.mp3", "made")]


@pytest.fixture
def results(tmp_path: Path) -> Path:
    (tmp_path / "results").mkdir()
    return tmp_path / "results"


def test_what_is_kept_of_each_recording(recordings: list[Recording], results: Path) -> None:
    assert run_package.run(recordings, results, results, MADE_BY) == []
    result = json.loads((results / "2s/result.json").read_text())
    assert result | MADE_BY == result and len(result["sound"]) == 64 and result["error"] is None
    assert result["machine"] == run_package.machine("cpu")
    assert np.load(results / "2s/logprobs-main.npy").shape == (2, 3)
    assert (
        result["copy"] is True
        and result["rounds"] == 1
        and (np.load(results / "2s/logprobs-enhanced.npy") == 0.25).all()
    )
    assert json.loads((results / "3s/result.json").read_text())["copy"] is False
    assert not (results / "3s/logprobs-enhanced.npy").exists()
    words = [[99, 1, 1.123456, "basmala"], [100, 0, 0.123456, "B"]]  # the reference rounds to two places
    assert json.loads((results / "2s/passes.json").read_text()) == {"trace": [["B", words]]}
    assert not (results / "under-way").exists()
    refused = read(results / "empty/result.json")
    assert (refused.error, refused.build) == ("empty_file", MADE_BY["build"])
    assert not (results / "empty/logprobs-main.npy").exists()


def test_what_the_models_of_the_reference_said_is_not_kept_again_and_their_results_not_mixed_with_others(
    recordings: list[Recording], results: Path
) -> None:
    assert run_package.run(recordings[:2], results, results, MADE_BY, kept=results) == []
    assert not [*results.glob("*/logprobs-*.npy")]
    result = json.loads((results / "2s/result.json").read_text())
    assert (result["numbers"], result["copy"]) == (KEPT, True)
    with pytest.raises(SystemExit, match="take another folder"):
        run_package.run(recordings, results, results, MADE_BY)


def test_it_is_a_result_for_the_comparison_with_the_texts_if_they_are_asked_for(
    recordings: list[Recording], results: Path, tmp_path: Path
) -> None:
    (tmp_path / "sources").mkdir()
    make(tmp_path / "sources")
    (tmp_path / "with-texts").mkdir()
    run_package.run(
        recordings[:1], results, tmp_path / "with-texts", MADE_BY, source=Sources(tmp_path / "sources")["names"]
    )
    run_package.run(recordings[:1], results, results, MADE_BY)
    plain, whole = (read(folder / "1s/result.json") for folder in (results, tmp_path / "with-texts"))
    assert plain.recognition == whole.recognition == recited(OURS, 1)
    assert plain.texts == {}
    (caption,) = whole.texts["yusuf_ali"]
    with pytest.raises(SystemExit, match="'source': 'none'.*take another folder"):
        run_package.run(recordings, results, tmp_path / "with-texts", MADE_BY)
    refs = [f"112:1:{n}" for n in range(1, 5)]
    assert caption == (" ".join(map(word_at, refs)), " ".join(refs))


def test_what_is_done_is_not_done_again(recordings: list[Recording], results: Path) -> None:
    run_package.run(recordings[:2], results, results, MADE_BY)
    run_package.run(recordings, results, results, MADE_BY)
    assert Engine.heard == [1, 2, 3]


def test_a_failure_does_not_stop_the_others_and_is_tried_again(recordings: list[Recording], results: Path) -> None:
    Engine.fails = [2]
    assert run_package.run(recordings, results, results, MADE_BY) == ["2s"]
    assert Engine.heard == [1, 3] and not (results / "2s").exists()
    assert run_package.run(recordings, results, results, MADE_BY) == []
    assert Engine.heard == [1, 3, 2]


def test_trouble_of_this_machine_is_not_taken_for_a_refused_file(
    recordings: list[Recording], results: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def prepare(*_: Any) -> None:
        raise trouble("no room")

    monkeypatch.setattr(run_package, "prepare", prepare)
    assert run_package.run(recordings[:1], results, results, MADE_BY) == ["1s"] and not (results / "1s").exists()


def test_a_folder_of_an_older_runner_is_not_gone_on_with(recordings: list[Recording], results: Path) -> None:
    """Its results did not say yet whose numbers they were made from."""
    (results / "1s").mkdir()
    (results / "1s/result.json").write_text(json.dumps(MADE_BY))
    with pytest.raises(SystemExit, match="'numbers': None.*take another folder"):
        run_package.run(recordings, results, results, MADE_BY)


@pytest.fixture
def listening(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real `Engine`, with stand-ins behind it: the second half of `listen` asks each model once, and hears a copy
    twice as loud."""

    class Listener:
        def __init__(self, models: Path, made_by: MadeBy) -> None:
            self.writing, self._made_by = SimpleNamespace(symbols={}), made_by

        def listen(self, sound: Any, asked: Any, on_progress: Any, watch: Any) -> Recognition:
            asked.main(lambda part: None)
            words = [Word(len(asked.of_copy(2 * sound)), 0, float(asked.second()[0, 0]))]
            watch("first_words", [])  # of a first round, of which nothing is kept
            watch("without_leaps", [])
            watch("first_words", words)
            words += [
                Word(len(asked.read(0.1, 0.2, 5)), 1, 2, READ),
                Word(len(asked.read_by_second(0, 9)), 3, 4, UNITS),
            ]
            watch("with_edges_complete", words)
            return recited(self._made_by, 1, *(["correction_failed"] if sound[0] == 3 else []))

    class Model:
        def hear(self, sound: Any, *_: Any) -> Any:
            return np.full((50, 3), sound[0], np.float32)

        def read(self, sound: Any, ways: int = 0) -> str:
            return "x" * (len(sound) // 1600)

    monkeypatch.setattr(run_package, "Engine", RealEngine)
    monkeypatch.setattr(run_package, "Listener", Listener)
    models = {"main": "MainModel", "second": "SecondModel", "third": "ThirdModel", "reading": "ReadingModel"}
    for module, name in models.items():
        stand_in: Any = SimpleNamespace(**{name: lambda *_: Model()})
        monkeypatch.setitem(sys.modules, f"projectq_engine.listening.models.{module}", stand_in)


def test_the_models_are_asked_about_the_recording(listening: None, tmp_path: Path) -> None:
    heard = run_package.Engine(tmp_path, OURS).listen("a", np.ones(16000, np.float32))
    assert heard.of_copy is not None
    assert (heard.numbers == 1).all() and (heard.of_copy == 2).all() and heard.rounds == 2
    assert heard.trace == [
        ("decode", [(50, 0, 1, "q")]),
        ("E", [(1, 1, 2, "W"), (10, 3, 4, "U"), (50, 0, 1, "q")]),
    ]


def test_a_part_that_failed_is_a_failure_here(listening: None, tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="a part failed, and the package would go on without it"):
        run_package.Engine(tmp_path, OURS).listen("a", np.full(16000, 3, np.float32))


@pytest.fixture
def reference(tmp_path: Path) -> Path:
    """What a reference keeps of the recording "a", which it knows by "key"."""
    results, work = tmp_path / "results", tmp_path / "tree/work"
    (results / "a").mkdir(parents=True, exist_ok=True)
    (results / "a/result.json").write_text(json.dumps({"about": {"key": "key"}}))
    np.save(results / "a/logprobs-main.npy", np.ones((50, 3), np.float32))
    np.save(results / "a/logprobs-enhanced.npy", np.full((50, 3), 2, np.float32))
    for kind in ("ear2p", "whisper_regions", "whisper_u1"):
        (work / kind).mkdir(parents=True)
    np.save(work / "ear2p/key.npy", np.full((50, 3), 7, np.float32))
    (work / "whisper_regions/key.json").write_text(json.dumps({"0.10-0.20": "read"}))
    return results


def test_the_kept_answers_stand_in_for_the_models(listening: None, reference: Path) -> None:
    heard = run_package.Engine(reference, OURS, reference).listen("a", np.zeros(16000, np.float32))
    assert heard.of_copy is not None and (heard.numbers == 1).all() and (heard.of_copy == 2).all()
    # The second model's reading was not kept, so it is asked: 1 s has ten letters.
    assert heard.trace[1][1] == [(4, 1, 2, "W"), (10, 3, 4, "U"), (50, 0, 7, "q")]
    with pytest.raises(NotKept, match="the second model is needed for 0.00-9.00 s"):
        run_package.Engine(reference, OURS, reference, without_models=True).listen("a", np.zeros(16000, np.float32))


def test_the_kept_numbers_must_fit_the_sound(listening: None, reference: Path) -> None:
    engine = run_package.Engine(reference, OURS, reference)
    with pytest.raises(
        ValueError, match="logprobs-main.npy has 50 rows, and this sound needs 51: it is of another one"
    ):
        engine.listen("a", np.zeros(16001, np.float32))
    np.save(reference / "a/logprobs-enhanced.npy", np.ones((49, 3), np.float32))
    with pytest.raises(ValueError, match="logprobs-enhanced.npy has 49 rows"):
        engine.listen("a", np.zeros(16000, np.float32))


def test_what_was_read_is_found_by_the_names_that_the_reference_gave_it(reference: Path) -> None:
    units = {"0.50-1.25": "a unit", "fc:0.50-1.25": "by the second"}
    (reference.parent / "tree/work/whisper_u1/key.json").write_text(json.dumps(units))
    (reference.parent / "tree/work/whisper_verses").mkdir()
    stretches = reference.parent / "tree/work/whisper_verses/key.json"
    stretches.write_text(json.dumps({"4.02-9.40": "a stretch"}))
    kept = Kept(reference, "a", np.zeros(16000, np.float32), None)
    assert kept.read(0.1, 0.2, 5) == "read" and kept.read(0.5 - 0.3, 1.25 + 0.3, 1) == "a unit"
    assert kept.read_by_second(0.5 - 0.3, 1.25 + 0.3) == "by the second"
    assert kept.read(4.02 - 0.5, 9.4 + 0.5, 1) == "a stretch"
    with pytest.raises(NotKept, match="never read 0.10-0.30 s with 5 ways"):
        kept.read(0.1, 0.3, 5)


@pytest.mark.parametrize("other", [{"build": "7654321"}, {"models": "cd" * 6}, {"mode": "gpu"}])
@pytest.mark.parametrize("asked", [slice(0, 4), slice(1, 2)], ids=["for all", "only for another"])
def test_results_of_two_engines_are_not_mixed(
    recordings: list[Recording], results: Path, other: dict[str, str], asked: slice
) -> None:
    run_package.run(recordings[:1], results, results, MADE_BY)
    with pytest.raises(SystemExit, match="1s/result.json was made by .* take another folder"):
        run_package.run(recordings[asked], results, results, MADE_BY | other)
    assert Engine.heard == [1]


def test_what_a_run_left_behind_that_was_ended_is_no_result(recordings: list[Recording], results: Path) -> None:
    (results / "under-way").mkdir()
    (results / "under-way/result.json").write_text(json.dumps(MADE_BY | {"build": "7654321"}))
    assert run_package.run(recordings[:1], results, results, MADE_BY) == []


@pytest.fixture
def in_place(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """As if the engine that runs were the one of this folder, with the libraries of its lockfile."""
    monkeypatch.setattr("projectq_engine.__file__", str(tmp_path / "packages/engine/src/projectq_engine/__init__.py"))
    monkeypatch.setattr(run_package, "other_libraries", lambda lock, mode: [])


def test_an_engine_from_elsewhere_has_no_build_here(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="the engine that runs is .*/packages/engine/src/projectq_engine/__init__.py"):
        run_package.build(tmp_path, "cpu")


def test_libraries_in_other_versions_than_the_lockfile_names_are_refused(tmp_path: Path, in_place: None) -> None:
    lock = tmp_path / "uv.lock"
    versions = {"numpy": version("numpy"), "torch": "2.14.1", "typing-extensions": "1.0", "not-installed": "1.0"}
    entries = [*versions.items(), ("torch", version("torch"))]
    lock.write_text("".join(f'[[package]]\nname = "{name}"\nversion = "{v}"\n' for name, v in entries))
    wrong = f"typing-extensions {version('typing-extensions')} for 1.0"
    assert OTHER_LIBRARIES(lock, "cpu") == [wrong]
    builds = ("2.14.1", "2.14.1+cu126", version("torch"))
    lock.write_text("".join(f'[[package]]\nname = "torch"\nversion = "{v}"\n' for v in builds))
    assert OTHER_LIBRARIES(lock, "cpu") == []
    assert OTHER_LIBRARIES(lock, "gpu") == [f"torch {version('torch')} for 2.14.1+cu126"]


def test_they_are_looked_at_before_a_build_is_named(
    tmp_path: Path, in_place: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run_package, "other_libraries", lambda lock, mode: ["numpy 1 for 2"])
    with pytest.raises(SystemExit, match="not the libraries of uv.lock .*: numpy 1 for 2"):
        run_package.build(tmp_path, "cpu")


def test_a_machine_is_named_by_its_card_and_its_processor(monkeypatch: pytest.MonkeyPatch) -> None:
    processor = run_package.machine("cpu")
    assert len(processor.split()) == 3 and "?" not in processor
    monkeypatch.setattr("torch.cuda.get_device_name", lambda: "NVIDIA A10")
    assert run_package.machine("gpu") == f"NVIDIA A10 with {processor}"


def test_here_the_libraries_are_those_of_the_lockfile() -> None:
    assert OTHER_LIBRARIES(ROOT / "uv.lock", "cpu") == []


def test_a_switch_from_a_shell_reaches_no_library(tmp_path: Path) -> None:
    ask = [sys.executable, "-m", "tests.parity.run_package", "--help"]
    switches = {"TORCH_COMPILE_DISABLE": "1", "ONEDNN_MAX_CPU_ISA": "AVX2", "OMP_NUM_THREADS": "7"}
    switches |= {"NUMBA_DISABLE_JIT": "1", "NPY_DISABLE_CPU_FEATURES": "AVX512F", "ORT_LOGGING_LEVEL": "0"}
    harmless = {"NUMBA_CACHE_DIR": str(tmp_path)}
    said = subprocess.run(
        ask, env=os.environ | switches | harmless, cwd=ROOT, capture_output=True, text=True, timeout=1200
    )
    first, second = said.stdout.splitlines()[:2]
    assert first.startswith("started again without ") and all(switch in first for switch in switches)
    assert "NUMBA_CACHE_DIR" not in first
    assert second.startswith("usage: python -m tests.parity.run_package") and said.returncode == 0


def test_the_build_is_the_commit_that_last_changed_the_engine(tmp_path: Path, in_place: None) -> None:
    engine, other = tmp_path / "packages/engine/src/engine.py", tmp_path / "docs.md"
    engine.parent.mkdir(parents=True)
    git(tmp_path, "init")
    builds = []
    for number, file in enumerate((engine, other, engine)):
        file.write_text(str(number))
        if file is engine:
            with pytest.raises(SystemExit, match="commit these first"):
                run_package.build(tmp_path, "cpu")
        git(tmp_path, "add", "-A")
        git(tmp_path, "commit", "-m", "a change")
        builds.append(run_package.build(tmp_path, "cpu"))
    assert builds[0] == builds[1] != builds[2] and all(len(b) == 7 for b in builds)


def test_two_runs_do_not_work_in_one_folder(
    results: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    models = tmp_path / "models"
    models.mkdir()
    (models / "models.json").write_text("{}")
    monkeypatch.setattr("sys.argv", ["run_package", str(models), str(results), "--only", "under-a-second"])
    monkeypatch.setattr(run_package, "fast_set", lambda: [Recording("under-a-second", tmp_path, "made")])
    monkeypatch.setattr(run_package, "build", lambda root, mode: "0123456")
    monkeypatch.setattr(run_package, "run", lambda *_: run_package.main())
    with pytest.raises(SystemExit, match="another run is at work"):
        run_package.main()
    monkeypatch.setattr(run_package, "run", lambda *_: ["under-a-second"])
    assert run_package.main() == 3 and capsys.readouterr().out == "FAILED: under-a-second\n"


def test_no_run_begins_with_a_model_that_is_not_the_one_named(
    results: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    models = tmp_path / "models"
    models.mkdir()
    (models / "words.json").write_text("[]")
    (models / "models.json").write_text(json.dumps({"words.json": "0" * 64}))
    monkeypatch.setattr("sys.argv", ["run_package", str(models), str(results), "--only", "under-a-second"])
    monkeypatch.setattr(run_package, "fast_set", lambda: [Recording("under-a-second", tmp_path, "made")])
    monkeypatch.setattr(run_package, "build", lambda root, mode: "0123456")
    with pytest.raises(ValueError, match="words.json is not the file that models.json names"):
        run_package.main()
