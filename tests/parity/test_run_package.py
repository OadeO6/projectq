"""The package's runner, with a made-up main model: what is kept, what is not done twice, and what does not count."""

import json
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from projectq_engine.failure import trouble

from tests.parity import run_package
from tests.parity.recordings import Recording
from tests.parity.results import read
from tests.parity.steps import together

MADE_BY = {"build": "0123456", "models": "ab" * 6}


class Model:
    """Gives a row for each second. It fails on the sounds of `fails` seconds, once each."""

    fails: list[int] = []
    heard: list[int] = []

    def __init__(self, folder: Path, threads: int) -> None:
        assert (folder.name, threads) == ("main", 2)

    def hear(self, sound: Any) -> Any:
        seconds = len(sound) // 16000
        if seconds in self.fails:
            self.fails.remove(seconds)
            raise MemoryError("no room")
        self.heard.append(seconds)
        return np.full((seconds, 3), 0.5, np.float32)


@pytest.fixture(autouse=True)
def model(monkeypatch: pytest.MonkeyPatch) -> type[Model]:
    monkeypatch.setattr(run_package, "MainModel", Model)
    monkeypatch.setattr(run_package, "check_disk", lambda folder: None)
    Model.fails, Model.heard = [], []
    return Model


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
    assert not (results / "under-way").exists()
    refused = read(results / "empty/result.json")
    assert (refused.error, refused.build) == ("empty_file", MADE_BY["build"])
    assert not (results / "empty/logprobs-main.npy").exists()


def test_a_result_that_ends_at_the_main_model_is_no_result_for_the_comparison(
    recordings: list[Recording], results: Path
) -> None:
    run_package.run(recordings[:1], results, results, MADE_BY)
    with pytest.raises(ValueError, match="a recognition or an error"):
        read(results / "1s/result.json")
    assert together(results / "1s", results / "1s").until == "main model"


def test_what_is_done_is_not_done_again(recordings: list[Recording], results: Path) -> None:
    run_package.run(recordings[:2], results, results, MADE_BY)
    run_package.run(recordings, results, results, MADE_BY)
    assert Model.heard == [1, 2, 3]


def test_a_failure_does_not_stop_the_others_and_is_tried_again(recordings: list[Recording], results: Path) -> None:
    Model.fails = [2]
    assert run_package.run(recordings, results, results, MADE_BY) == ["2s"]
    assert Model.heard == [1, 3] and not (results / "2s").exists()
    assert run_package.run(recordings, results, results, MADE_BY) == []
    assert Model.heard == [1, 3, 2]


def test_trouble_of_this_machine_is_not_taken_for_a_refused_file(
    recordings: list[Recording], results: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def prepare(*_: Any) -> None:
        raise trouble("no room")

    monkeypatch.setattr(run_package, "prepare", prepare)
    assert run_package.run(recordings[:1], results, results, MADE_BY) == ["1s"] and not (results / "1s").exists()


@pytest.mark.parametrize("other", [{"build": "7654321"}, {"models": "cd" * 6}])
def test_results_of_two_engines_are_not_mixed(
    recordings: list[Recording], results: Path, other: dict[str, str]
) -> None:
    run_package.run(recordings[:1], results, results, MADE_BY)
    with pytest.raises(SystemExit, match="take another folder"):
        run_package.run(recordings, results, results, MADE_BY | other)


def test_the_build_is_the_commit_that_last_changed_the_engine(tmp_path: Path) -> None:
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
    (tmp_path / "models.json").write_text("{}")
    monkeypatch.setattr("sys.argv", ["run_package", str(tmp_path), str(results), "--only", "under-a-second"])
    monkeypatch.setattr(run_package, "build", lambda root: "0123456")
    monkeypatch.setattr(run_package, "run", lambda *_: run_package.main())
    with pytest.raises(SystemExit, match="another run is at work"):
        run_package.main()
    monkeypatch.setattr(run_package, "run", lambda *_: ["under-a-second"])
    assert run_package.main() == 3 and capsys.readouterr().out == "FAILED: under-a-second\n"
