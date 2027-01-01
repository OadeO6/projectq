"""What the runner for Modal decides here, before and after any machine is there: which recordings go to which, what
that may cost, and what it does not begin. `machine` itself is tried by running it."""

import io
import json
import tarfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

from tests.parity import on_modal
from tests.parity.recordings import Recording, census, fast_set
from tests.parity.results import OWN, SOURCE

LENGTHS = {"one": 600.0, "two": 30.0, "three": 20.0, "refused": 0.0}
MADE_BY = {"build": "1234567", "mode": "gpu", "numbers": OWN, "source": SOURCE}


def test_the_parts_take_about_as_long_and_hold_each_recording_once() -> None:
    parts = on_modal.shared({"a": 50.0, "b": 40.0, "c": 30.0, "d": 20.0, "e": 0.0}, 2)
    assert parts == [["a", "d", "e"], ["b", "c"]]
    assert on_modal.shared(LENGTHS, 12) == [["one"], ["two"], ["three"], ["refused"]]  # no engine without work


def test_every_recording_has_a_place_on_a_machine() -> None:
    there = tuple(f"{folder}/" for folder in on_modal.FOLDERS.values())
    assert [r.name for r in (*fast_set(), *census()) if not str(r.file).startswith(there)] == []


Call = Callable[..., tuple[int, str]]
Begun = list[Sequence[tuple[list[list[str]], bool]]]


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
        for name in {name for parts, _ in calls for part in parts for name in part} - {"three"}:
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
    models = on_modal.named(folder.parent / "models")
    (folder / name / "result.json").write_text(json.dumps(MADE_BY | {"models": models} | other))


def test_it_says_the_price_and_begins_only_when_it_is_told_to(call: Call, begun: Begun) -> None:
    code, said = call("--machines", "1")
    assert code == 0 and not begun
    dollars = on_modal.PRICE * (on_modal.START + 600 / on_modal.PACE)
    assert said == (
        f"build 1234567: 4 recordings, 11 minutes of sound, on 1 machines: about ${dollars:.2f}, "
        f"and ${on_modal.PRICE * on_modal.LONGEST:.2f} at the very most\n"
    )


def test_what_is_there_already_is_not_run_again_and_what_failed_is_named(call: Call, begun: Begun) -> None:
    code, said = call("--machines", "2", "--go")
    assert begun == [[([["one"], ["three"]], False), ([["two"], ["refused"]], False)]]
    assert code == 3 and said.endswith(f"about ${100 * on_modal.PRICE:.2f}, without their start\nFAILED: three\n")
    code, said = call("--machines", "2", "--go")
    assert begun[1:] == [[([["three"]], False)]]
    assert call("--only", "one", "--go") == (0, "ALL DONE\n") and len(begun) == 2


def test_results_of_two_engines_do_not_go_into_one_folder(call: Call, begun: Begun, tmp_path: Path) -> None:
    result(tmp_path / "results", "one", build="7654321")
    with pytest.raises(SystemExit, match="take another folder"):
        call("--go")
    assert not begun


def test_what_a_machine_sent_is_kept_with_what_it_said(tmp_path: Path) -> None:
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w:gz") as tar:
        entry = tarfile.TarInfo("one/result.json")
        entry.size = 2
        tar.addfile(entry, io.BytesIO(b"{}"))
    (tmp_path / "logs").mkdir()
    sent = {"card": "NVIDIA A10", "processor": "an AMD", "said": "1/1 one: 3 s\n", "results": packed.getvalue()}
    on_modal.keep(sent, tmp_path, "7-1")
    assert (tmp_path / "one/result.json").read_text() == "{}"
    assert (tmp_path / "logs/7-1.log").read_text() == "NVIDIA A10\nan AMD\n1/1 one: 3 s\n"
