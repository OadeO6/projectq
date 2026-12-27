"""The package's runner, with a made-up main model: what is kept, what is not done twice, and what does not count."""

import json
import os
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from projectq_engine.failure import trouble
from projectq_engine.listening.words import SEARCH, Word

from tests.parity import run_package
from tests.parity.recordings import Recording
from tests.parity.results import KEPT, read

MADE_BY = {"build": "0123456", "models": "ab" * 6}
OTHER_LIBRARIES = run_package.other_libraries  # some tests put another in its place


class Engine:
    """Gives a row and a word for each second. It fails on the sounds of `fails` seconds, once each."""

    fails: list[int] = []
    heard: list[int] = []

    def __init__(self, models: Path, kept: Path | None) -> None:
        assert models.name == "results"

    def listen(self, name: str, sound: Any) -> Any:
        seconds = len(sound) // 16000
        if seconds in self.fails:
            self.fails.remove(seconds)
            raise MemoryError("no room")
        self.heard.append(seconds)
        words = [Word(100 - n, n, n + 0.123456, by="basmala" if n else SEARCH) for n in range(seconds)]
        return np.full((seconds, 3), 0.5, np.float32), words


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
    assert np.load(results / "2s/logprobs-main.npy").shape == (2, 3)
    words = [[99, 1, 1.12, "basmala"], [100, 0, 0.12, "q"]]  # as the reference keeps them
    assert json.loads((results / "2s/passes.json").read_text()) == {"trace": [["decode", words]]}
    assert not (results / "under-way").exists()
    refused = read(results / "empty/result.json")
    assert (refused.error, refused.build) == ("empty_file", MADE_BY["build"])
    assert not (results / "empty/logprobs-main.npy").exists()


def test_the_numbers_of_the_reference_are_not_kept_again_and_their_results_not_mixed_with_others(
    recordings: list[Recording], results: Path
) -> None:
    assert run_package.run(recordings[:1], results, results, MADE_BY, kept=results) == []
    assert not (results / "1s/logprobs-main.npy").exists()
    assert json.loads((results / "1s/result.json").read_text())["numbers"] == KEPT
    with pytest.raises(SystemExit, match="take another folder"):
        run_package.run(recordings, results, results, MADE_BY)


def test_a_result_that_ends_at_the_first_words_is_no_result_for_the_comparison(
    recordings: list[Recording], results: Path
) -> None:
    run_package.run(recordings[:1], results, results, MADE_BY)
    with pytest.raises(ValueError, match="a recognition or an error"):
        read(results / "1s/result.json")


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


@pytest.mark.parametrize("other", [{"build": "7654321"}, {"models": "cd" * 6}])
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
    monkeypatch.setattr(run_package, "other_libraries", lambda lock: [])


def test_an_engine_from_elsewhere_has_no_build_here(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="the engine that runs is .*/packages/engine/src/projectq_engine/__init__.py"):
        run_package.build(tmp_path)


def test_libraries_in_other_versions_than_the_lockfile_names_are_refused(tmp_path: Path, in_place: None) -> None:
    lock = tmp_path / "uv.lock"
    versions = {"numpy": version("numpy"), "torch": "2.14.1", "typing-extensions": "1.0", "not-installed": "1.0"}
    entries = [*versions.items(), ("torch", version("torch"))]
    lock.write_text("".join(f'[[package]]\nname = "{name}"\nversion = "{v}"\n' for name, v in entries))
    wrong = f"typing-extensions {version('typing-extensions')} for 1.0"
    assert OTHER_LIBRARIES(lock) == [wrong]
    lock.write_text(
        '[[package]]\nname = "torch"\nversion = "2.14.1+cu130"\n[[package]]\nname = "torch"\nversion = "2.14.1"\n'
    )
    assert OTHER_LIBRARIES(lock) == [f"torch {version('torch')} for 2.14.1+cu130"]


def test_they_are_looked_at_before_a_build_is_named(
    tmp_path: Path, in_place: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run_package, "other_libraries", lambda lock: ["numpy 1 for 2"])
    with pytest.raises(SystemExit, match="not the libraries of uv.lock .*: numpy 1 for 2"):
        run_package.build(tmp_path)


def test_here_the_libraries_are_those_of_the_lockfile() -> None:
    assert OTHER_LIBRARIES(run_package.ROOT / "uv.lock") == []


def test_a_switch_from_a_shell_reaches_no_library(tmp_path: Path) -> None:
    ask = [sys.executable, "-m", "tests.parity.run_package", "--help"]
    switches = {"TORCH_COMPILE_DISABLE": "1", "ONEDNN_MAX_CPU_ISA": "AVX2", "OMP_NUM_THREADS": "7"}
    said = subprocess.run(
        ask, env=os.environ | switches, cwd=run_package.ROOT, capture_output=True, text=True, timeout=120
    )
    first, second = said.stdout.splitlines()[:2]
    assert first.startswith("started again without ") and all(switch in first for switch in switches)
    assert second.startswith("usage: python -m tests.parity.run_package") and said.returncode == 0


def test_the_build_is_the_commit_that_last_changed_the_engine(tmp_path: Path, in_place: None) -> None:
    def git(*command: str) -> None:
        who = ["-c", "user.name=a", "-c", "user.email=a@example.invalid"]
        subprocess.run(["git", "-C", str(tmp_path), *who, *command], check=True, capture_output=True)

    engine, other = tmp_path / "packages/engine/src/engine.py", tmp_path / "docs.md"
    engine.parent.mkdir(parents=True)
    git("init")
    builds = []
    for number, file in enumerate((engine, other, engine)):
        file.write_text(str(number))
        if file is engine:
            with pytest.raises(SystemExit, match="commit these first"):
                run_package.build(tmp_path)
        git("add", "-A")
        git("commit", "-m", "a change")
        builds.append(run_package.build(tmp_path))
    assert builds[0] == builds[1] != builds[2] and all(len(b) == 7 for b in builds)


def test_two_runs_do_not_work_in_one_folder(
    results: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    models = tmp_path / "models"
    models.mkdir()
    (models / "models.json").write_text("{}")
    monkeypatch.setattr("sys.argv", ["run_package", str(models), str(results), "--only", "under-a-second"])
    monkeypatch.setattr(run_package, "build", lambda root: "0123456")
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
    monkeypatch.setattr(run_package, "build", lambda root: "0123456")
    with pytest.raises(ValueError, match="words.json is not the file that models.json names"):
        run_package.main()
