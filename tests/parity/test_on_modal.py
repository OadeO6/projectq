"""What the runner for Modal decides here, before and after any machine is there: which recordings go to which, what
that may cost, and what it does not begin. `on_a_machine` is tried with a made-up engine."""

import io
import json
import os
import subprocess
import sys
import tarfile
import time
import tomllib
from collections.abc import Callable, Sequence
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from projectq_engine.runtime.models import named

from tests.local import git
from tests.parity import on_modal
from tests.parity.recordings import FAST_SET, Recording
from tests.parity.results import OWN, SOURCE, alone, commit

LENGTHS = {"one": 600.0, "two": 30.0, "three": 20.0, "refused": 0.0}
MADE_BY = {"build": "1234567", "mode": "gpu", "numbers": OWN, "source": SOURCE}


def test_the_parts_take_about_as_long_and_hold_each_recording_once() -> None:
    parts = on_modal.shared({"a": 50.0, "b": 40.0, "c": 30.0, "d": 20.0, "e": 0.0}, 2)
    assert parts == [["a", "d", "e"], ["b", "c"]]
    assert on_modal.shared(LENGTHS, 12) == [["one"], ["two"], ["three"], ["refused"]]  # no engine without work


def test_every_recording_has_a_place_on_a_machine() -> None:
    there = tuple(f"{folder}/" for folder in on_modal.FOLDERS.values())
    # Their folders and not the files, which are on our server only.
    folders = tomllib.loads(FAST_SET.read_text(encoding="utf-8"))["folders"]
    assert [name for name, folder in folders.items() if not f"{folder}/".startswith(there)] == []


Call = Callable[..., tuple[int, str]]
Begun = list[Sequence[tuple[list[list[str]], bool, bool]]]


@pytest.fixture
def begun() -> Begun:
    return []


@pytest.fixture
def call(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], begun: Begun) -> Call:
    """The command, with machines that hear every recording but `three`."""
    (tmp_path / "models").mkdir()
    (tmp_path / "models/models.json").write_text("{}")
    results = tmp_path / "results"

    def run(calls: Any, models: Path, into: Path) -> float:
        begun.append(calls)
        for name in {name for parts, _, _ in calls for part in parts for name in part} - {"three"}:
            result(into, name)
        return 100.0

    monkeypatch.setattr(on_modal, "fast_set", lambda: [Recording(name, Path(name), "made") for name in LENGTHS])
    monkeypatch.setattr(on_modal, "length", lambda recording: LENGTHS[recording.name])
    monkeypatch.setattr(on_modal, "commit", lambda root, and_: "1234567")
    monkeypatch.setattr(on_modal, "run", run)

    def called(*more: str) -> tuple[int, str]:
        monkeypatch.setattr("sys.argv", ["on_modal", str(tmp_path / "models"), str(results), *more])
        return on_modal.main(), capsys.readouterr().out

    return called


def result(folder: Path, name: str, **other: str) -> None:
    (folder / name).mkdir(parents=True)
    models = named(folder.parent / "models")
    (folder / name / "result.json").write_text(json.dumps(MADE_BY | {"models": models} | other))


def test_it_says_the_price_and_begins_only_when_it_is_told_to(call: Call, begun: Begun) -> None:
    code, said = call("--machines", "1")
    assert code == 0 and not begun
    assert "on 2 machines" in call("--machines", "9")[1], "4 recordings are work for no more than that"
    # An A10, 8 cores and 32 GiB: $0.99, $0.38 and $0.26 an hour. It is paid for 70 s before it does anything, takes
    # 60 s to begin, and hears 600 s of sound at 6 a second.
    assert said == (
        "build 1234567: 4 recordings, 11 minutes of sound, on 1 machines: about $0.10, "
        "and $1.89 if each of them takes all of the time that it may\n"
    )


@pytest.mark.parametrize(
    ("length", "machines", "why"),
    [(10_000, 1, "each machine would need 1727 s of its 3600: take more"), (600, 6, "more than \\$10: take fewer")],
)
def test_a_run_that_takes_too_long_or_may_cost_too_much_is_refused(
    call: Call, begun: Begun, monkeypatch: pytest.MonkeyPatch, length: int, machines: int, why: str
) -> None:
    many = [Recording(str(n), Path(str(n)), "made") for n in range(3 * machines)]
    monkeypatch.setattr(on_modal, "fast_set", lambda: many)
    monkeypatch.setattr(on_modal, "length", lambda recording: length)
    with pytest.raises(SystemExit, match=why):
        call("--machines", str(machines), "--go")
    assert not begun


def test_a_folder_that_another_run_writes_to_is_left_alone(call: Call, begun: Begun, tmp_path: Path) -> None:
    with alone(tmp_path / "results"), pytest.raises(SystemExit, match="another run is at work"):
        call("--go")
    assert not begun


def test_what_is_there_already_is_not_run_again_and_what_failed_is_named(call: Call, begun: Begun) -> None:
    code, said = call("--machines", "2", "--go")
    assert begun == [[([["one"], ["three"]], False, False), ([["two"], ["refused"]], False, False)]]
    assert code == 3 and said.endswith("100 seconds of machines: about $0.11\nFAILED: three\n")
    code, said = call("--machines", "2", "--go")
    assert begun[1:] == [[([["three"]], False, False)]]
    assert call("--only", "one", "--go") == (0, "ALL DONE\n") and len(begun) == 2


def test_results_of_two_engines_do_not_go_into_one_folder(call: Call, begun: Begun, tmp_path: Path) -> None:
    result(tmp_path / "results", "one", build="7654321")
    with pytest.raises(SystemExit, match="take another folder"):
        call("--go")
    assert not begun


def test_engine1_has_a_folder_of_its_own_too(call: Call, begun: Begun, tmp_path: Path) -> None:
    written = {"json": {}, "about": {}, "mode": "gpu", "machine": "A10 with another"}
    (tmp_path / "results/one").mkdir(parents=True)
    (tmp_path / "results/one/result.json").write_text(json.dumps(written))
    code, said = call("--engine1", "--machines", "1")
    assert code == 0 and said.startswith("engine1-fork 6948987: 3 recordings, 1 minutes of sound")
    with pytest.raises(SystemExit, match="take another folder"):
        call()
    result(tmp_path / "results", "two")
    with pytest.raises(SystemExit, match="take another folder"):
        call("--engine1")
    assert not begun


def test_engine1_is_what_runs_when_it_is_asked_for(call: Call, begun: Begun) -> None:
    with pytest.raises(SystemExit, match="take another folder"):  # the machines here answer as our engine
        call("--engine1", "--only", "one", "--go")
    assert begun == [[([["one"]], False, True)]]


def packed(name: str) -> bytes:
    written = io.BytesIO()
    with tarfile.open(fileobj=written, mode="w:gz") as tar:
        entry = tarfile.TarInfo(name)
        entry.size = 2
        tar.addfile(entry, io.BytesIO(b"{}"))
    return written.getvalue()


class Modal:
    """What `run` uses of the library. Its machines answer what they are given."""

    def __init__(self, answers: list[Any]) -> None:
        self.answers, self.asked, self.copied, self.ran = answers, {}, [], []  # type: ignore[var-annotated]
        self.left_out: list[str] = []
        self.Image = self
        self.Volume = SimpleNamespace(from_name=lambda name: SimpleNamespace(read_only=lambda: f"{name}, read only"))

    def App(self, name: str) -> Any:
        def function(**asked: Any) -> Callable[[Any], Any]:
            self.asked = asked
            return lambda machine: SimpleNamespace(starmap=self.starmap)

        return SimpleNamespace(function=function, run=nullcontext)

    enable_output = staticmethod(nullcontext)

    def starmap(self, calls: Any, order_outputs: bool, return_exceptions: bool) -> list[Any]:
        assert return_exceptions, "else the first that fails ends the others"
        return self.answers

    def from_registry(self, name: str, setup_dockerfile_commands: list[str]) -> Any:
        return self

    def run_commands(self, *commands: str) -> Any:
        self.ran += commands
        return self

    def add_local_file(self, here: Any, there: str, copy: bool = False, ignore: Sequence[str] = ()) -> Any:
        self.copied.append(there)
        self.left_out += ignore
        return self

    add_local_dir = add_local_file


@pytest.fixture
def models(tmp_path: Path) -> Path:
    (tmp_path / "models/main").mkdir(parents=True)
    (tmp_path / "models/models.json").write_text(json.dumps({"words.json": "", "main/large": ""}))
    (tmp_path / "models/words.json").write_text("[]")
    with (tmp_path / "models/main/large").open("w") as large:
        large.truncate(on_modal.LARGE)
    return tmp_path / "models"


@pytest.mark.parametrize("tip", [True, False], ids=["the last of a branch", "of none"])
def test_git_knows_the_commit_on_a_machine_where_empty_folders_are_missing(tmp_path: Path, tip: bool) -> None:
    root = tmp_path / "root"
    root.mkdir()
    git(root, "init")
    for number in "12":
        (root / "uv.lock").write_text(number)
        git(root, "add", "uv.lock")
        git(root, "commit", "-m", number)
    git(root, "checkout", "--detach", "HEAD" if tip else "HEAD~1")
    code = on_modal.clone(root, tmp_path / "code")
    for folder, _, _ in os.walk(code, topdown=False):
        if not os.listdir(folder):
            os.rmdir(folder)
    assert commit(code) == commit(root)
    (code / "uv.lock").write_text("3")
    with pytest.raises(SystemExit, match="commit these first"):
        commit(code)


def test_what_is_asked_of_modal_and_what_becomes_of_the_answers(
    tmp_path: Path, models: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    log_ = "1/1 one: 3 s\nAN ENGINE ENDED with code -9\n"
    good: dict[str, Any] = {"seconds": 50.0, "said": log_, "results": packed("one/result.json")}
    modal = Modal([TimeoutError("ended"), good | {"results": b"broken"}, good])
    monkeypatch.setitem(sys.modules, "modal", modal)
    monkeypatch.setenv("MODAL_PROFILE", "another")
    monkeypatch.setenv("MODAL_TOKEN_ID", "of another account")
    monkeypatch.setattr(on_modal, "ACCOUNT", tmp_path / "account.json")
    (tmp_path / "account.json").write_text('{"profile": "ours"}')
    cloned: list[list[str]] = []
    monkeypatch.setattr(subprocess, "run", lambda command, check: cloned.append(command))
    (tmp_path / "results").mkdir()

    took = on_modal.run([([["one"]], False, False)] * 3, models, tmp_path / "results")

    assert took == on_modal.LONGEST + 50 + 50, "one that failed may have taken all of its time"
    assert (tmp_path / "results/one/result.json").read_text() == "{}", "the last, though both before it failed"
    [log] = [log for log in (tmp_path / "results/logs").iterdir() if log.name.endswith("-3.log")]
    assert log.read_text() == log_
    said = capsys.readouterr().out.splitlines()
    assert ["FAILED" in line for line in said] == [True, True, False, False]
    assert said[-1] == "  AN ENGINE ENDED with code -9", "here too, and not only in the log"
    assert os.environ["MODAL_PROFILE"] == "ours" and "MODAL_TOKEN_ID" not in os.environ
    asked = modal.asked
    assert asked["cpu"] == (8.0, 8.0) and asked["memory"] == (32768, 32768), "no more than is paid for"
    assert (asked["timeout"], asked["startup_timeout"], asked["max_containers"]) == (3600, 600, 3)
    assert asked["single_use_containers"] and asked["gpu"] == "A10"
    assert asked["volumes"] == {"/store": "projectq-parity, read only"}
    assert "/models/words.json" in modal.copied and "/models/main/large" not in modal.copied
    assert any("--extra listen-gpu" in command and "--frozen" in command for command in modal.ran)
    assert cloned[0][:2] == ["git", "clone"]
    assert not any("engine1" in there for there in modal.copied)


@pytest.fixture
def engine1(tmp_path: Path) -> Path:
    """The frozen engine1-fork: one of its files is the large one of the models, under another name."""
    folder = tmp_path / "engine1-fork"
    (folder / "tree/tools").mkdir(parents=True)
    (folder / "tree/quran_timeline.py").touch()
    for name, size in (("words", 2), ("main/other", on_modal.LARGE), ("models/fw-base-quran/config.json", 2)):
        (folder / "tree/data" / name).parent.mkdir(parents=True, exist_ok=True)
        with (folder / "tree/data" / name).open("w") as file:
            file.truncate(size)
    (folder / "data.sha256").write_text("aa  words\nbb  main/other\ncc  models/fw-base-quran/config.json\n")
    (folder / "commit.txt").write_text("6948987")
    (folder / "libraries.txt").write_text("numpy==1\nscikit-learn==2\n")
    return folder


def test_engine1_goes_along_without_its_weights(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, models: Path, engine1: Path
) -> None:
    modal = Modal([])
    monkeypatch.setitem(sys.modules, "modal", modal)
    monkeypatch.setenv("MODAL_PROFILE", "another")  # so that it is put back afterwards
    monkeypatch.setattr(on_modal, "ACCOUNT", tmp_path / "account.json")
    (tmp_path / "account.json").write_text('{"profile": "ours"}')
    monkeypatch.setattr(subprocess, "run", lambda command, check: None)
    monkeypatch.setattr(on_modal, "FOLDERS", {"reference": str(engine1)})
    (tmp_path / "results").mkdir()
    on_modal.run([([["one"]], False, True)], models, tmp_path / "results")
    small = ["tree/data/models/fw-base-quran/config.json", "tree/data/words"]
    sent = ["commit.txt", "data.sha256", *small, "tree/quran_timeline.py", "tree/tools"]
    assert sorted(there for there in modal.copied if "engine1" in there) == [f"/engine1/{name}" for name in sent]
    assert modal.ran[-1] == "uv pip install --python /venv/bin/python scikit-learn==2"
    assert modal.left_out == ["**/__pycache__"]


@pytest.mark.parametrize(
    ("then", "says"),
    [
        (
            "exec sleep 60",
            "ENDED: it took too long\nAN ENGINE ENDED with code -9, and its recordings are not all done\n",
        ),
        ("kill -9 $$", "AN ENGINE ENDED with code -9, and its recordings are not all done\n"),
        ("exit 3", ""),  # some recordings failed, and it has said so itself
    ],
)
def test_a_machine_ends_its_engines_in_time_sends_what_is_done_and_says_what_became_of_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, then: str, says: str
) -> None:
    """The engine here is a program that writes one result, begins another, and then does something else."""
    started: list[tuple[list[str], dict[str, str]]] = []
    popen = subprocess.Popen

    def engine(command: list[str], env: dict[str, str], stdout: Any, **_: Any) -> Any:
        started.append((command, env))
        out = command[command.index(str(tmp_path / "models")) + 1]
        script = (
            'mkdir -p "$0/one" "$0/under-way"; echo {} | tee "$0/one/result.json" "$0/under-way/result.json" >/dev/null'
        )
        return popen(["sh", "-c", f"{script}; {then}", out], stdout=stdout)

    monkeypatch.setattr(subprocess, "Popen", engine)
    for name in ("STORE", "MODELS"):
        monkeypatch.setattr(on_modal, name, str(tmp_path / name.lower()))
    monkeypatch.setattr(on_modal, "WORK", str(tmp_path / "work"))
    monkeypatch.setattr(on_modal, "FOLDERS", {"samples": str(tmp_path / "there/samples")})
    monkeypatch.setattr(on_modal, "LONGEST", on_modal.SENDING + 3)
    (tmp_path / "models").mkdir()
    (tmp_path / "models/models.json").write_text('{"main/large": ""}')
    began = time.monotonic()
    sent = on_modal.on_a_machine([["one", "two"]], True, False)
    assert time.monotonic() - began < 50
    with tarfile.open(fileobj=io.BytesIO(sent["results"])) as tar:
        assert sorted(tar.getnames()) == ["one", "one/result.json"]
    assert sent["said"] == says
    assert (tmp_path / "models/main/large").readlink() == tmp_path / "store/models-3/main/large"
    assert (tmp_path / "there/samples").readlink() == tmp_path / "store/samples"
    [(command, _)] = started
    assert command[command.index("--mode") + 1] == "gpu" and "--census" in command
    assert command[-4:-2] == ["--only=one", "--only=two"]


def test_on_a_machine_each_engine1_has_a_copy_with_the_weights_of_our_models(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, engine1: Path
) -> None:
    (engine1 / "tree/data/main/other").unlink()  # as on a machine
    commands: list[list[str]] = []

    def listed(command: list[str], **_: Any) -> bytes:
        commands.append(command)
        return command[-2].encode()

    popen = subprocess.Popen
    monkeypatch.setattr(subprocess, "check_output", listed)
    monkeypatch.setattr(
        subprocess,
        "Popen",
        lambda command, **_: commands.append(command) or popen(["true"]),  # type: ignore[func-returns-value]
    )
    for name in ("STORE", "MODELS", "WORK"):
        monkeypatch.setattr(on_modal, name, str(tmp_path / name.lower()))
    monkeypatch.setattr(on_modal, "ENGINE1", str(engine1))
    monkeypatch.setattr(on_modal, "FOLDERS", {})
    (tmp_path / "models").mkdir()
    (tmp_path / "models/models.json").write_text('{"first/large": "bb"}')
    (tmp_path / "work").mkdir()
    on_modal.on_a_machine([["one"], ["two"]], True, True)
    for number, name in enumerate(("one", "two")):
        copy = tmp_path / f"work/engine1-{number}"
        assert (copy / "tree/data/main/other").readlink() == tmp_path / "models/first/large"
        assert (copy / "tree/data/words").stat().st_size == 2
        tokens = copy / "tree/data/models/fw-base-quran/tokenizer.json"
        assert tokens.readlink() == tmp_path / "models/reading/tokenizer.json", "else its library asks the network"
        assert (copy / "list.tsv").read_text() == f"--only={name}"
        assert commands[2 * number][-3:] == ["--census", f"--only={name}", "list"]
        run = commands[2 * number + 1]
        assert run[3:7] == ["-P", "tests/parity/run_engine1.py", str(copy), str(copy / "list.tsv")]
        assert run[7:] == ["--results", str(tmp_path / f"work/engine-{number}"), "--mode", "gpu"]
